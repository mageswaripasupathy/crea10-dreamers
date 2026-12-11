"""VideoLocalizationAgent audio service.

Transcription runs fully locally via faster-whisper - it never depended on
Google Cloud in the original implementation, so it carries over unchanged
in spirit. Voice/music separation (spleeter) is dropped for the MVP; it can
be reintroduced later without touching any AWS-specific code.
"""

import logging
import subprocess
from typing import Any, Dict, List

from faster_whisper import WhisperModel

import config as ConfigService

_model = None


def _get_model() -> WhisperModel:
  global _model
  if _model is None:
    _model = WhisperModel(ConfigService.WHISPER_MODEL_SIZE, device="cpu", compute_type="int8")
  return _model


def extract_audio(video_file_path: str, output_path: str) -> None:
  """Extracts a mono 16kHz WAV audio track from the input video via FFmpeg."""
  subprocess.run(
      [
          ConfigService.FFMPEG_BIN,
          "-y",
          "-i", video_file_path,
          "-vn",
          "-ac", "1",
          "-ar", "16000",
          output_path,
      ],
      check=True, capture_output=True, text=True,
  )


def transcribe(audio_file_path: str) -> List[Dict[str, Any]]:
  """Transcribes an audio file and returns a list of
  {start_time, end_time, text} entries - the exact shape the Strands
  Video Analysis Agent expects for its transcript input.
  """
  model = _get_model()
  segments, info = model.transcribe(audio_file_path, beam_size=5)
  logging.info("TRANSCRIBE - Detected language %r.", info.language)

  result = []
  for segment in segments:
    text = segment.text.strip()
    if not text:
      continue
    result.append({
        "start_time": round(segment.start, 2),
        "end_time": round(segment.end, 2),
        "text": text,
    })
  return result
