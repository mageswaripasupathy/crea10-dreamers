"""Text asset localization.

Matches the original ViGenAiR's Demand Gen text asset generation: given a
video's summary/scene content, produce ad headline + description copy in a
target language. Uses Bedrock Converse directly (no Strands agent needed for
this simpler, non-tool-use text task).
"""

import json
import re
from typing import Any, Dict, List

import boto3

import config as ConfigService

MODEL_ID = "global.anthropic.claude-haiku-4-5-20251001-v1:0"

PROMPT_TEMPLATE = """You are a digital marketer writing localized ad copy for a video ad.

Video summary: {video_summary}
Scene highlights: {scene_highlights}

Write 3 search ad headline/description pairs in {language}, based only on the
information above - do not invent product details not implied by the summary
or scenes.

Rules:
- Headline: max 40 characters.
- Description: max 90 characters.
- Both must be written in {language}.
- Do not use question marks or more than one exclamation mark.

Respond with ONLY a JSON array, no other text, in this exact shape:
[{{"headline": "...", "description": "..."}}, ...]
"""


def generate_text_assets(
    video_summary: str,
    selected_scenes: List[Dict[str, Any]],
    language: str,
) -> List[Dict[str, str]]:
  """Generates localized headline/description pairs for a video variant."""
  scene_highlights = "; ".join(
      scene.get("reason", "") for scene in selected_scenes if scene.get("reason")
  )

  prompt = PROMPT_TEMPLATE.format(
      video_summary=video_summary,
      scene_highlights=scene_highlights or "(none provided)",
      language=language,
  )

  client = boto3.client("bedrock-runtime", region_name=ConfigService.AWS_REGION)
  response = client.converse(
      modelId=MODEL_ID,
      messages=[{"role": "user", "content": [{"text": prompt}]}],
      inferenceConfig={"maxTokens": 1024, "temperature": 0.3},
  )
  text = response["output"]["message"]["content"][0]["text"]

  match = re.search(r"\[.*\]", text, re.DOTALL)
  if not match:
    raise ValueError(f"Model did not return a JSON array: {text!r}")
  return json.loads(match.group(0))


TRANSLATE_PROMPT_TEMPLATE = """Translate each of the following {count} short \
on-screen ad text lines into {language}. Keep each translation concise \
enough to fit in roughly the same space as the original - these replace \
on-screen text chips/captions in a video, not free-flowing prose.

Lines:
{lines_json}

Respond with ONLY a JSON array of translated strings, same length and order
as the input lines, no other text.
"""


def translate_lines(lines: List[str], language: str) -> List[str]:
  """Translates on-screen text lines into the target language via Bedrock.

  Callers are expected to have already filtered out any lines that are the
  brand/product name, since those should stay untranslated.
  """
  if not lines:
    return []

  prompt = TRANSLATE_PROMPT_TEMPLATE.format(
      count=len(lines),
      language=language,
      lines_json=json.dumps(lines, ensure_ascii=False),
  )

  client = boto3.client("bedrock-runtime", region_name=ConfigService.AWS_REGION)
  response = client.converse(
      modelId=MODEL_ID,
      messages=[{"role": "user", "content": [{"text": prompt}]}],
      inferenceConfig={"maxTokens": 1024, "temperature": 0.2},
  )
  text = response["output"]["message"]["content"][0]["text"]

  match = re.search(r"\[.*\]", text, re.DOTALL)
  if not match:
    raise ValueError(f"Model did not return a JSON array: {text!r}")
  translated = json.loads(match.group(0))
  if len(translated) != len(lines):
    raise ValueError(
        f"Translation count mismatch: {len(lines)} lines in, {len(translated)} out"
    )
  return translated


DUB_TRANSLATE_PROMPT_TEMPLATE = """Translate each of the following {count} spoken-dialogue \
segments fully and faithfully into natural {language}, for dubbing over video. Keep all \
the meaning; do not omit content. Each item's "seconds" is the time available to speak \
it, so phrase the translation so it can be spoken naturally in about that many seconds \
(concise wording, no filler).

Segments:
{segments_json}

Respond with ONLY a JSON array of {{"id": int, "text": "translation"}} objects, same ids
as the input, no other text.
"""


def translate_for_dubbing(segments: List[Dict[str, Any]], language: str) -> List[str]:
  """Translates transcript segments ({start_time, end_time, text}) into
  `language`, phrased to roughly fit each segment's own duration. Returns
  translations in the same order as `segments`."""
  if not segments:
    return []

  numbered = [
      {
          "id": i,
          "seconds": round(seg["end_time"] - seg["start_time"], 1),
          "text": seg["text"],
      }
      for i, seg in enumerate(segments)
  ]
  prompt = DUB_TRANSLATE_PROMPT_TEMPLATE.format(
      count=len(segments),
      language=language,
      segments_json=json.dumps(numbered, ensure_ascii=False),
  )

  client = boto3.client("bedrock-runtime", region_name=ConfigService.AWS_REGION)
  response = client.converse(
      modelId=MODEL_ID,
      messages=[{"role": "user", "content": [{"text": prompt}]}],
      inferenceConfig={"maxTokens": 2048, "temperature": 0},
  )
  text = response["output"]["message"]["content"][0]["text"]

  match = re.search(r"\[.*\]", text, re.DOTALL)
  if not match:
    raise ValueError(f"Model did not return a JSON array: {text!r}")
  by_id = {item["id"]: item["text"] for item in json.loads(match.group(0))}
  return [by_id[i] for i in range(len(segments))]
