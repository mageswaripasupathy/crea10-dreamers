"""Brand kit lookup.

Maps a requested localization language to the matching locale lifestyle
image and font from the brand's design tokens (reference_assets/), so
localized text assets come paired with on-brand, locale-correct creative -
not just translated copy.
"""

import difflib
import json
import pathlib
from typing import Any, Dict, Optional

REFERENCE_ASSETS_DIR = pathlib.Path(__file__).parent / "reference_assets"
TOKENS_PATH = REFERENCE_ASSETS_DIR / "06_Design_Tokens" / "solvane_tokens.json"
LIFESTYLE_DIR = REFERENCE_ASSETS_DIR / "03_Lifestyle"
BG_MUSIC_DIR = REFERENCE_ASSETS_DIR / "07_BG_Music"
FONTS_DIR = pathlib.Path(__file__).parent / "fonts"

# Maps a language (lowercased, keyword-matched) to a locale lifestyle image's
# country code, the design-token font name appropriate for that script, and
# the actual font files to render it with (the tokens only name fonts like
# "Noto Sans Devanagari" - the files themselves live in fonts/). `font_file`
# is the brand's body/chip style (matches the original ad's claim-chip/CTA
# text); `display_font_file` is a serif display style, matching the
# original ad's own large headline typography (e.g. "Bodoni Moda" for
# Latin, which these Noto Serif faces approximate for scripts with no exact
# brand-font equivalent available locally).
LANGUAGE_LOCALES = {
    "arabic": {
        "country": "AE", "font_key": "arabic", "font_file": "NotoKufiArabic.ttf",
        "display_font_file": "NotoNaskhArabic.ttf",
    },
    "portuguese": {
        "country": "BR", "font_key": "body_latin", "font_file": "NotoSansLatin.ttf",
        "display_font_file": "NotoSerifLatin.ttf",
    },
    "english": {
        "country": "GB", "font_key": "body_latin", "font_file": "NotoSansLatin.ttf",
        "display_font_file": "NotoSerifLatin.ttf",
    },
    "hindi": {
        "country": "IN", "font_key": "devanagari", "font_file": "NotoSansDevanagari.ttf",
        "display_font_file": "NotoSerifDevanagari.ttf",
    },
    "japanese": {
        "country": "JP", "font_key": "japanese_body", "font_file": "NotoSansJP.ttf",
        "display_font_file": "NotoSerifJP.ttf",
    },
}
DEFAULT_FONT_FILE = "NotoSansLatin.ttf"
DEFAULT_DISPLAY_FONT_FILE = "NotoSerifLatin.ttf"

# Brand/product name text that must never be translated or patched over when
# localizing on-screen text - only the surrounding claim text changes.
PROTECTED_TERMS = ["SOLVANE", "HYDRA VEIL"]


def is_protected_text(text: str) -> bool:
  """Whether `text` is (or closely OCR-misreads) the brand/product name.

  Rekognition occasionally misreads a stylized brand wordmark (e.g.
  "SOLVANE" as "SOLVINE" on an italic/slanted font), so this also catches
  close misreads via a similarity ratio, not just an exact substring.

  The brand's own wordmark is set in wide letter-spacing (e.g. the logo
  reads "S O L V A N E"), which Rekognition's text detection reproduces
  literally - every inserted space pulls the ratio against "SOLVANE" down
  below the 0.75 cutoff (down to ~0.70), so the spaced-out wordmark was
  silently falling through as ordinary (translatable) text. Checking a
  whitespace-collapsed copy alongside the original catches that case
  without affecting anything else, since genuine ad copy practically never
  single-letter-spaces every word.
  """
  # A trademark/registered-mark symbol is a near-unambiguous signal on its
  # own: ordinary ad claim copy never carries one, only the actual brand/
  # product name does. Rekognition can misread the surrounding letters of
  # a heavily stylized wordmark badly enough that no amount of string-
  # similarity tuning recovers it (e.g. "Hydra Veil (TM)" has been read
  # back as "II dra \ eil(TM) Serum" - "H"->"II" and "V"->"\" wreck the
  # ratio against "HYDRA VEIL" long before the symbol itself does), so
  # this check is checked first and short-circuits the rest.
  if "™" in text or "®" in text:
    return True

  upper = text.upper().strip()
  upper_nospace = "".join(upper.split())
  for term in PROTECTED_TERMS:
    term_nospace = term.replace(" ", "")
    if term in upper or term_nospace in upper_nospace:
      return True
    if difflib.SequenceMatcher(None, term_nospace, upper_nospace).ratio() > 0.75:
      return True
    if difflib.SequenceMatcher(None, term, upper).ratio() > 0.75:
      return True
  return False


def _load_tokens() -> Dict[str, Any]:
  with open(TOKENS_PATH, encoding="utf-8") as f:
    return json.load(f)


def get_localized_asset(language: str) -> Optional[Dict[str, Any]]:
  """Returns the matching locale lifestyle image path + font for a language.

  Falls back to the brand's global lifestyle image and default Latin body
  font for languages with no specific locale asset.
  """
  if not TOKENS_PATH.exists():
    return None

  tokens = _load_tokens()
  language_key = language.strip().lower()
  locale = LANGUAGE_LOCALES.get(language_key)

  if locale:
    country = locale["country"]
    font_key = locale["font_key"]
    font_file = locale["font_file"]
    display_font_file = locale["display_font_file"]
  else:
    country = "global"
    font_key = "body_latin"
    font_file = DEFAULT_FONT_FILE
    display_font_file = DEFAULT_DISPLAY_FONT_FILE

  image_path = LIFESTYLE_DIR / f"solvane_lifestyle_{country}_2x3.png"
  if not image_path.exists():
    image_path = LIFESTYLE_DIR / "solvane_lifestyle_global_2x3.png"

  font = tokens.get("font", {}).get(font_key, tokens.get("font", {}).get("body_latin"))

  return {
      "country": country,
      "font": font,
      "font_path": str(FONTS_DIR / font_file),
      "display_font_path": str(FONTS_DIR / display_font_file),
      "image_path": str(image_path),
      "image_asset": f"reference_assets/03_Lifestyle/{image_path.name}",
      "brand_colors": tokens.get("color", {}),
  }


def get_bg_music_path(language: str) -> Optional[str]:
  """Returns the locale-matched background music track for a language.

  Reuses the same language -> country mapping as `get_localized_asset`
  (reference_assets/07_BG_Music/ has one MP3 per `LANGUAGE_LOCALES` country
  code). Falls back to the English/GB track for languages with no specific
  locale asset, since that's the brand's default track; returns None only
  if even that fallback file is missing.
  """
  language_key = language.strip().lower()
  locale = LANGUAGE_LOCALES.get(language_key)
  country = locale["country"] if locale else LANGUAGE_LOCALES["english"]["country"]

  music_path = BG_MUSIC_DIR / f"solvane_music_{country}.mp3"
  if not music_path.exists():
    music_path = BG_MUSIC_DIR / f"solvane_music_{LANGUAGE_LOCALES['english']['country']}.mp3"
  return str(music_path) if music_path.exists() else None
