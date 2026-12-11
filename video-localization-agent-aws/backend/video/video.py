"""VideoLocalizationAgent video service.

Replaces Google Cloud Video Intelligence with two AWS-native pieces:

1. Shot/scene-boundary detection via FFmpeg's scene-change filter.
   Rekognition has no equivalent to Video Intelligence's shot_annotations,
   so this is the AWS-side gap-filler called out in the migration plan.
2. Visual content analysis (labels, text, faces) via synchronous
   Amazon Rekognition Detect* calls on sampled frames - simpler than the
   async Start*/SNS pattern, which keeps the MVP infra-free.
"""

import json
import logging
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Sequence, Tuple

import boto3

import config as ConfigService

_rekognition_client = None


def _rekognition():
  # boto3 clients are thread-safe for concurrent calls, so this one client
  # is reused and fired at from multiple threads (see analyse_frame below
  # and the sampling loops in localizer.py/combiner.py) rather than paying
  # a fresh client/credential setup on every single frame.
  global _rekognition_client
  if _rekognition_client is None:
    _rekognition_client = boto3.client("rekognition", region_name=ConfigService.AWS_REGION)
  return _rekognition_client


def has_audio_stream(video_file_path: str) -> bool:
  """Returns whether the input has at least one audio stream.

  Many video ads (motion graphics, silent product shots) have no audio
  track at all, so this must be checked before attempting extraction.
  """
  result = subprocess.run(
      [
          ConfigService.FFPROBE_BIN,
          "-v", "error",
          "-select_streams", "a",
          "-show_entries", "stream=index",
          "-of", "json",
          video_file_path,
      ],
      check=True, capture_output=True, text=True,
  )
  return bool(json.loads(result.stdout).get("streams"))


def get_media_duration(input_file_path: str) -> float:
  """Returns the duration of a media file in seconds via ffprobe."""
  output = subprocess.run(
      [
          ConfigService.FFPROBE_BIN,
          "-i", input_file_path,
          "-show_entries", "format=duration",
          "-v", "quiet",
          "-of", "default=noprint_wrappers=1:nokey=1",
      ],
      check=True, capture_output=True, text=True,
  ).stdout
  return float(output)


def get_video_dimensions(video_file_path: str) -> Tuple[int, int]:
  """Returns (width, height) of the first video stream via ffprobe."""
  output = subprocess.run(
      [
          ConfigService.FFPROBE_BIN,
          "-v", "error",
          "-select_streams", "v:0",
          "-show_entries", "stream=width,height",
          "-of", "json",
          video_file_path,
      ],
      check=True, capture_output=True, text=True,
  ).stdout
  stream = json.loads(output)["streams"][0]
  return int(stream["width"]), int(stream["height"])


def get_frame_rate(video_file_path: str) -> float:
  """Returns the first video stream's frame rate via ffprobe."""
  output = subprocess.run(
      [
          ConfigService.FFPROBE_BIN,
          "-v", "error",
          "-select_streams", "v:0",
          "-show_entries", "stream=r_frame_rate",
          "-of", "json",
          video_file_path,
      ],
      check=True, capture_output=True, text=True,
  ).stdout
  numerator, denominator = json.loads(output)["streams"][0]["r_frame_rate"].split("/")
  return float(numerator) / float(denominator)


def detect_scenes(
    video_file_path: str,
    threshold: float = ConfigService.SCENE_DETECTION_THRESHOLD,
    min_segment_duration: float = ConfigService.MIN_SEGMENT_DURATION,
) -> List[Tuple[float, float]]:
  """Detects shot/scene-cut boundaries and returns a list of (start, end) segments.

  Uses FFmpeg's `select='gt(scene,threshold)'` filter, which emits a
  `pts_time` for every frame it judges to be a scene change.
  """
  duration = get_media_duration(video_file_path)

  result = subprocess.run(
      [
          ConfigService.FFMPEG_BIN,
          "-i", video_file_path,
          "-vf", f"select='gt(scene,{threshold})',showinfo",
          "-f", "null", "-",
      ],
      check=True, capture_output=True, text=True,
  )
  cut_points = [
      float(match) for match in re.findall(r"pts_time:([\d.]+)", result.stderr)
  ]

  boundaries = [0.0] + sorted(set(cut_points)) + [duration]
  segments: List[Tuple[float, float]] = []
  for start, end in zip(boundaries[:-1], boundaries[1:]):
    if segments and (end - start) < min_segment_duration:
      prev_start, _ = segments[-1]
      segments[-1] = (prev_start, end)
    elif end > start:
      segments.append((start, end))

  return segments


def extract_frame(video_file_path: str, timestamp: float, output_path: str) -> None:
  """Extracts a single JPEG frame at the given timestamp."""
  subprocess.run(
      [
          ConfigService.FFMPEG_BIN,
          "-y",
          "-ss", str(timestamp),
          "-i", video_file_path,
          "-frames:v", "1",
          "-q:v", "2",
          output_path,
      ],
      check=True, capture_output=True, text=True,
  )


def analyse_frame(frame_path: str) -> Dict[str, Any]:
  """Runs synchronous Rekognition Detect* calls on a single frame image.

  Returns raw label/text/face detections alongside a natural-language
  description string built only from what Rekognition actually returned -
  no information is invented beyond the detection results. Also captures
  each face's and detected-object instance's bounding box (fractions of
  the frame, {Left, Top, Width, Height}) - not just counts/names - so a
  caller can work out what region of the frame must stay visible after an
  aspect-ratio crop (see `salient_region`).
  """
  rekognition = _rekognition()
  with open(frame_path, "rb") as f:
    image_bytes = f.read()

  min_confidence = ConfigService.REKOGNITION_MIN_CONFIDENCE
  image = {"Bytes": image_bytes}

  # The 3 Detect* calls below are independent (same image, different
  # analyses) - firing them concurrently instead of one after another cuts
  # this function's latency roughly 3x, which matters a lot here since
  # it's called once per sampled frame, many times per render.
  with ThreadPoolExecutor(max_workers=3) as executor:
    labels_future = executor.submit(
        rekognition.detect_labels, Image=image, MinConfidence=min_confidence, MaxLabels=10
    )
    text_future = executor.submit(rekognition.detect_text, Image=image)
    faces_future = executor.submit(rekognition.detect_faces, Image=image)
    labels_response = labels_future.result()
    text_response = text_future.result()
    faces_response = faces_future.result()

  labels = [label["Name"] for label in labels_response.get("Labels", [])]
  # Rekognition only returns per-instance BoundingBoxes for "object"-style
  # labels (bottles, packaging, etc.), not scene attributes - so this is
  # already a reasonable proxy for "the product" without extra filtering.
  label_instances = [
      instance["BoundingBox"]
      for label in labels_response.get("Labels", [])
      for instance in label.get("Instances", [])
      if instance.get("BoundingBox") and instance.get("Confidence", 0) >= min_confidence
  ]

  text_detections = [
      {
          "text": detection["DetectedText"],
          "box": detection.get("Geometry", {}).get("BoundingBox", {}),
      }
      for detection in text_response.get("TextDetections", [])
      if detection.get("Type") == "LINE"
      and detection.get("Confidence", 0) >= min_confidence
  ]
  detected_text = [detection["text"] for detection in text_detections]

  face_boxes = [
      face["BoundingBox"]
      for face in faces_response.get("FaceDetails", [])
      if face.get("BoundingBox")
  ]
  face_count = len(face_boxes)

  description_parts = []
  if labels:
    description_parts.append(f"Visible: {', '.join(labels)}.")
  if face_count:
    description_parts.append(
        f"{face_count} face{'s' if face_count != 1 else ''} visible."
    )
  if detected_text:
    description_parts.append(f"On-screen text: {' / '.join(detected_text)}.")

  return {
      "labels": labels,
      "label_instances": label_instances,
      "detected_text": detected_text,
      "text_detections": text_detections,
      "face_boxes": face_boxes,
      "face_count": face_count,
      "description": " ".join(description_parts) or "No distinct objects, faces, or text detected.",
  }


def salient_region(analysis: Dict[str, Any]) -> Optional[Tuple[float, float, float, float]]:
  """Returns (left, top, right, bottom), as fractions of the frame, of the
  union of every face, product/object instance, and on-screen text box in
  an `analyse_frame` result - the region an aspect-ratio crop must keep in
  frame. Returns None if nothing was detected, so the caller can fall back
  to a plain center crop.
  """
  boxes = (
      list(analysis.get("face_boxes", []))
      + list(analysis.get("label_instances", []))
      + [d["box"] for d in analysis.get("text_detections", []) if d.get("box")]
  )
  if not boxes:
    return None

  left = min(b["Left"] for b in boxes)
  top = min(b["Top"] for b in boxes)
  right = max(b["Left"] + b["Width"] for b in boxes)
  bottom = max(b["Top"] + b["Height"] for b in boxes)
  return left, top, right, bottom


def subject_region(analysis: Dict[str, Any]) -> Optional[Tuple[float, float, float, float]]:
  """Like `salient_region`, but faces/product only - no on-screen text.

  Used to pick a crop window for a "crop to fill, no padding" render: the
  model/product is what a crop must keep in frame, whereas on-screen text
  can instead be redrawn at a new position if the crop would cut off its
  original spot (see combiner.render). Returns None if no face or product
  instance was detected.
  """
  boxes = list(analysis.get("face_boxes", [])) + list(analysis.get("label_instances", []))
  if not boxes:
    return None

  left = min(b["Left"] for b in boxes)
  top = min(b["Top"] for b in boxes)
  right = max(b["Left"] + b["Width"] for b in boxes)
  bottom = max(b["Top"] + b["Height"] for b in boxes)
  return left, top, right, bottom


def analyse_video(video_file_path: str) -> List[Dict[str, Any]]:
  """Detects scenes, samples a representative frame per scene, and analyses
  each with Rekognition.

  Returns a list of frame descriptions in the exact shape the Strands Video
  Analysis Agent expects: {start_time, end_time, description}.
  """
  import tempfile
  import os

  segments = detect_scenes(video_file_path)
  frames = []

  with tempfile.TemporaryDirectory() as tmp_dir:
    for index, (start, end) in enumerate(segments):
      midpoint = start + (end - start) / 2
      frame_path = os.path.join(tmp_dir, f"frame_{index}.jpg")
      extract_frame(video_file_path, midpoint, frame_path)
      analysis = analyse_frame(frame_path)
      frames.append({
          "start_time": round(start, 2),
          "end_time": round(end, 2),
          "description": analysis["description"],
      })
      logging.info(
          "ANALYSE - Segment #%d [%.2fs-%.2fs]: %s",
          index, start, end, analysis["description"],
      )

  return frames
