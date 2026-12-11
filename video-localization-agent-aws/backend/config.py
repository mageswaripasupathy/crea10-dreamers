"""VideoLocalizationAgent backend config.

All configuration is read from environment variables - never hardcoded.
"""

import os

AWS_REGION = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
S3_BUCKET = os.environ.get("VIDEO_AGENT_S3_BUCKET", "")
AGENT_RUNTIME_ARN = os.environ.get("VIDEO_AGENT_RUNTIME_ARN", "")

# Scene-cut detection sensitivity for FFmpeg's scene filter. Lower = more cuts.
SCENE_DETECTION_THRESHOLD = float(os.environ.get("SCENE_DETECTION_THRESHOLD", "0.3"))
# Minimum segment length in seconds - cuts closer together than this are merged.
MIN_SEGMENT_DURATION = float(os.environ.get("MIN_SEGMENT_DURATION", "1.0"))

WHISPER_MODEL_SIZE = os.environ.get("WHISPER_MODEL_SIZE", "small")

REKOGNITION_MIN_CONFIDENCE = float(os.environ.get("REKOGNITION_MIN_CONFIDENCE", "70"))

FFMPEG_BIN = os.environ.get(
    "FFMPEG_BIN", os.path.join(os.path.dirname(__file__), "bin", "ffmpeg")
)
FFPROBE_BIN = os.environ.get(
    "FFPROBE_BIN", os.path.join(os.path.dirname(__file__), "bin", "ffprobe")
)

# Secrets Manager secret holding {"api_key": "..."} for OpenRouter (used only
# for audio-dub text-to-speech - nothing else in this backend calls OpenRouter).
OPENROUTER_SECRET_NAME = os.environ.get(
    "OPENROUTER_SECRET_NAME", "vigenair/openrouter-api-key"
)
