"""VideoLocalizationAgent FastAPI backend.

Wires upload -> extraction -> Strands agent -> render -> download into a
small set of HTTP endpoints, mirroring the user-facing flow of the original
ViGenAiR Apps Script backend (ui/src/index.ts) without any Google
dependency.
"""

import logging
import os
import pathlib
import shutil
import tempfile
import uuid
from typing import Any, Dict, List, Optional

import boto3
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import agent_client
import audio.audio as AudioService
import audio_dub as AudioDubService
import brand_kit
import combiner.combiner as CombinerService
import config as ConfigService
import extractor.extractor as ExtractorService
import localizer as LocalizerService
import text_assets as TextAssetService
import video.video as VideoService

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="VideoLocalizationAgent")
# Called cross-origin from the Creator Intelligence frontend (its own
# CloudFront distribution) - no cookies/credentials involved, so a wide
# allow is fine for this prototype.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount(
    "/reference_assets",
    StaticFiles(directory=str(pathlib.Path(__file__).parent / "reference_assets")),
    name="reference_assets",
)

DATA_DIR = pathlib.Path(tempfile.gettempdir()) / "video-localization-agent-aws"
UPLOAD_DIR = DATA_DIR / "uploads"
RENDER_DIR = DATA_DIR / "renders"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
RENDER_DIR.mkdir(parents=True, exist_ok=True)

# In-memory registries for this demo session - an actual deployment would
# persist these in DynamoDB instead.
VIDEOS: Dict[str, Dict[str, Any]] = {}
RENDERS: Dict[str, Dict[str, Any]] = {}


class VariantRequest(BaseModel):
  target_duration: int
  aspect_ratio: str
  creative_prompt: str = ""


class SelectedScene(BaseModel):
  start_time: float
  end_time: float
  reason: str = ""
  purpose: str = ""


class RenderRequest(BaseModel):
  selected_scenes: List[SelectedScene]
  aspect_ratio: str
  fit_mode: str = "crop"
  localize_language: Optional[str] = None
  dub_audio: bool = False


class TextAssetRequest(BaseModel):
  video_summary: str
  selected_scenes: List[SelectedScene]
  language: str


@app.post("/api/videos")
async def upload_video(file: UploadFile = File(...)) -> Dict[str, Any]:
  """Uploads a video, runs the extraction pipeline, and returns scene data."""
  video_id = str(uuid.uuid4())
  video_path = str(UPLOAD_DIR / f"{video_id}_{file.filename}")

  with open(video_path, "wb") as f:
    f.write(await file.read())

  try:
    data = ExtractorService.extract(video_path, video_id)
  except Exception as exc:
    os.remove(video_path)
    raise HTTPException(status_code=500, detail=f"Extraction failed: {exc}") from exc

  VIDEOS[video_id] = {"video_path": video_path, "data": data}
  return {"video_id": video_id, **data}


@app.post("/api/videos/{video_id}/variants")
async def generate_variant(video_id: str, request: VariantRequest) -> Dict[str, Any]:
  """Calls the Strands Video Analysis Agent to select scenes for a variant."""
  video = VIDEOS.get(video_id)
  if not video:
    raise HTTPException(status_code=404, detail="Unknown video_id")

  try:
    result = agent_client.select_scenes(
        frames=video["data"]["frames"],
        transcript=video["data"]["transcript"],
        target_duration=request.target_duration,
        aspect_ratio=request.aspect_ratio,
        creative_prompt=request.creative_prompt,
    )
  except Exception as exc:
    raise HTTPException(status_code=502, detail=f"Agent call failed: {exc}") from exc

  return result


def _dub_rendered_video(rendered_path: str, render_id: str, language: str) -> str:
  """Re-transcribes the already-rendered variant's own audio (so timestamps
  always match whatever cuts/reordering the render just applied, rather than
  trying to re-map the original source video's transcript onto a different
  timeline) and replaces its audio with a dub translated into `language`.

  Dubs into a temp file and then overwrites `rendered_path` in place, rather
  than writing a differently-named output file - the S3 key and the local
  `/api/renders/{render_id}` fallback route both assume the final file is
  always at this exact path, keyed only by render_id.

  Returns `rendered_path` unchanged (but not re-dubbed) if no speech was
  detected.
  """
  with tempfile.TemporaryDirectory() as dub_tmp_dir:
    wav_path = os.path.join(dub_tmp_dir, "variant_audio.wav")
    AudioService.extract_audio(rendered_path, wav_path)
    transcript_segments = AudioService.transcribe(wav_path)
    if not transcript_segments:
      logging.info("DUB - no speech detected in rendered variant; skipping audio dub.")
      return rendered_path

    dubbed_tmp_path = os.path.join(dub_tmp_dir, f"{render_id}_dubbed.mp4")
    video_duration_s = VideoService.get_media_duration(rendered_path)
    AudioDubService.dub_audio(
        video_path=rendered_path,
        transcript_segments=transcript_segments,
        language=language,
        output_path=dubbed_tmp_path,
        tmp_dir=dub_tmp_dir,
        video_duration_s=video_duration_s,
    )
    shutil.move(dubbed_tmp_path, rendered_path)
    return rendered_path


def _run_render(
    video_id: str,
    render_id: str,
    video_path: str,
    selected_scenes: List[Dict[str, Any]],
    aspect_ratio: str,
    fit_mode: str,
    localize_language: Optional[str],
    dub_audio: bool = False,
) -> None:
  """Does the actual render work in the background.

  Rendering (especially with on-screen localization, which re-samples
  Rekognition every ~1.5s of selected footage) can take well past a minute -
  longer than CloudFront's own origin-response timeout, which the render
  endpoint itself has no control over. So this runs after the HTTP response
  has already gone out; the client polls RENDERS[render_id] for the result.
  """
  output_path = str(RENDER_DIR / f"{render_id}.mp4")
  try:
    if localize_language:
      with tempfile.TemporaryDirectory() as tmp_dir:
        source_width, source_height = VideoService.get_video_dimensions(video_path)
        expanded_scenes, scene_overrides = LocalizerService.build_scene_overrides(
            video_path=video_path,
            selected_scenes=selected_scenes,
            language=localize_language,
            width=source_width,
            height=source_height,
            tmp_dir=tmp_dir,
        )
        CombinerService.render(
            video_path=video_path,
            selected_scenes=expanded_scenes,
            aspect_ratio=aspect_ratio,
            output_path=output_path,
            fit_mode=fit_mode,
            scene_overrides=scene_overrides,
            bg_music_path=brand_kit.get_bg_music_path(localize_language),
            language=localize_language,
        )
    else:
      CombinerService.render(
          video_path=video_path,
          selected_scenes=selected_scenes,
          aspect_ratio=aspect_ratio,
          output_path=output_path,
          fit_mode=fit_mode,
      )

    if dub_audio and localize_language:
      output_path = _dub_rendered_video(output_path, render_id, localize_language)

    if ConfigService.S3_BUCKET:
      key = f"{video_id}/renders/{render_id}.mp4"
      # Explicit regional endpoint - otherwise generate_presigned_url can
      # hand back the global s3.amazonaws.com host, which 307-redirects
      # regional buckets and breaks naive HTTP clients that don't follow
      # redirects.
      s3 = boto3.client(
          "s3",
          region_name=ConfigService.AWS_REGION,
          endpoint_url=f"https://s3.{ConfigService.AWS_REGION}.amazonaws.com",
      )
      s3.upload_file(output_path, ConfigService.S3_BUCKET, key)
      download_url = s3.generate_presigned_url(
          "get_object",
          Params={"Bucket": ConfigService.S3_BUCKET, "Key": key},
          ExpiresIn=3600,
      )
    else:
      # Relative, not absolute - the page is served under a path prefix
      # (e.g. /private-app/8501/) that an absolute URL would escape.
      download_url = f"api/renders/{render_id}"

    RENDERS[render_id] = {"status": "done", "download_url": download_url}
  except Exception as exc:
    logging.exception("RENDER - render_id=%s failed", render_id)
    RENDERS[render_id] = {"status": "error", "error": str(exc)}


@app.post("/api/videos/{video_id}/render")
async def render_variant(
    video_id: str, request: RenderRequest, background_tasks: BackgroundTasks
) -> Dict[str, Any]:
  """Kicks off a render in the background and returns its render_id right
  away - poll GET /api/videos/{video_id}/renders/{render_id} for the result.
  """
  video = VIDEOS.get(video_id)
  if not video:
    raise HTTPException(status_code=404, detail="Unknown video_id")

  render_id = str(uuid.uuid4())
  RENDERS[render_id] = {"status": "processing"}
  background_tasks.add_task(
      _run_render,
      video_id=video_id,
      render_id=render_id,
      video_path=video["video_path"],
      selected_scenes=[scene.model_dump() for scene in request.selected_scenes],
      aspect_ratio=request.aspect_ratio,
      fit_mode=request.fit_mode,
      localize_language=request.localize_language,
      dub_audio=request.dub_audio,
  )
  return {"render_id": render_id, "status": "processing"}


@app.get("/api/videos/{video_id}/renders/{render_id}")
async def get_render_status(video_id: str, render_id: str, response: Response) -> Dict[str, Any]:
  """Polled by the client while a render runs in the background.

  Explicitly uncacheable - this is now reachable through a CDN (this
  deployment's own workshop CloudFront distribution) that will otherwise
  cache the first "processing" response and keep serving it forever,
  since GET responses are cacheable by default.
  """
  response.headers["Cache-Control"] = "no-store"
  status = RENDERS.get(render_id)
  if not status:
    raise HTTPException(status_code=404, detail="Unknown render_id")
  return status


@app.post("/api/videos/{video_id}/text-assets")
async def generate_text_assets(video_id: str, request: TextAssetRequest) -> Dict[str, Any]:
  """Generates localized ad headline/description copy for a variant."""
  if video_id not in VIDEOS:
    raise HTTPException(status_code=404, detail="Unknown video_id")

  try:
    assets = TextAssetService.generate_text_assets(
        video_summary=request.video_summary,
        selected_scenes=[scene.model_dump() for scene in request.selected_scenes],
        language=request.language,
    )
  except Exception as exc:
    raise HTTPException(status_code=502, detail=f"Text asset generation failed: {exc}") from exc

  locale_asset = brand_kit.get_localized_asset(request.language)
  if locale_asset:
    # Don't leak server filesystem paths - the client only needs the
    # servable asset URL and display metadata.
    locale_asset = {
        k: v for k, v in locale_asset.items()
        if k not in ("image_path", "font_path", "display_font_path")
    }

  return {
      "language": request.language,
      "text_assets": assets,
      "locale_asset": locale_asset,
  }


@app.get("/api/renders/{render_id}")
async def download_render(render_id: str) -> FileResponse:
  """Local fallback download route, used when no S3 bucket is configured."""
  output_path = RENDER_DIR / f"{render_id}.mp4"
  if not output_path.exists():
    raise HTTPException(status_code=404, detail="Unknown render_id")
  return FileResponse(str(output_path), media_type="video/mp4")


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
  html_path = pathlib.Path(__file__).parent / "static" / "index.html"
  return html_path.read_text(encoding="utf-8")
