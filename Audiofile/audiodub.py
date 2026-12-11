import base64, glob, json, os, shutil, subprocess, tempfile, time, warnings, wave
import requests
# pydub warns at import if ffmpeg is not on PATH; we set its location ourselves below.
warnings.filterwarnings("ignore", message="Couldn't find ffmpeg or avconv")
from pydub import AudioSegment
from pydub.effects import normalize


def find_tool(name):
    """Find ffmpeg/ffprobe on PATH, or in the default WinGet install folder."""
    found = shutil.which(name)
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    pattern = os.path.join(local, "Microsoft", "WinGet", "Packages", "**", f"{name}.exe")
    matches = glob.glob(pattern, recursive=True)
    if matches:
        return matches[0]
    raise RuntimeError(f"{name}.exe not found. Install ffmpeg (winget install Gyan.FFmpeg) "
                       "or add its bin folder to PATH.")


FFMPEG = find_tool("ffmpeg")
FFPROBE = find_tool("ffprobe")
AudioSegment.converter = FFMPEG
AudioSegment.ffprobe = FFPROBE

# =========================
# CONFIGURATION (edit here)
# =========================
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
API_BASE = "https://openrouter.ai/api/v1"

# Languages you can dub into. Key = code used for the output file name,
# value = language name used in the translation prompt.
LANGUAGES = {
    "en": "English",
    "ja": "Japanese",
    "ar": "Arabic",
    "hi": "Hindi",
    "es": "Spanish",
    "pt-BR": "Brazilian Portuguese",
}
TARGET_LANGUAGE = "es"        # <-- pick a key from LANGUAGES above, e.g. "ja"

# Models (check the OpenRouter catalog for current names and capabilities)
STT_MODEL = "google/gemini-3.5-flash"               # speech-to-text (audio input via chat completions)
TRANSLATION_MODEL = "mistralai/mistral-small-2603"  # any chat model that handles the target language well
TTS_MODEL = "openai/gpt-audio-mini"                 # text-to-speech (audio output via chat completions)

# Source language and voice settings
SOURCE_LANGUAGE_NAME = "Tamil"  # used in the transcription prompt
TTS_VOICE = "alloy"             # voice name supported by TTS_MODEL
TTS_SAMPLE_RATE = 24000         # Hz, output rate of the TTS model's PCM16 audio
TTS_SYSTEM_PROMPT = ("You are a voice actor reading a script. Read the user's lines aloud exactly as "
                     "written, word for word. Do not reply to them or add anything.")

# Timing settings
MAX_SPEEDUP = 1.5             # max speed-up when a translation is longer than its original slot
LINE_GAP_MS = 80              # silence between consecutive dubbed lines
CHUNK_MS = 30_000             # audio is transcribed in chunks so no speech is skipped
MIX_FRAME_RATE = 44100        # Hz, used for the dub track
TRACK_HEADROOM_DB = 1.0       # final dub peaks at this many dB below full scale (raises low volume)
TARGET_LOUDNESS_LUFS = -12    # integrated loudness of the output audio (ffmpeg loudnorm), roughly the source level

# Audio extraction settings
EXTRACT_SAMPLE_RATE = 16000   # Hz
EXTRACT_CHANNELS = 1          # mono

# Request settings
REQUEST_TIMEOUT_SEC = 300
TRANSLATION_TEMPERATURE = 0

# =========================
# SETUP
# =========================
if not OPENROUTER_API_KEY:
    raise RuntimeError("Set the OPENROUTER_API_KEY environment variable first.")
if TARGET_LANGUAGE not in LANGUAGES:
    raise RuntimeError(f"TARGET_LANGUAGE must be one of: {', '.join(LANGUAGES)}")

TARGET_LANGUAGE_NAME = LANGUAGES[TARGET_LANGUAGE]
OUTPUT_VIDEO = f"dubbed_{TARGET_LANGUAGE}.mp4"

HEADERS = {
    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
    "Content-Type": "application/json",
}

# =========================
# PIPELINE STEPS
# =========================

def probe_duration_sec(media_path):
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", media_path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def extract_audio(video_path, wav_path):
    subprocess.run(
        [FFMPEG, "-y", "-loglevel", "error", "-i", video_path, "-vn",
         "-ac", str(EXTRACT_CHANNELS), "-ar", str(EXTRACT_SAMPLE_RATE), wav_path],
        check=True,
    )
    return wav_path


def split_chunks(wav_path, tmp_dir):
    audio = AudioSegment.from_file(wav_path)
    chunks = []
    for i, start_ms in enumerate(range(0, len(audio), CHUNK_MS)):
        part = audio[start_ms:start_ms + CHUNK_MS]
        path = os.path.join(tmp_dir, f"chunk_{i:04d}.wav")
        part.export(path, format="wav")
        chunks.append((start_ms / 1000.0, path))
    return chunks


def transcribe(wav_path, offset_sec=0.0):
    with open(wav_path, "rb") as f:
        audio_b64 = base64.b64encode(f.read()).decode()
    prompt = (
        f"Transcribe all the {SOURCE_LANGUAGE_NAME} speech in this audio verbatim, "
        "every sentence, in its original script. Return ONLY a JSON list of "
        '{"start": seconds, "end": seconds, "text": "..."} with times relative '
        "to the start of this audio."
    )
    body = {
        "model": STT_MODEL,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}},
        ]}],
        "temperature": 0,
    }
    r = requests.post(f"{API_BASE}/chat/completions", headers=HEADERS,
                      json=body, timeout=REQUEST_TIMEOUT_SEC)
    r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    items = json.loads(text[text.index("["): text.rindex("]") + 1])  # tolerate code fences
    return [
        {"start": float(s["start"]) + offset_sec,
         "end": float(s["end"]) + offset_sec,
         "text": s["text"].strip()}
        for s in items if s.get("text", "").strip()
    ]


def transcribe_all(wav_path, tmp_dir):
    segments = []
    for offset_sec, chunk_path in split_chunks(wav_path, tmp_dir):
        segments.extend(transcribe(chunk_path, offset_sec))
    segments.sort(key=lambda s: s["start"])
    return segments


def translate(segments):
    numbered = [
        {"id": i, "seconds": round(s["end"] - s["start"], 1), "text": s["text"]}
        for i, s in enumerate(segments)
    ]
    prompt = (
        f"Translate each segment fully and faithfully into natural {TARGET_LANGUAGE_NAME} "
        "for dubbing. Keep all the meaning; do not omit content. Each item's \"seconds\" "
        "is the time available to speak it, so phrase the translation so it can be spoken "
        "naturally in about that many seconds (concise wording, no filler). "
        "Return ONLY a JSON list of "
        '{"id": int, "text": "translation"} with the same ids.\n\n'
        + json.dumps(numbered, ensure_ascii=False)
    )
    body = {
        "model": TRANSLATION_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": TRANSLATION_TEMPERATURE,
    }
    r = requests.post(f"{API_BASE}/chat/completions", headers=HEADERS,
                      json=body, timeout=REQUEST_TIMEOUT_SEC)
    r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    text = text[text.index("["): text.rindex("]") + 1]  # tolerate code fences or prose
    by_id = {item["id"]: item["text"] for item in json.loads(text)}
    return [by_id[i] for i in range(len(segments))]


def synthesize(text, out_path, attempts=4):
    for attempt in range(1, attempts + 1):
        try:
            return _synthesize_once(text, out_path)
        except (requests.RequestException, RuntimeError) as e:
            if attempt == attempts:
                raise
            print(f"TTS attempt {attempt} failed ({e}); retrying...")
            time.sleep(5 * attempt)


def _synthesize_once(text, out_path):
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
    with requests.post(f"{API_BASE}/chat/completions", headers=HEADERS,
                       json=body, timeout=REQUEST_TIMEOUT_SEC, stream=True) as r:
        r.raise_for_status()
        for line in r.iter_lines():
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


def fit_clip(clip, original_ms):
    """Speed the clip up toward its original slot (capped at MAX_SPEEDUP)."""
    if len(clip) > original_ms > 0:
        ratio = min(len(clip) / original_ms, MAX_SPEEDUP)
        clip = clip.speedup(playback_speed=ratio)
    return clip


def build_track(segments, clip_paths, total_ms):
    """Place clips in order without overlaps. A clip that is still longer than
    its slot pushes the following lines later instead of being cut off."""
    track = AudioSegment.silent(duration=total_ms, frame_rate=MIX_FRAME_RATE)
    cursor_ms = 0
    delayed = 0
    max_delay_ms = 0
    for seg, path in zip(segments, clip_paths):
        wanted_ms = int(seg["start"] * 1000)
        start_ms = max(wanted_ms, cursor_ms)
        original_ms = int((seg["end"] - seg["start"]) * 1000)
        clip = AudioSegment.from_file(path).set_frame_rate(MIX_FRAME_RATE)
        clip = fit_clip(clip, original_ms)
        if start_ms > wanted_ms:
            delayed += 1
            max_delay_ms = max(max_delay_ms, start_ms - wanted_ms)
        track = track.overlay(clip, position=start_ms)
        cursor_ms = start_ms + len(clip) + LINE_GAP_MS
    print(f"{delayed} of {len(segments)} lines were pushed later "
          f"(max delay {max_delay_ms / 1000:.1f}s) to avoid overlaps.")
    return track


def dub(video_path, out_video=OUTPUT_VIDEO):
    with tempfile.TemporaryDirectory() as tmp:
        wav = extract_audio(video_path, os.path.join(tmp, "source.wav"))
        segments = transcribe_all(wav, tmp)
        if not segments:
            raise RuntimeError("No speech was transcribed.")
        translated = translate(segments)

        clip_paths = [
            synthesize(text, os.path.join(tmp, f"seg_{i:04d}.wav"))
            for i, text in enumerate(translated)
        ]

        # Keep the dub exactly as long as the video so the picture never freezes
        # or runs past the audio.
        video_ms = int(probe_duration_sec(video_path) * 1000)
        track = build_track(segments, clip_paths, video_ms)[:video_ms]
        track = normalize(track, headroom=TRACK_HEADROOM_DB)  # raise quiet TTS output
        audio_path = os.path.join(tmp, "dubbed.wav")
        track.export(audio_path, format="wav")

        # Replace the original audio with the dub; keep the full video length.
        subprocess.run(
            [FFMPEG, "-y", "-loglevel", "error", "-i", video_path, "-i", audio_path,
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
             "-af", f"loudnorm=I={TARGET_LOUDNESS_LUFS}:TP=-1.0:LRA=11",
             "-c:a", "aac", "-b:a", "192k", out_video],
            check=True,
        )
    return out_video


if __name__ == "__main__":
    print(dub("input_tamil.mp4"))
