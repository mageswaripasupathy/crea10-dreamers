"""Audio dubbing: replaces a rendered video's speech audio with a synthesized
dub in another language, timed to match the original segments.

Ported from the standalone Audiofile/audiodub.py prototype, but:
  - Speech-to-text reuses this backend's own local faster-whisper transcriber
    (audio.audio.transcribe) instead of an OpenRouter STT call - it's free,
    already a dependency, runs fully locally, and auto-detects the source
    language (no need to ask the user what language the video's audio is in).
  - Translation reuses this backend's existing Bedrock Converse call
    (text_assets.translate_for_dubbing) instead of an OpenRouter chat model,
    for the same reason: no new dependency, and it's already wired to IAM
    credentials rather than an API key.
  - Only text-to-speech still goes through OpenRouter (gpt-audio-mini) -
    nothing else in this backend can synthesize speech audio.

The OpenRouter API key is fetched once from AWS Secrets Manager (never
hardcoded, never read from a plain env var written to disk) and cached in
memory for the life of the process.
"""

import base64
import json
import logging
import os
import subprocess
import wave
import warnings
from typing import Any, Dict, List

import boto3
import requests
# pydub warns at import if ffmpeg isn't on PATH yet; we point it at
# ConfigService's own ffmpeg binary right after, so the warning is moot.
warnings.filterwarnings("ignore", message="Couldn't find ffmpeg or avconv")
from pydub import AudioSegment
from pydub.effects import normalize

import brand_kit
import config as ConfigService

AudioSegment.converter = ConfigService.FFMPEG_BIN
AudioSegment.ffprobe = ConfigService.FFPROBE_BIN
# AudioSegment.converter/.ffprobe above only cover pydub's own ffmpeg
# invocations - mediainfo lookups (used by AudioSegment.from_file, e.g. for
# background music) call pydub.utils.get_prober_name(), which does its own
# which("ffprobe") PATH search and ignores the class attribute entirely. Put
# our bin dir on PATH too so that lookup succeeds.
os.environ["PATH"] = os.path.dirname(ConfigService.FFPROBE_BIN) + os.pathsep + os.environ.get("PATH", "")

API_BASE = "https://openrouter.ai/api/v1"
TTS_MODEL = "openai/gpt-audio-mini"
TTS_VOICE = "alloy"
TTS_SAMPLE_RATE = 24000  # Hz, output rate of the TTS model's PCM16 audio
TTS_SYSTEM_PROMPT = (
    "You are a voice actor reading a script. Read the user's lines aloud exactly as "
    "written, word for word. Do not reply to them or add anything."
)

MAX_SPEEDUP = 1.5        # max speed-up when a translation is longer than its original slot
LINE_GAP_MS = 80         # silence between consecutive dubbed lines
MIX_FRAME_RATE = 44100   # Hz, used for the dub track
TRACK_HEADROOM_DB = 1.0  # final dub peaks at this many dB below full scale
TARGET_LOUDNESS_LUFS = -12
REQUEST_TIMEOUT_SEC = 300
BG_MUSIC_GAIN_DB = -12.0  # roughly matches combiner.render's own bg-music volume=0.25

_secrets_client = None
_cached_api_key = None


def _get_openrouter_api_key() -> str:
  global _secrets_client, _cached_api_key
  if _cached_api_key is None:
    if _secrets_client is None:
      _secrets_client = boto3.client("secretsmanager", region_name=ConfigService.AWS_REGION)
    secret = _secrets_client.get_secret_value(SecretId=ConfigService.OPENROUTER_SECRET_NAME)
    _cached_api_key = json.loads(secret["SecretString"])["api_key"]
  return _cached_api_key


def _headers() -> Dict[str, str]:
  return {
      "Authorization": f"Bearer {_get_openrouter_api_key()}",
      "Content-Type": "application/json",
  }


def _synthesize(text: str, out_path: str, attempts: int = 4) -> str:
  for attempt in range(1, attempts + 1):
    try:
      return _synthesize_once(text, out_path)
    except (requests.RequestException, RuntimeError) as exc:
      if attempt == attempts:
        raise
      logging.warning("DUB - TTS attempt %d failed (%s); retrying...", attempt, exc)
  return out_path


def _synthesize_once(text: str, out_path: str) -> str:
  body = {
      "model": TTS_MODEL,
      "modalities": ["text", "audio"],
      "audio": {"voice": TTS_VOICE, "format": "pcm16"},
      "stream": True,  # OpenRouter streams audio output
      "messages": [
          {"role": "system", "content": TTS_SYSTEM_PROMPT},
          # Wrapping the line stops the model from answering it instead of reading it.
          {"role": "user", "content": f'Read this line aloud:\n"{text}"'},
      ],
  }
  pcm = bytearray()
  with requests.post(
      f"{API_BASE}/chat/completions", headers=_headers(), json=body,
      timeout=REQUEST_TIMEOUT_SEC, stream=True,
  ) as resp:
    resp.raise_for_status()
    for line in resp.iter_lines():
      if not line.startswith(b"data: ") or line == b"data: [DONE]":
        continue
      chunk = json.loads(line[6:])
      if "error" in chunk:
        raise RuntimeError(f"TTS error: {chunk['error']}")
      delta = chunk["choices"][0].get("delta", {})
      audio = delta.get("audio") or {}
      if audio.get("data"):
        pcm.extend(base64.b64decode(audio["data"]))
  with wave.open(out_path, "wb") as wf:
    wf.setnchannels(1)
    wf.setsampwidth(2)  # 16-bit
    wf.setframerate(TTS_SAMPLE_RATE)
    wf.writeframes(bytes(pcm))
  return out_path


def _fit_clip(clip: AudioSegment, original_ms: int) -> AudioSegment:
  """Speeds the clip up toward its original slot (capped at MAX_SPEEDUP)."""
  if len(clip) > original_ms > 0:
    ratio = min(len(clip) / original_ms, MAX_SPEEDUP)
    clip = clip.speedup(playback_speed=ratio)
  return clip


def _build_track(
    segments: List[Dict[str, Any]], clip_paths: List[str], total_ms: int
) -> AudioSegment:
  """Places clips in order without overlaps. A clip still longer than its
  slot pushes the following lines later instead of being cut off."""
  track = AudioSegment.silent(duration=total_ms, frame_rate=MIX_FRAME_RATE)
  cursor_ms = 0
  delayed = 0
  max_delay_ms = 0
  for seg, path in zip(segments, clip_paths):
    wanted_ms = int(seg["start_time"] * 1000)
    start_ms = max(wanted_ms, cursor_ms)
    original_ms = int((seg["end_time"] - seg["start_time"]) * 1000)
    clip = AudioSegment.from_file(path).set_frame_rate(MIX_FRAME_RATE)
    clip = _fit_clip(clip, original_ms)
    if start_ms > wanted_ms:
      delayed += 1
      max_delay_ms = max(max_delay_ms, start_ms - wanted_ms)
    track = track.overlay(clip, position=start_ms)
    cursor_ms = start_ms + len(clip) + LINE_GAP_MS
  logging.info(
      "DUB - %d of %d lines were pushed later (max delay %.1fs) to avoid overlaps.",
      delayed, len(segments), max_delay_ms / 1000,
  )
  return track


def _looped_bg_music(path: str, target_ms: int, frame_rate: int) -> AudioSegment:
  """Loops (or trims) a background-music track to exactly `target_ms`."""
  music = AudioSegment.from_file(path).set_frame_rate(frame_rate)
  if len(music) == 0:
    return AudioSegment.silent(duration=target_ms, frame_rate=frame_rate)
  looped = music
  while len(looped) < target_ms:
    looped += music
  return looped[:target_ms]


def dub_audio(
    video_path: str,
    transcript_segments: List[Dict[str, Any]],
    language: str,
    output_path: str,
    tmp_dir: str,
    video_duration_s: float,
) -> str:
  """Replaces `video_path`'s audio track with a dub of `transcript_segments`
  translated into `language`, writing the result to `output_path`.

  `transcript_segments` must be {start_time, end_time, text} dicts timed
  against `video_path`'s own timeline (not the original source video's -
  see the caller in app.py, which re-transcribes the already-rendered
  variant rather than reusing the pre-edit transcript, so timestamps always
  line up with whatever cuts/reordering the render already applied).
  """
  if not transcript_segments:
    raise ValueError("No speech segments to dub")

  import text_assets as TextAssetService
  translated = TextAssetService.translate_for_dubbing(transcript_segments, language)

  clip_paths = [
      _synthesize(text, os.path.join(tmp_dir, f"dub_seg_{i:04d}.wav"))
      for i, text in enumerate(translated)
  ]

  video_ms = int(video_duration_s * 1000)
  track = _build_track(transcript_segments, clip_paths, video_ms)[:video_ms]
  # Normalize the dubbed speech alone first, so it stays the clear/prominent
  # layer - any background music is mixed in afterward, quieter, rather than
  # re-normalized together (which would just cancel out the volume cut).
  track = normalize(track, headroom=TRACK_HEADROOM_DB)

  bg_music_path = brand_kit.get_bg_music_path(language)
  if bg_music_path and os.path.exists(bg_music_path):
    bg_music = _looped_bg_music(bg_music_path, video_ms, MIX_FRAME_RATE).apply_gain(BG_MUSIC_GAIN_DB)
    track = bg_music.overlay(track)

  dub_wav_path = os.path.join(tmp_dir, "dubbed_audio.wav")
  track.export(dub_wav_path, format="wav")

  subprocess.run(
      [
          ConfigService.FFMPEG_BIN, "-y", "-loglevel", "error",
          "-i", video_path, "-i", dub_wav_path,
          "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
          "-af", f"loudnorm=I={TARGET_LOUDNESS_LUFS}:TP=-1.0:LRA=11",
          "-c:a", "aac", "-b:a", "192k", output_path,
      ],
      check=True, capture_output=True, text=True,
  )
  return output_path
