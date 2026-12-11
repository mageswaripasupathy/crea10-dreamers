"""VideoLocalizationAgent combiner.

Reassembles the scenes selected by the Strands Video Analysis Agent into a
final rendered video at the requested aspect ratio, using FFmpeg only - no
AWS service dependency for the actual cutting/scaling/concatenation.

Per-scene localization overrides (see localizer.py) are composited in here
too - in the *source* video's coordinate space, before the final fit-mode
scale/crop, so Rekognition's text-box coordinates stay valid.
"""

import logging
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import agent_client
import brand_kit
import config as ConfigService
import endcard as EndCardService
import video.video as VideoService

ASPECT_RATIO_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}

FIT_MODES = ("crop", "blur_pad")


def _crop_window_size(
    source_width: int, source_height: int, width: int, height: int
) -> Tuple[int, int]:
  """Returns (crop_w, crop_h) - the largest same-aspect-as-target window
  that fits inside the source frame, so cropping it down and scaling up to
  (width, height) fills the frame with no padding."""
  source_aspect = source_width / source_height
  target_aspect = width / height
  if source_aspect > target_aspect:
    crop_h = source_height
    crop_w = int(source_height * target_aspect)
  else:
    crop_w = source_width
    crop_h = int(source_width / target_aspect)
  return crop_w, crop_h


def _bbox_pixels(
    bbox: Tuple[float, float, float, float], source_width: int, source_height: int
) -> Tuple[float, float, float, float]:
  left, top, right, bottom = bbox
  return left * source_width, top * source_height, right * source_width, bottom * source_height


def _crop_offset(
    bbox: Optional[Tuple[float, float, float, float]],
    source_width: int,
    source_height: int,
    crop_w: int,
    crop_h: int,
) -> Tuple[int, int]:
  """Returns the (x, y) top-left offset for a crop_w x crop_h window,
  centered on `bbox` (left, top, right, bottom - fractions of the frame)
  as closely as the source frame's edges allow.

  When `bbox` fits inside crop_w x crop_h, this picks the midpoint of the
  valid range of window positions that fully contain it - not just the
  bbox's centroid, which could still clip an edge of an otherwise-fitting
  bbox if the centroid sits too close to the source frame's own border.
  When `bbox` is too big for the window to fully contain (crop is always
  used - see `render` - so there's no padding fallback to lean on here),
  this centers the window on it as a best effort. Falls back to a plain
  center crop when `bbox` is None.
  """
  if bbox is None:
    return (source_width - crop_w) // 2, (source_height - crop_h) // 2

  bx0, by0, bx1, by1 = _bbox_pixels(bbox, source_width, source_height)

  x_lo, x_hi = max(0, bx1 - crop_w), min(bx0, source_width - crop_w)
  y_lo, y_hi = max(0, by1 - crop_h), min(by0, source_height - crop_h)
  if x_hi >= x_lo:
    x = int((x_lo + x_hi) / 2)
  else:
    x = int((bx0 + bx1) / 2 - crop_w / 2)
    x = max(0, min(x, source_width - crop_w))
  if y_hi >= y_lo:
    y = int((y_lo + y_hi) / 2)
  else:
    y = int((by0 + by1) / 2 - crop_h / 2)
    y = max(0, min(y, source_height - crop_h))
  return x, y


def _scene_analysis(
    video_path: str, start: float, end: float, tmp_dir: str, prefix: str
) -> Tuple[Optional[Tuple[float, float, float, float]], List[Dict[str, Any]]]:
  """Samples several points through [start, end) (not just the midpoint,
  which can miss content that only appears partway through a scene) and
  returns (subject_bbox, texts):

  - subject_bbox: the union of every face/product box seen (see
    `video.video.subject_region`) - what the crop must keep in frame.
  - texts: the on-screen text lines seen at the scene's midpoint, each as
    {"text": ..., "box": {Left, Top, Width, Height}} - candidates for
    relocation if the chosen crop would cut off their original position.
    Only the midpoint is used for text (unlike subject_bbox, which unions
    all samples) - a scene can show several *different* captions one
    after another as it plays, and merging text seen at every sample into
    one list would stack all of them into a single relocated caption at
    once, which looks like clutter rather than whatever was actually on
    screen at any one moment.
  """
  duration = end - start
  fractions = (0.15, 0.5, 0.85) if duration > 0.5 else (0.5,)
  mid_frac = min(fractions, key=lambda f: abs(f - 0.5))

  def _sample(idx_frac):
    idx, frac = idx_frac
    frame_path = os.path.join(tmp_dir, f"{prefix}_s{idx}.jpg")
    VideoService.extract_frame(video_path, start + duration * frac, frame_path)
    return VideoService.analyse_frame(frame_path)

  # The samples are independent of each other - run them concurrently
  # instead of one after another.
  with ThreadPoolExecutor(max_workers=len(fractions)) as executor:
    analyses = list(executor.map(_sample, enumerate(fractions)))

  subject_boxes = []
  texts: List[Dict[str, Any]] = []
  for frac, analysis in zip(fractions, analyses):
    subject = VideoService.subject_region(analysis)
    if subject:
      subject_boxes.append(subject)

    if frac == mid_frac:
      texts = [
          {"text": d["text"], "box": d["box"]}
          for d in analysis.get("text_detections", [])
          if d.get("box")
      ]

  subject_bbox = None
  if subject_boxes:
    subject_bbox = (
        min(b[0] for b in subject_boxes),
        min(b[1] for b in subject_boxes),
        max(b[2] for b in subject_boxes),
        max(b[3] for b in subject_boxes),
    )
  return subject_bbox, texts


def _text_crop_coverage(
    box: Dict[str, float],
    crop_x: int,
    crop_y: int,
    crop_w: int,
    crop_h: int,
    source_width: int,
    source_height: int,
) -> float:
  """Fraction of a Rekognition text box's area that survives a crop window
  at (crop_x, crop_y, crop_w, crop_h) - 1.0 if entirely inside, 0.0 if
  entirely cropped away."""
  bx0 = box["Left"] * source_width
  by0 = box["Top"] * source_height
  bx1 = bx0 + box["Width"] * source_width
  by1 = by0 + box["Height"] * source_height
  total_area = max(1e-6, (bx1 - bx0) * (by1 - by0))

  vis_x0, vis_y0 = max(bx0, crop_x), max(by0, crop_y)
  vis_x1, vis_y1 = min(bx1, crop_x + crop_w), min(by1, crop_y + crop_h)
  visible_area = max(0.0, vis_x1 - vis_x0) * max(0.0, vis_y1 - vis_y0)
  return visible_area / total_area


def _caption_position(
    subject_bbox: Optional[Tuple[float, float, float, float]],
    crop_y: int,
    crop_h: int,
    source_height: int,
) -> str:
  """"top" or "bottom" - whichever margin of the crop window the subject
  (face/product) doesn't occupy, so a relocated caption doesn't overlap
  it."""
  if subject_bbox is None:
    return "bottom"
  _, top, _, bottom = subject_bbox
  subject_center_y = (top + bottom) / 2 * source_height
  return "top" if (subject_center_y - crop_y) > crop_h / 2 else "bottom"


def render(
    video_path: str,
    selected_scenes: List[Dict[str, Any]],
    aspect_ratio: str,
    output_path: str,
    fit_mode: str = "crop",
    scene_overrides: Optional[List[Optional[Dict[str, Any]]]] = None,
    bg_music_path: Optional[str] = None,
    language: Optional[str] = None,
) -> str:
  """Cuts, concatenates, and resizes the selected scenes into one output file.

  Args:
    video_path: Local path to the original source video.
    selected_scenes: List of {start_time, end_time, ...} dicts, in the order
      they should appear in the final render.
    aspect_ratio: One of "16:9", "9:16", "1:1", "4:5".
    output_path: Local path to write the rendered MP4 to.
    fit_mode: "crop" (default - fills the frame edge-to-edge in the target
      ratio, no padding/letterboxing ever) or "blur_pad" (preserves the
      full original frame, padding the extra space with a blurred/zoomed
      copy of itself).
      "crop" is content-aware: it samples several points through each real
      (non-"slide") scene, detects faces/product via Rekognition at each,
      and centers that scene's crop window on their union (multiple
      samples, not just a midpoint frame, so a panning product shot or a
      model who moves mid-scene still gets tracked) - the model/product
      stays in frame at a consistent zoom level across every scene, never
      padded. On-screen text is handled separately: if the chosen crop
      would cut off where a caption originally was, that caption is
      redrawn fresh at whichever margin (top or bottom) the crop left
      clear of the subject, in the brand's own type style, rather than
      being lost or forcing a pad. ("patch"-mode scenes skip this - the
      localizer already composited (possibly translated) text there.)
    scene_overrides: Optional list, one entry per selected_scenes item (or
      None), from localizer.build_scene_overrides. {"mode": "patch", ...}
      overlays a translated-text image onto that scene's original footage;
      {"mode": "slide", ...} replaces the scene's footage entirely with a
      locale-branded creative image, held for that scene's duration.
    bg_music_path: Optional path to a locale-matched background music track
      (see brand_kit.get_bg_music_path) - looped/trimmed to the final
      output's duration and mixed in under any original dialogue/SFX audio
      at reduced volume. If the source clip has no audio at all, the music
      becomes the sole audio track.
    language: Target language for any relocated on-screen caption redrawn by
      this function (see fit_mode="crop" above) - translated here via the
      same deployed agent as localizer.build_scene_overrides, since these
      captions come from this function's own independent crop analysis and
      aren't already translated by the localizer. None/omitted leaves them
      in the source video's original language (no localization requested).

  Returns:
    output_path, for convenience.
  """
  if aspect_ratio not in ASPECT_RATIO_DIMENSIONS:
    raise ValueError(f"Unsupported aspect ratio: {aspect_ratio}")
  if fit_mode not in FIT_MODES:
    raise ValueError(f"Unsupported fit_mode: {fit_mode}")
  if not selected_scenes:
    raise ValueError("selected_scenes must not be empty")

  width, height = ASPECT_RATIO_DIMENSIONS[aspect_ratio]
  has_audio = VideoService.has_audio_stream(video_path)
  source_width, source_height = VideoService.get_video_dimensions(video_path)
  source_fps = VideoService.get_frame_rate(video_path)
  crop_w, crop_h = _crop_window_size(source_width, source_height, width, height)

  cmd = [ConfigService.FFMPEG_BIN, "-y", "-i", video_path]
  next_input_index = 1

  filter_parts = []
  video_labels = []
  audio_labels = []
  n = len(selected_scenes)

  # Spans everything through subprocess.run - any relocated-caption PNGs
  # written below are read by ffmpeg itself, so the temp dir holding them
  # must still exist at that point, not just while this loop builds the
  # filtergraph.
  with tempfile.TemporaryDirectory() as frame_tmp_dir:
    for i, scene in enumerate(selected_scenes):
      start, end = scene["start_time"], scene["end_time"]
      duration = end - start
      override = scene_overrides[i] if scene_overrides else None
      is_slide = bool(override and override["mode"] == "slide")
      is_patch = bool(override and override["mode"] == "patch")

      subject_bbox, texts = (None, [])
      if fit_mode == "crop" and not is_slide:
        subject_bbox, texts = _scene_analysis(
            video_path, start, end, frame_tmp_dir, f"scene{i}"
        )

      if is_slide:
        idx = next_input_index
        next_input_index += 1
        # Bound the loop explicitly - an unbounded "-loop 1" image input never
        # reaches EOF, so without -t the whole render runs away well past the
        # main clip's actual duration.
        cmd += ["-loop", "1", "-t", str(duration), "-i", override["image_path"]]
        filter_parts.append(
            f"[{idx}:v]scale={source_width}:{source_height},setsar=1,"
            f"fps={source_fps}[v{i}]"
        )
        video_label = f"[v{i}]"
      else:
        filter_parts.append(
            f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{i}_raw]"
        )
        video_label = f"[v{i}_raw]"
        if is_patch:
          patch_idx = next_input_index
          next_input_index += 1
          cmd += ["-loop", "1", "-t", str(duration), "-i", override["image_path"]]
          filter_parts.append(f"[{patch_idx}:v]scale={source_width}:{source_height}[p{i}]")
          filter_parts.append(f"{video_label}[p{i}]overlay=0:0:format=auto[v{i}]")
          video_label = f"[v{i}]"

      if fit_mode == "crop":
        crop_x, crop_y = _crop_offset(subject_bbox, source_width, source_height, crop_w, crop_h)
        filter_parts.append(
            f"{video_label}crop={crop_w}:{crop_h}:{crop_x}:{crop_y},"
            f"scale={width}:{height},setsar=1[v{i}_fit]"
        )
        video_label = f"[v{i}_fit]"

        # "patch" scenes already have their own (possibly translated) text
        # composited pre-crop by the localizer - don't also draw a fresh
        # duplicate on top of it.
        if not is_patch:
          relocated_lines = [
              t["text"]
              for t in texts
              if _text_crop_coverage(
                  t["box"], crop_x, crop_y, crop_w, crop_h, source_width, source_height
              )
              < 0.5
          ]
          if relocated_lines:
            translatable_lines = [
                t for t in relocated_lines if not brand_kit.is_protected_text(t)
            ]
            if language and translatable_lines:
              translated = dict(
                  zip(translatable_lines, agent_client.translate_lines(translatable_lines, language))
              )
              relocated_lines = [translated.get(t, t) for t in relocated_lines]
            caption_path = os.path.join(frame_tmp_dir, f"scene{i}_caption.png")
            EndCardService.compose_caption_overlay(
                text="\n".join(relocated_lines),
                language=language or "English",
                width=width,
                height=height,
                position=_caption_position(subject_bbox, crop_y, crop_h, source_height),
                output_path=caption_path,
            )
            cap_idx = next_input_index
            next_input_index += 1
            cmd += ["-loop", "1", "-t", str(duration), "-i", caption_path]
            filter_parts.append(
                f"{video_label}[{cap_idx}:v]overlay=0:0:format=auto[v{i}_cap]"
            )
            video_label = f"[v{i}_cap]"

      video_labels.append(video_label)
      if has_audio:
        filter_parts.append(
            f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{i}]"
        )
        audio_labels.append(f"[a{i}]")

    concat_audio_label = "[cataudio]" if (has_audio and bg_music_path) else "[outa_main]"
    if has_audio:
      concat_inputs = "".join(f"{v}{a}" for v, a in zip(video_labels, audio_labels))
      filter_parts.append(f"{concat_inputs}concat=n={n}:v=1:a=1[catv]{concat_audio_label}")
    else:
      concat_inputs = "".join(video_labels)
      filter_parts.append(f"{concat_inputs}concat=n={n}:v=1:a=0[catv]")

    if bg_music_path:
      music_idx = next_input_index
      next_input_index += 1
      # -stream_loop -1 repeats the whole track indefinitely so it covers
      # any output duration without needing to know the track's own length.
      cmd += ["-stream_loop", "-1", "-i", bg_music_path]
      total_duration = sum(scene["end_time"] - scene["start_time"] for scene in selected_scenes)
      music_label = "[bgmusic]" if has_audio else "[outa_main]"
      filter_parts.append(
          f"[{music_idx}:a]atrim=start=0:end={total_duration},asetpts=PTS-STARTPTS,"
          f"aformat=sample_rates=44100:channel_layouts=stereo,volume=0.25{music_label}"
      )
      if has_audio:
        filter_parts.append(
            f"{concat_audio_label}aformat=sample_rates=44100:channel_layouts=stereo[cataudio_norm]"
        )
        filter_parts.append(
            "[cataudio_norm][bgmusic]amix=inputs=2:duration=first:dropout_transition=0[outa_main]"
        )

    if fit_mode == "blur_pad":
      filter_parts.append("[catv]split=2[fitbg][fitfg]")
      filter_parts.append(
          f"[fitbg]scale={width}:{height}:force_original_aspect_ratio=increase,"
          f"crop={width}:{height},gblur=sigma=20[fitbgblur]"
      )
      filter_parts.append(
          f"[fitfg]scale={width}:{height}:force_original_aspect_ratio=decrease[fitfgscaled]"
      )
      filter_parts.append(
          "[fitbgblur][fitfgscaled]overlay=(main_w-overlay_w)/2:"
          "(main_h-overlay_h)/2,setsar=1[outv_main]"
      )
      final_video_label = "[outv_main]"
    else:
      # "crop" mode already cropped/scaled each scene individually to
      # exactly width x height before concatenation (per-scene,
      # content-aware crop windows, no padding), so [catv] is already the
      # final frame - no further global scale/crop needed here.
      final_video_label = "[catv]"
    final_audio_label = "[outa_main]" if (has_audio or bg_music_path) else None

    filter_complex = ";".join(filter_parts)
    cmd += ["-filter_complex", filter_complex, "-map", final_video_label]
    if final_audio_label:
      cmd += ["-map", final_audio_label]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", output_path]

    logging.info(
        "RENDER - Rendering %d scenes at %s (%dx%d, fit_mode=%s, localized=%s, "
        "bg_music=%s)...",
        n, aspect_ratio, width, height, fit_mode, bool(scene_overrides), bool(bg_music_path),
    )
    subprocess.run(cmd, check=True, capture_output=True, text=True)

  logging.info("RENDER - Wrote %s", output_path)
  return output_path
