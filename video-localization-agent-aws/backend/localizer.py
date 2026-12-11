"""Per-scene, in-video localization.

For each selected scene, periodically re-samples the on-screen text (a
single scene can span several distinct on-screen text moments as the
source ad's own graphics animate on an otherwise visually-static
background, which FFmpeg's pixel-based scene-cut detection won't catch),
splits the scene wherever the detected text changes, then for each
resulting sub-segment:

- If a person/model is visible (Rekognition face detection), the model
  themselves can't be swapped out of real footage - so that moment is
  replaced with the equivalent locale-matched photo instead, holding a
  translated caption of whatever was on screen.
- Otherwise (product shots, backgrounds, graphic text slides), the
  original footage is left untouched and only the detected text is patched
  in place with its translation.

The brand name and product name are left untouched throughout either way -
everything else detected on screen gets translated.
"""

import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import agent_client
import brand_kit
import endcard as EndCardService
import video.video as VideoService

# Frame sampling (extract + Rekognition analysis) at different timestamps is
# independent work - this many samples run concurrently instead of one
# after another. Kept well under Rekognition's per-account TPS limits.
_SAMPLE_WORKERS = 6


def _extract_and_analyse(video_path: str, timestamp: float, frame_path: str) -> Dict[str, Any]:
  VideoService.extract_frame(video_path, timestamp, frame_path)
  return VideoService.analyse_frame(frame_path)

# How often to re-sample on-screen text within a scene, in seconds. Kept
# short so a text-change boundary is caught close to when it actually
# happens on screen - too coarse an interval lets a few frames of the
# original/untranslated text play before the detected group (and its
# localization override) catches up.
SAMPLE_INTERVAL_S = 0.5


def _text_signature(detected_text: List[str]) -> Tuple[str, ...]:
  return tuple(sorted(t.strip().upper() for t in detected_text))


def _sample_and_group(
    video_path: str,
    start: float,
    end: float,
    tmp_dir: str,
    prefix: str,
) -> List[Tuple[float, float, Dict[str, Any], str]]:
  """Samples on-screen text at SAMPLE_INTERVAL_S within [start, end) and
  merges consecutive samples with identical detected text into one group.

  Returns a list of (sub_start, sub_end, analysis, frame_path) - analysis is
  the representative sample's Rekognition result for that sub-segment, and
  frame_path is the on-disk frame it came from (needed so patch compositing
  can sample the original footage's own background to hide the untranslated
  text, instead of painting a flat highlighter box over it).
  """
  sample_count = max(1, math.ceil((end - start) / SAMPLE_INTERVAL_S))
  step = (end - start) / sample_count
  timestamps = [start + i * step for i in range(sample_count)]

  with ThreadPoolExecutor(max_workers=_SAMPLE_WORKERS) as executor:
    analyses = list(executor.map(
        lambda args: _extract_and_analyse(
            video_path, args[1], os.path.join(tmp_dir, f"{prefix}_sample_{args[0]}.jpg")
        ),
        enumerate(timestamps),
    ))
  samples = list(zip(timestamps, analyses))

  groups: List[Tuple[float, float]] = []
  group_start, group_signature = start, _text_signature(samples[0][1]["detected_text"])
  for timestamp, analysis in samples[1:]:
    signature = _text_signature(analysis["detected_text"])
    if signature != group_signature:
      groups.append((group_start, timestamp))
      group_start, group_signature = timestamp, signature
  groups.append((group_start, end))

  # Re-sample each group's midpoint for the analysis actually used to
  # decide face/text patching - a group's *boundary* sample (used above
  # only to find where the text changes) can land on a blurry transition
  # frame and make a clearly-visible face look undetected. Independent
  # across groups, so sampled concurrently too.
  midpoints = [sub_start + (sub_end - sub_start) / 2 for sub_start, sub_end in groups]
  group_frame_paths = [os.path.join(tmp_dir, f"{prefix}_group_{idx}_mid.jpg") for idx in range(len(groups))]
  with ThreadPoolExecutor(max_workers=_SAMPLE_WORKERS) as executor:
    group_analyses = list(executor.map(
        lambda args: _extract_and_analyse(video_path, args[0], args[1]),
        zip(midpoints, group_frame_paths),
    ))

  refined_groups: List[Tuple[float, float, Dict[str, Any], str]] = [
      (groups[idx][0], groups[idx][1], group_analyses[idx], group_frame_paths[idx])
      for idx in range(len(groups))
  ]
  return refined_groups


def build_scene_overrides(
    video_path: str,
    selected_scenes: List[Dict[str, Any]],
    language: str,
    width: int,
    height: int,
    tmp_dir: str,
) -> Tuple[List[Dict[str, float]], List[Optional[Dict[str, Any]]]]:
  """Returns (expanded_scenes, overrides), aligned 1:1.

  `expanded_scenes` subdivides `selected_scenes` wherever the on-screen text
  changes, so each distinct on-screen moment gets its own localization pass
  - pass `expanded_scenes` to combiner.render as its `selected_scenes`
  argument. Each override is {"mode": "slide"|"patch", "image_path": ...}
  or None (no person visible and no text detected - original footage is
  left exactly as uploaded). `width`/`height` must be the *source* video's
  resolution - overrides are composed pre-scale/crop, in the same
  coordinate space as the original footage.
  """
  expanded_scenes: List[Dict[str, float]] = []
  overrides: List[Optional[Dict[str, Any]]] = []

  for scene_idx, scene in enumerate(selected_scenes):
    groups = _sample_and_group(
        video_path, scene["start_time"], scene["end_time"], tmp_dir, f"scene{scene_idx}"
    )

    for group_idx, (start, end, analysis, source_frame_path) in enumerate(groups):
      expanded_scenes.append({"start_time": start, "end_time": end})
      prefix = f"scene{scene_idx}_{group_idx}"
      protected_texts = [t for t in analysis["detected_text"] if brand_kit.is_protected_text(t)]
      lines = [t for t in analysis["detected_text"] if not brand_kit.is_protected_text(t)]
      logging.info(
          "LOCALIZE - %s [%.2fs-%.2fs]: protected=%s translatable=%s",
          prefix, start, end, protected_texts, lines,
      )

      if analysis["face_count"] > 0:
        # A person is visible - can't swap just the model out of real
        # footage, so replace this moment with the matching locale photo.
        caption = ""
        if lines:
          translated_lines = agent_client.translate_lines(lines, language)
          caption = " • ".join(translated_lines)
        frame_path = os.path.join(tmp_dir, f"{prefix}_locale.png")
        EndCardService.compose_locale_frame(
            headline=caption,
            language=language,
            width=width,
            height=height,
            output_path=frame_path,
        )
        overrides.append({"mode": "slide", "image_path": frame_path})
        continue

      if not lines:
        # No person, no text to translate - leave the original footage
        # exactly as uploaded for this moment.
        overrides.append(None)
        continue

      text_boxes = [box for box in analysis["text_detections"] if not brand_kit.is_protected_text(box["text"])]
      protected_boxes = [box for box in analysis["text_detections"] if brand_kit.is_protected_text(box["text"])]
      translated_lines = agent_client.translate_lines(lines, language)
      translations = dict(zip(lines, translated_lines))
      logging.info("LOCALIZE - %s translations: %s", prefix, translations)
      for box in analysis["text_detections"]:
        b = box["box"] or {}
        logging.info(
            "LOCALIZE - %s box: text=%r protected=%s Left=%.3f Top=%.3f Width=%.3f Height=%.3f",
            prefix, box["text"], brand_kit.is_protected_text(box["text"]),
            b.get("Left", -1), b.get("Top", -1), b.get("Width", -1), b.get("Height", -1),
        )

      patch_path = os.path.join(tmp_dir, f"{prefix}_patch.png")
      EndCardService.compose_text_patches(
          text_boxes=text_boxes,
          translations=translations,
          language=language,
          width=width,
          height=height,
          output_path=patch_path,
          source_frame_path=source_frame_path,
          protected_boxes=protected_boxes,
      )
      overrides.append({"mode": "patch", "image_path": patch_path})

  return expanded_scenes, overrides
