"""VideoLocalizationAgent extractor.

Orchestrates the full extraction pipeline for a single video: scene
detection + Rekognition frame analysis + transcription, producing the
`data.json` shape that both the UI and the Strands Video Analysis Agent
consume. Uploads the original video and extraction results to S3.
"""

import json
import logging
import os
import tempfile
from typing import Any, Dict

import audio.audio as AudioService
import storage.storage as StorageService
import video.video as VideoService
import config as ConfigService

OUTPUT_DATA_FILE = "data.json"


def extract(video_file_path: str, video_id: str) -> Dict[str, Any]:
  """Runs the full extraction pipeline on a local video file.

  Args:
    video_file_path: Path to the input video on local disk.
    video_id: Identifier used as the S3 prefix for this video's artifacts.

  Returns:
    The extraction result dict - also uploaded to S3 as `data.json` and
    directly consumable as the `frames`/`transcript` input to the Strands
    Video Analysis Agent.
  """
  logging.info("EXTRACT - Starting extraction for video_id=%s", video_id)

  frames = VideoService.analyse_video(video_file_path)

  if VideoService.has_audio_stream(video_file_path):
    with tempfile.TemporaryDirectory() as tmp_dir:
      audio_path = os.path.join(tmp_dir, "audio.wav")
      AudioService.extract_audio(video_file_path, audio_path)
      transcript = AudioService.transcribe(audio_path)
  else:
    logging.info("EXTRACT - No audio stream found; skipping transcription.")
    transcript = []

  duration = VideoService.get_media_duration(video_file_path)

  data = {
      "video_id": video_id,
      "duration": round(duration, 2),
      "frames": frames,
      "transcript": transcript,
  }

  if ConfigService.S3_BUCKET:
    with tempfile.TemporaryDirectory() as tmp_dir:
      video_filename = os.path.basename(video_file_path)
      StorageService.upload_s3_file(
          video_file_path, f"{video_id}/{video_filename}", ConfigService.S3_BUCKET
      )
      data_path = os.path.join(tmp_dir, OUTPUT_DATA_FILE)
      with open(data_path, "w", encoding="utf8") as f:
        json.dump(data, f, indent=2)
      StorageService.upload_s3_file(
          data_path, f"{video_id}/{OUTPUT_DATA_FILE}", ConfigService.S3_BUCKET
      )
    logging.info(
        "EXTRACT - Uploaded video and %s to s3://%s/%s/",
        OUTPUT_DATA_FILE, ConfigService.S3_BUCKET, video_id,
    )
  else:
    logging.warning(
        "EXTRACT - VIDEO_AGENT_S3_BUCKET not set; skipping S3 upload."
    )

  logging.info(
      "EXTRACT - Finished video_id=%s: %d frames, %d transcript entries",
      video_id, len(frames), len(transcript),
  )
  return data
