"""Branded localization overlays.

Two ways localized text/imagery gets composited into a render, both using
the brand's own design tokens (colors, margins) and script-correct fonts,
via Pillow + FFmpeg's `overlay`/`concat` - never `drawtext` (the static
FFmpeg build here has no freetype support):

- `compose_locale_frame`: the locale's lifestyle photo, full-bleed, with the
  translated caption drawn directly over it (serif display font, no
  background chip) - used only for scenes where a person/model appears in
  the original footage, since the model themselves can't be swapped out of
  real footage, only replaced with an equivalent locale shot.
- `compose_text_patches`: a transparent PNG with the translated line drawn
  directly over each given on-screen text box, in place of the original,
  with no background fill - used for every other scene, so the original
  footage (product shots, backgrounds) stays untouched and only the text
  changes.
"""

import json
import pathlib
from typing import Any, Dict, List, Optional, Tuple

import boto3
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

import brand_kit
import config as ConfigService

_rekognition_client = None


def _rekognition():
  global _rekognition_client
  if _rekognition_client is None:
    _rekognition_client = boto3.client("rekognition", region_name=ConfigService.AWS_REGION)
  return _rekognition_client


# Locale lifestyle photos are a small, fixed set of local assets reused for
# every render - detect each one's face box at most once per process rather
# than re-calling Rekognition on every scene that uses it.
_locale_face_box_cache: Dict[str, Optional[Tuple[float, float, float, float]]] = {}


def _locale_face_box(image_path: str) -> Optional[Tuple[float, float, float, float]]:
  """Returns (left, top, right, bottom), as fractions of the image, of the
  largest face Rekognition finds in the locale photo at `image_path` - or
  None if no face is detected. Used so a caption drawn over the photo can
  avoid the model's face instead of landing on top of it."""
  if image_path in _locale_face_box_cache:
    return _locale_face_box_cache[image_path]

  face_box = None
  try:
    with open(image_path, "rb") as f:
      image_bytes = f.read()
    response = _rekognition().detect_faces(Image={"Bytes": image_bytes})
    boxes = [face["BoundingBox"] for face in response.get("FaceDetails", []) if face.get("BoundingBox")]
    if boxes:
      largest = max(boxes, key=lambda b: b["Width"] * b["Height"])
      face_box = (
          largest["Left"], largest["Top"],
          largest["Left"] + largest["Width"], largest["Top"] + largest["Height"],
      )
  except Exception:
    face_box = None

  _locale_face_box_cache[image_path] = face_box
  return face_box

LOGO_PATH = (
    brand_kit.REFERENCE_ASSETS_DIR / "01_Logo" / "solvane_wordmark_tide.png"
)

# Fallback margins (px) for aspect ratios the brand tokens don't define
# (tokens only cover 1x1, 4x5, 9x16 - not 16:9).
DEFAULT_MARGIN = {"side": 60, "top": 60, "bottom": 60}


def _hex_to_rgb(hex_value: str) -> Tuple[int, int, int]:
  hex_value = hex_value.lstrip("#")
  return tuple(int(hex_value[i : i + 2], 16) for i in (0, 2, 4))


def _get_margin(tokens: Dict[str, Any], width: int, height: int) -> Dict[str, int]:
  aspect_key = {(1, 1): "1x1", (4, 5): "4x5", (9, 16): "9x16"}
  for (aw, ah), key in aspect_key.items():
    if abs(width / height - aw / ah) < 0.02:
      margin = tokens.get("margin_px", {}).get(key)
      if isinstance(margin, dict):
        return margin
      if isinstance(margin, (int, float)):
        return {"side": margin, "top": margin, "bottom": margin}
  return DEFAULT_MARGIN


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
  words = text.split(" ")
  lines, current = [], ""
  for word in words:
    candidate = f"{current} {word}".strip()
    if draw.textlength(candidate, font=font) <= max_width or not current:
      current = candidate
    else:
      lines.append(current)
      current = word
  if current:
    lines.append(current)
  return "\n".join(lines)


def compose_locale_frame(
    headline: str,
    language: str,
    width: int,
    height: int,
    output_path: str,
) -> str:
  """Renders the locale's lifestyle photo full-bleed, with the translated
  on-screen text for this moment (if any) drawn directly over it.

  No panel/box/chip treatment - just the photo, the brand logo (a static
  image asset, so the brand name itself is never touched by translation),
  and the caption in the brand's serif display font with a thin stroke for
  legibility, matching the original ad's own large-headline typography.
  """
  locale = brand_kit.get_localized_asset(language)
  with open(brand_kit.TOKENS_PATH, encoding="utf-8") as f:
    tokens = json.load(f)

  colors = tokens.get("color", {})
  chip_color = _hex_to_rgb(colors.get("linen", {}).get("value", "#FBF7F2"))
  text_color = _hex_to_rgb(colors.get("tide", {}).get("value", "#1F3A3D"))
  font_path = (
      locale["display_font_path"] if locale
      else str(brand_kit.FONTS_DIR / brand_kit.DEFAULT_DISPLAY_FONT_FILE)
  )

  canvas = Image.new("RGB", (width, height), chip_color)
  face_box_canvas = None
  if locale and pathlib.Path(locale["image_path"]).exists():
    bg_image = Image.open(locale["image_path"]).convert("RGB")
    orig_width, orig_height = bg_image.width, bg_image.height
    bg_ratio = max(width / bg_image.width, height / bg_image.height)
    new_size = (int(bg_image.width * bg_ratio), int(bg_image.height * bg_ratio))
    bg_image = bg_image.resize(new_size)
    crop_box = (
        (new_size[0] - width) // 2,
        (new_size[1] - height) // 2,
        (new_size[0] - width) // 2 + width,
        (new_size[1] - height) // 2 + height,
    )
    canvas.paste(bg_image.crop(crop_box), (0, 0))

    # Map the model's face (detected in the source photo's own coordinate
    # space) into this canvas's pixel space, so the caption below can be
    # placed in whichever margin the face doesn't occupy, instead of
    # always anchoring to the bottom - which, after a tight crop, can land
    # squarely on the model's face for a crop/aspect ratio this photo
    # wasn't shot for.
    face_box = _locale_face_box(locale["image_path"])
    if face_box:
      fx0, fy0, fx1, fy1 = face_box
      face_box_canvas = (
          fx0 * orig_width * bg_ratio - crop_box[0],
          fy0 * orig_height * bg_ratio - crop_box[1],
          fx1 * orig_width * bg_ratio - crop_box[0],
          fy1 * orig_height * bg_ratio - crop_box[1],
      )

  overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
  draw = ImageDraw.Draw(overlay)
  margin = _get_margin(tokens, width, height)
  side_margin = margin.get("side", DEFAULT_MARGIN["side"])
  top_margin = margin.get("top", DEFAULT_MARGIN["top"])
  bottom_margin = margin.get("bottom", DEFAULT_MARGIN["bottom"])
  logo_height = 0

  if LOGO_PATH.exists():
    logo = Image.open(LOGO_PATH).convert("RGBA")
    logo_width = width // 4
    logo_height = int(logo.height * (logo_width / logo.width))
    logo = logo.resize((logo_width, logo_height))
    overlay.paste(logo, (side_margin, top_margin // 2), logo)

  if headline:
    pad_x, pad_y = 24, 16
    max_text_width = width - 2 * side_margin - 2 * pad_x

    # Zones the caption could go in without landing on the face: below it
    # (down to the bottom margin) or above it, below the logo. Falls back
    # to the bottom zone (old behaviour) when no face was detected at all.
    if face_box_canvas:
      face_top, face_bottom = max(0, face_box_canvas[1]), min(height, face_box_canvas[3])
      # Rekognition's face box runs roughly eyebrows-to-chin - it excludes
      # hair/forehead above it, which still visually reads as "the model".
      # Pad the top edge used for zone sizing so a caption placed above
      # the face doesn't end up brushing against her hairline.
      hair_buffer = 0.35 * (face_bottom - face_top)
      face_top_for_zone = max(0, face_top - hair_buffer)
      zone_above_h = face_top_for_zone - (top_margin // 2 + logo_height + pad_y)
      zone_below_h = (height - bottom_margin) - face_bottom
      if zone_below_h >= zone_above_h:
        zone_top, zone_h = face_bottom, max(zone_below_h, 0)
      else:
        zone_top, zone_h = top_margin // 2 + logo_height + pad_y, max(zone_above_h, 0)
    else:
      zone_top, zone_h = None, height - bottom_margin  # anchored from the bottom below

    font_size = max(20, width // 20)
    min_font_size = max(18, height // 45)  # stay legible - don't shrink into illegibility
    font = ImageFont.truetype(font_path, size=font_size)
    wrapped = _wrap_text(draw, headline, font, max_text_width)
    text_bbox = draw.multiline_textbbox((0, 0), wrapped, font=font)
    text_h = text_bbox[3] - text_bbox[1]
    # Shrink the font until the wrapped caption actually fits the safe
    # zone's height - a long translation (languages routinely need more
    # characters than the English original) would otherwise overflow out
    # of the safe zone and back onto the face.
    while font_size > min_font_size and text_h + 2 * pad_y > zone_h:
      font_size -= 1
      font = ImageFont.truetype(font_path, size=font_size)
      wrapped = _wrap_text(draw, headline, font, max_text_width)
      text_bbox = draw.multiline_textbbox((0, 0), wrapped, font=font)
      text_h = text_bbox[3] - text_bbox[1]

    text_x0 = side_margin + pad_x
    if zone_top is None:
      text_y0 = height - bottom_margin - text_h - pad_y
    else:
      text_y0 = zone_top + max(0, (zone_h - text_h)) / 2

    # A long translation at a legible size can still outgrow the safe zone
    # this photo leaves clear around the face (close-crop portraits at an
    # aspect ratio far from the source photo's 2:3 can leave very little
    # room either side) - when that happens, a feathered scrim goes behind
    # the text so it stays readable and looks deliberate instead of a flat
    # chip, the same treatment already used for crop-relocated captions
    # elsewhere (see compose_caption_overlay) when they have nowhere
    # guaranteed-clear to land either.
    if zone_top is not None and text_h + 2 * pad_y > zone_h:
      text_y0 = max(0, min(text_y0, height - text_h - pad_y))
      scrim_box = (
          max(0, int(text_x0 - pad_x)), max(0, int(text_y0 - pad_y)),
          min(width, int(text_x0 + max_text_width + pad_x)), min(height, int(text_y0 + text_h + pad_y)),
      )
      scrim_mask = Image.new("L", (width, height), 0)
      ImageDraw.Draw(scrim_mask).rectangle(scrim_box, fill=190)
      scrim_mask = scrim_mask.filter(ImageFilter.GaussianBlur(radius=24))
      scrim_layer = Image.new("RGBA", (width, height), (*chip_color, 0))
      scrim_layer.putalpha(scrim_mask)
      overlay = Image.alpha_composite(overlay, scrim_layer)
      draw = ImageDraw.Draw(overlay)

    # No background chip and no stroke otherwise - the caption sits directly on the
    # photo exactly as the brand's own on-screen typography would.
    draw.multiline_text(
        (text_x0, text_y0), wrapped, font=font, fill=text_color,
    )

  composited = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
  composited.save(output_path)
  return output_path


def compose_text_patches(
    text_boxes: List[Dict[str, Any]],
    translations: Dict[str, str],
    language: str,
    width: int,
    height: int,
    output_path: str,
    source_frame_path: str = "",
    protected_boxes: Optional[List[Dict[str, Any]]] = None,
) -> str:
  """Transparent PNG with the translated line drawn directly over each
  given text box, in place of the original - no flat brand-colored patch.

  The untranslated original text must be fully hidden, or it shows through
  underneath the translated line. Rather than a flat highlighter box, this
  samples a margin-padded crop of that box's own patch of the source frame
  (via `source_frame_path`), blurs it, then crops back down to the box's
  exact bounds and pastes it at full opacity - so the original text is
  completely covered (no partial-opacity gaps the old text can bleed
  through) while the fill still blends with its surroundings instead of
  reading as a sticker, since its content is the frame's own local
  background rather than an unrelated flat color.

  `text_boxes` items are {"text": ..., "box": {Left, Top, Width, Height}}
  (Rekognition DetectText LINE detections, fractions of the frame size).
  Boxes with no entry in `translations` (e.g. the brand/product name, which
  callers should have excluded) are left untouched.

  `protected_boxes` (same {"text", "box"} shape) are boxes callers
  deliberately excluded from `text_boxes` - e.g. the brand/product name -
  that must stay fully visible and untouched. Without this, a nearby
  translatable box's own padding/heal region can extend past its own
  bounds into a protected box sitting right next to it (on-screen captions
  are often stacked tight against the product name) and blur over part of
  it. Each translatable box's padding is capped so it never crosses into
  a protected box's bounds.
  """
  locale = brand_kit.get_localized_asset(language)
  with open(brand_kit.TOKENS_PATH, encoding="utf-8") as f:
    tokens = json.load(f)

  colors = tokens.get("color", {})
  dark_text_color = _hex_to_rgb(colors.get("tide", {}).get("value", "#1F3A3D"))
  light_text_color = _hex_to_rgb(colors.get("linen", {}).get("value", "#FBF7F2"))
  font_path = locale["font_path"] if locale else str(brand_kit.FONTS_DIR / brand_kit.DEFAULT_FONT_FILE)

  source_frame = None
  if source_frame_path and pathlib.Path(source_frame_path).exists():
    source_frame = Image.open(source_frame_path).convert("RGB")
    if source_frame.size != (width, height):
      source_frame = source_frame.resize((width, height))

  overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
  draw = ImageDraw.Draw(overlay)
  pad = 10

  protected_rects = []
  for item in protected_boxes or []:
    pbox = item.get("box")
    if not pbox:
      continue
    protected_rects.append((
        int(pbox["Left"] * width), int(pbox["Top"] * height),
        int((pbox["Left"] + pbox["Width"]) * width), int((pbox["Top"] + pbox["Height"]) * height),
    ))

  for item in text_boxes:
    translated = translations.get(item["text"])
    if not translated:
      continue
    box = item["box"]
    if not box:
      continue

    raw_x0 = int(box["Left"] * width)
    raw_y0 = int(box["Top"] * height)
    raw_x1 = raw_x0 + int(box["Width"] * width)
    raw_y1 = raw_y0 + int(box["Height"] * height)

    # Cap the padding on each side individually so the padded box never
    # crosses into a protected box sitting right next to it - a tight cap
    # (even 0) on the side facing a neighbor still leaves full padding on
    # the other three sides.
    pad_left = pad_top = pad_right = pad_bottom = pad
    for prx0, pry0, prx1, pry1 in protected_rects:
      vertical_overlap = raw_y0 < pry1 and raw_y1 > pry0
      horizontal_overlap = raw_x0 < prx1 and raw_x1 > prx0
      if vertical_overlap and prx1 <= raw_x0:
        pad_left = min(pad_left, max(0, raw_x0 - prx1))
      if vertical_overlap and prx0 >= raw_x1:
        pad_right = min(pad_right, max(0, prx0 - raw_x1))
      if horizontal_overlap and pry1 <= raw_y0:
        pad_top = min(pad_top, max(0, raw_y0 - pry1))
      if horizontal_overlap and pry0 >= raw_y1:
        pad_bottom = min(pad_bottom, max(0, pry0 - raw_y1))

    x0 = max(0, raw_x0 - pad_left)
    y0 = max(0, raw_y0 - pad_top)
    x1 = min(width, raw_x1 + pad_right)
    y1 = min(height, raw_y1 + pad_bottom)
    box_w, box_h = x1 - x0, y1 - y0
    if box_w <= 0 or box_h <= 0:
      continue

    font_size = max(12, int(box_h * 0.6))
    font = ImageFont.truetype(font_path, size=font_size)
    wrapped = _wrap_text(draw, translated, font, box_w - 2 * pad)
    text_bbox = draw.multiline_textbbox((0, 0), wrapped, font=font)
    while font_size > 10 and (
        text_bbox[2] - text_bbox[0] > box_w - 2 * pad
        or text_bbox[3] - text_bbox[1] > box_h - 2 * pad
    ):
      font_size -= 1
      font = ImageFont.truetype(font_path, size=font_size)
      wrapped = _wrap_text(draw, translated, font, box_w - 2 * pad)
      text_bbox = draw.multiline_textbbox((0, 0), wrapped, font=font)

    # Hide the original text first. Sample this box's surrounding ring in
    # the source frame - not the box interior itself, which also contains
    # the original glyphs - so a flat-color highlight/chip the original ad
    # already had behind this text (common for on-screen captions) is
    # measured accurately instead of getting muddied by the letter pixels
    # averaged into it. "Heal" the glyph area with that sampled color, then
    # blur the whole patch for soft edges. The result reproduces the
    # original chip's own color when there is one (so the translated text
    # sits inside the same highlight instead of floating standalone over a
    # mismatched patch) and still blends naturally into a plain photo
    # background when there is no chip.
    patch_fill_color = light_text_color
    if source_frame is not None:
      margin = max(10, min(box_w, box_h) // 2)
      sx0, sy0 = max(0, x0 - margin), max(0, y0 - margin)
      sx1, sy1 = min(width, x1 + margin), min(height, y1 + margin)
      region = source_frame.crop((sx0, sy0, sx1, sy1)).convert("RGB")

      inner_box = (x0 - sx0, y0 - sy0, x0 - sx0 + box_w, y0 - sy0 + box_h)
      ring_mask = Image.new("L", region.size, 255)
      ImageDraw.Draw(ring_mask).rectangle(inner_box, fill=0)
      ring_color = tuple(int(c) for c in ImageStat.Stat(region, mask=ring_mask).mean[:3])

      healed = region.copy()
      healed.paste(
          Image.new("RGB", (box_w, box_h), ring_color), inner_box[:2]
      )
      blur_radius = max(10, min(box_w, box_h) // 2)
      healed = healed.filter(ImageFilter.GaussianBlur(radius=blur_radius))
      patch = healed.crop(inner_box)
      overlay.paste(patch.convert("RGBA"), (x0, y0))

      luminance = 0.299 * ring_color[0] + 0.587 * ring_color[1] + 0.114 * ring_color[2]
      patch_fill_color = dark_text_color if luminance > 150 else light_text_color

    # Then draw the translated line on top, in whichever of the brand's two
    # text colors contrasts best against this patch, for clear legibility
    # regardless of what was behind the original text. No stroke, no
    # highlighter chip - just clean, readable type on the blended patch.
    text_w, text_h = text_bbox[2] - text_bbox[0], text_bbox[3] - text_bbox[1]
    # Clamp instead of pure centering: if the translation still needs more
    # room than this box has even after the shrink loop above (longer
    # languages routinely need more space than the English original), a
    # centered offset goes negative and the text starts above/left of the
    # box - directly on top of whatever line sits above it (which can be
    # the protected brand/product name). Clamping keeps the overflow
    # pointed down/right into this box's own empty space below/beside it,
    # never back into the line above.
    text_x = x0 + max(0, (box_w - text_w) / 2)
    text_y = y0 + max(0, (box_h - text_h) / 2)
    draw.multiline_text(
        (text_x, text_y), wrapped, font=font, align="center", fill=patch_fill_color,
    )

  overlay.save(output_path)
  return output_path


def compose_caption_overlay(
    text: str,
    language: str,
    width: int,
    height: int,
    position: str,
    output_path: str,
) -> str:
  """Transparent PNG with `text` drawn fresh in the brand's own type style,
  at the frame's top or bottom margin, backed by a soft feathered scrim.

  Used by combiner.render's "crop" fit mode: when a content-aware crop has
  to zoom in on the model/product and that crop would cut off the
  original on-screen caption at its original position, this redraws the
  same caption at whichever margin the crop left clearest instead of
  losing it. Unlike the rest of this module, this does use a background -
  a soft-edged, partially-transparent scrim rather than a flat chip -
  because this text has nowhere guaranteed-clear to land: an aggressive
  crop can leave the model filling almost the entire frame, so without
  some contrast aid the relocated caption would be unreadable sitting
  directly on a face. No stroke either way.
  """
  locale = brand_kit.get_localized_asset(language)
  with open(brand_kit.TOKENS_PATH, encoding="utf-8") as f:
    tokens = json.load(f)

  colors = tokens.get("color", {})
  text_color = _hex_to_rgb(colors.get("tide", {}).get("value", "#1F3A3D"))
  scrim_color = _hex_to_rgb(colors.get("linen", {}).get("value", "#FBF7F2"))
  font_path = locale["font_path"] if locale else str(brand_kit.FONTS_DIR / brand_kit.DEFAULT_FONT_FILE)

  overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
  draw = ImageDraw.Draw(overlay)
  margin = max(24, width // 24)
  font_size = max(16, height // 18)
  font = ImageFont.truetype(font_path, size=font_size)
  # `text` may already contain multiple distinct caption lines (several
  # relocated texts joined with "\n") - _wrap_text only handles a single
  # logical line, so wrap each one separately before rejoining.
  wrapped = "\n".join(
      _wrap_text(draw, line, font, width - 2 * margin) for line in text.split("\n")
  )
  text_bbox = draw.multiline_textbbox((0, 0), wrapped, font=font)
  text_w, text_h = text_bbox[2] - text_bbox[0], text_bbox[3] - text_bbox[1]

  x = (width - text_w) / 2
  y = margin if position == "top" else height - margin - text_h

  pad_x, pad_y, feather = 28, 20, 24
  scrim_box = (
      max(0, int(x - pad_x)), max(0, int(y - pad_y)),
      min(width, int(x + text_w + pad_x)), min(height, int(y + text_h + pad_y)),
  )
  scrim_mask = Image.new("L", (width, height), 0)
  ImageDraw.Draw(scrim_mask).rectangle(scrim_box, fill=190)
  scrim_mask = scrim_mask.filter(ImageFilter.GaussianBlur(radius=feather))
  scrim_layer = Image.new("RGBA", (width, height), (*scrim_color, 0))
  scrim_layer.putalpha(scrim_mask)
  overlay = Image.alpha_composite(overlay, scrim_layer)
  draw = ImageDraw.Draw(overlay)

  draw.multiline_text((x, y), wrapped, font=font, align="center", fill=text_color)

  overlay.save(output_path)
  return output_path
