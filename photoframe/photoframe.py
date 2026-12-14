#!/usr/bin/env python3
"""Inky Impression 7.3" digital photo frame.

Displays 480x800 portrait photos on a PIM773 Inky Impression 7.3"
(800x480 native, 6-colour Spectra) and rotates them every 20 minutes.
The current weather and the photo's EXIF capture date and place are drawn
directly over the bottom of each photo (no banner).

Designed to run headless on Raspberry Pi OS Lite under systemd.
"""

import argparse
import copy
import json
import logging
import math
import os
import random
import re
import signal
import sys
import threading
import time
import urllib.parse
import urllib.request
from contextlib import suppress
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

LOG = logging.getLogger("photoframe")

WIDTH, HEIGHT = 480, 800
NATIVE_WIDTH, NATIVE_HEIGHT = 800, 480

BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
ROTATE_90 = getattr(Image, "Transpose", Image).ROTATE_90
ROTATE_270 = getattr(Image, "Transpose", Image).ROTATE_270

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    IMAGE_EXTENSIONS |= {".heic", ".heif"}
except (ImportError, OSError, RuntimeError):
    pass

# EXIF tags. Numeric constants keep this working on Pillow 9, which has no
# ExifTags.IFD / ExifTags.GPS.
EXIF_DATETIME = 306
EXIF_EXIF_IFD = 34665
EXIF_GPS_IFD = 34853
EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATETIME_DIGITIZED = 36868

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

DEFAULT_CONFIG = {
    "image_dir": "image",
    "state_dir": ".state",
    "refresh_minutes": 20,
    "display": {
        "rotate": 90,
        # Spectra 6 sweet spot: 0.35 keeps skin tones realistic instead of
        # blobbing, with contrast/brightness lifts to recover face detail.
        "saturation": 0.35,
        "color": 1.0,
        "contrast": 1.25,
        "brightness": 1.1,
    },
    "footer": {"height": 140},
    "fonts": {
        "bold": "",
        "regular": "",
        # sizes.symbol sets the size of the drawn weather symbol.
        "sizes": {"place": 26, "date": 21, "temperature": 63, "symbol": 42},
    },
    "metadata": {
        "reverse_geocode": True,
        "coordinates_fallback": True,
        "show_unknown": False,
        "sidecar": "image/metadata.json",
    },
    "weather": {
        "location": "McLean",
        "country_code": "US",
        "admin1": "Virginia",
        "units": "metric",
        "retries": 3,
        "retry_delay_seconds": 10,
    },
    "dashboard": {
        "mode": "photos",
        "schedule_hours": "06:30-10:00",
        "step_hours": 3,
        "use_24h": False,
        "content": "both",
        "online_wisdom": False,
        "custom_text": "",
        "custom_source": "",
        "custom_kind": "note",
    },
}

BOLD_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
]
REGULAR_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
]

# WMO weather codes returned by Open-Meteo, mapped to a label and icon key.
WMO_CONDITIONS = {
    0: ("Clear sky", "clear"),
    1: ("Mainly clear", "partly"),
    2: ("Partly cloudy", "partly"),
    3: ("Overcast", "cloudy"),
    45: ("Fog", "fog"),
    48: ("Fog", "fog"),
    51: ("Drizzle", "drizzle"),
    53: ("Drizzle", "drizzle"),
    55: ("Drizzle", "drizzle"),
    56: ("Icy drizzle", "drizzle"),
    57: ("Icy drizzle", "drizzle"),
    61: ("Rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Rain", "rain"),
    66: ("Freezing rain", "rain"),
    67: ("Freezing rain", "rain"),
    71: ("Snow", "snow"),
    73: ("Snow", "snow"),
    75: ("Snow", "snow"),
    77: ("Snow grains", "snow"),
    80: ("Showers", "rain"),
    81: ("Showers", "rain"),
    82: ("Showers", "rain"),
    85: ("Snow showers", "snow"),
    86: ("Snow showers", "snow"),
    95: ("Thunderstorm", "thunder"),
    96: ("Thunderstorm", "thunder"),
    99: ("Thunderstorm", "thunder"),
}

# Weather symbols are drawn from shapes (see icon_mask): the fonts installed
# on the Pi do not carry the Unicode weather glyphs, which rendered as an
# empty box, and the Spectra 6 palette could not show colour emoji anyway.

USER_AGENT = "rp-inky-photoframe/1.0 (+https://github.com/kiagithub/rp-inky)"
HTTP_TIMEOUT = 15
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"


@dataclass
class PhotoMeta:
    """Metadata shown in the footer for one photo."""

    taken: Optional[date] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    place: Optional[str] = None


@dataclass
class Weather:
    """Current and hourly weather forecast."""

    temperature: Optional[float] = None
    code: Optional[int] = None
    is_day: Optional[bool] = None
    rain_chance: Optional[int] = None
    high: Optional[float] = None
    low: Optional[float] = None
    hourly: Optional[list[dict[str, Any]]] = None
    location_name: Optional[str] = None
    fetched_at: Optional[str] = None

    @classmethod
    def from_dict(cls, data):
        """Build a Weather from a cached dictionary, ignoring unknown keys."""
        if not isinstance(data, dict):
            raise TypeError("Weather cache entry must be a dictionary")
        names = {field.name for field in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in names})


@dataclass
class Fonts:
    """Font objects used by the renderer."""

    place: Any
    date: Any
    temp: Any
    placeholder_title: Any
    placeholder_body: Any
    placeholder_path: Any


def text_metrics(font, text):
    """Return (width, height, offset_x, offset_y) for text in a font.

    Pillow 9's built-in bitmap fallback only has getsize(); FreeType fonts and
    Pillow 10+ expose getbbox(). Supporting both keeps local previews working.
    """
    if hasattr(font, "getbbox"):
        bbox = font.getbbox(text)
        return max(0, bbox[2] - bbox[0]), max(0, bbox[3] - bbox[1]), bbox[0], bbox[1]
    if hasattr(font, "getsize"):
        width, height = font.getsize(text)
        return max(0, width), max(0, height), 0, 0
    return 0, 0, 0, 0


def text_width(font, text):
    """Return the rendered width of text."""
    return text_metrics(font, text)[0]


def text_mask(text, font):
    """Render text to a hard-edged 1-bit mask.

    Thresholding avoids grey anti-aliased pixels that would otherwise be
    dithered into red/green/yellow fringes by the 6-colour panel.
    """
    width, height, offset_x, offset_y = text_metrics(font, text)
    if width <= 0 or height <= 0:
        return None
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).text((-offset_x, -offset_y), text, font=font, fill=255)
    return mask.point(lambda pixel: 255 if pixel >= 128 else 0)


def paste_text(canvas, xy, text, font, fill, shadow=0, shadow_fill=BLACK):
    """Paste crisp text onto the canvas in a solid palette colour.

    A positive shadow offset first pastes the same mask in shadow_fill,
    offset down and to the right, so text stays readable over photos.
    """
    if not text:
        return
    mask = text_mask(text, font)
    if mask is not None:
        if shadow:
            canvas.paste(shadow_fill, (xy[0] + shadow, xy[1] + shadow), mask)
        canvas.paste(fill, xy, mask)


def paste_centered(canvas, y, text, font, fill, max_width=WIDTH - 80):
    """Paste text centred horizontally."""
    text = truncate_text(text, font, max_width)
    x = max(0, (canvas.width - text_width(font, text)) // 2)
    paste_text(canvas, (x, y), text, font, fill)


def truncate_text(text, font, max_width):
    """Truncate text with an ellipsis so it fits max_width."""
    if text_width(font, text) <= max_width:
        return text
    ellipsis = "..."
    while text and text_width(font, text + ellipsis) > max_width:
        text = text[:-1]
    return (text.rstrip() + ellipsis) if text else ellipsis


def _first_existing(paths):
    for path in paths:
        if not path:
            continue
        candidate = Path(path).expanduser()
        if candidate.is_file():
            return str(candidate)
    return None


def _load_font(path, size):
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            LOG.warning("Could not load font %s; using the default font", path)
    try:
        # Pillow >= 10.1 returns a scalable default font for a given size,
        # so text stays readable even when no TrueType font is installed.
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def weather_code_info(code):
    """Return (label, icon key) for a WMO weather code."""
    return WMO_CONDITIONS.get(code, ("Unknown", "unknown"))


def icon_mask(icon, is_day=True, size=42):
    """Render a weather symbol as a hard-edged 1-bit mask.

    The symbols are drawn from PIL shapes rather than font glyphs because
    the fonts available on the Pi do not carry the Unicode weather glyphs
    (they rendered as an empty box).
    """
    size = max(8, int(size))
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)

    def cloud(x, y, w):
        """Draw a cloud with its bounding box top-left at (x, y)."""
        r = w * 0.24
        h = w * 0.62
        draw.ellipse([x, y + h - 2 * r, x + 2 * r, y + h], fill=255)
        draw.ellipse([x + w - 2 * r, y + h - 2 * r, x + w, y + h], fill=255)
        draw.ellipse([x + w * 0.28, y, x + w * 0.28 + 2 * r, y + 2 * r], fill=255)
        draw.rectangle([x + r, y + h - r, x + w - r, y + h], fill=255)

    def sun(cx, cy, r):
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
        inner = r + max(2.0, size * 0.05)
        outer = r + max(4.0, size * 0.16)
        for i in range(8):
            angle = math.pi * i / 4
            draw.line(
                [
                    cx + inner * math.cos(angle),
                    cy + inner * math.sin(angle),
                    cx + outer * math.cos(angle),
                    cy + outer * math.sin(angle),
                ],
                fill=255,
                width=max(2, size // 14),
            )

    def drops(y0, y1):
        for i in range(3):
            x = size * (0.32 + 0.18 * i)
            draw.line([x, y0, x + size * 0.05, y1], fill=255, width=max(2, size // 12))

    if icon == "clear":
        if is_day:
            sun(size / 2, size / 2, size * 0.22)
        else:  # crescent moon: a disc with an offset disc cut out
            r = size * 0.26
            draw.ellipse([size / 2 - r, size / 2 - r, size / 2 + r, size / 2 + r], fill=255)
            cut = size * 0.75
            draw.ellipse([cut - r, cut - r, cut + r, cut + r], fill=0)
    elif icon == "partly":
        if is_day:
            sun(size * 0.34, size * 0.32, size * 0.14)
        cloud(size * 0.24, size * 0.36, size * 0.62)
    elif icon == "cloudy":
        cloud(size * 0.16, size * 0.26, size * 0.68)
    elif icon == "fog":
        cloud(size * 0.16, size * 0.12, size * 0.68)
        for i in range(3):
            y = size * (0.68 + 0.14 * i)
            draw.line([size * 0.16, y, size * 0.84, y], fill=255, width=max(2, size // 12))
    elif icon == "drizzle":
        cloud(size * 0.16, size * 0.08, size * 0.68)
        drops(size * 0.60, size * 0.76)
    elif icon == "rain":
        cloud(size * 0.16, size * 0.04, size * 0.68)
        drops(size * 0.56, size * 0.94)
    elif icon == "snow":
        cloud(size * 0.16, size * 0.08, size * 0.68)
        r = max(2, size // 14)
        for i in range(3):
            x = size * (0.34 + 0.16 * i)
            draw.ellipse([x - r, size * 0.82 - r, x + r, size * 0.82 + r], fill=255)
    elif icon == "thunder":
        cloud(size * 0.16, size * 0.04, size * 0.68)
        draw.polygon(
            [
                (size * 0.48, size * 0.52),
                (size * 0.30, size * 0.78),
                (size * 0.42, size * 0.78),
                (size * 0.32, size * 0.98),
                (size * 0.64, size * 0.62),
                (size * 0.52, size * 0.62),
                (size * 0.60, size * 0.52),
            ],
            fill=255,
        )
    else:  # unknown
        cloud(size * 0.16, size * 0.26, size * 0.68)
    return mask


def paste_icon(canvas, xy, icon, is_day, size, fill, shadow=0, shadow_fill=BLACK):
    """Paste a drawn weather symbol onto the canvas in a palette colour."""
    mask = icon_mask(icon, is_day, size)
    if shadow:
        canvas.paste(shadow_fill, (xy[0] + shadow, xy[1] + shadow), mask)
    canvas.paste(fill, xy, mask)


def load_fonts(config):
    """Load all fonts, preferring configured paths and then DejaVu.

    Point sizes come from fonts.sizes in the config so they can be tuned
    without touching code.
    """
    bold_path = _first_existing([config["fonts"].get("bold"), *BOLD_FONT_CANDIDATES])
    regular_path = _first_existing([config["fonts"].get("regular"), *REGULAR_FONT_CANDIDATES])
    if bold_path is None or regular_path is None:
        LOG.warning("No TrueType font found; using a small fallback. Install fonts-dejavu-core.")
    sizes = config["fonts"].get("sizes") if isinstance(config["fonts"], dict) else None
    sizes = sizes if isinstance(sizes, dict) else {}

    def _size(key, default):
        try:
            return int(sizes.get(key, default))
        except (TypeError, ValueError):
            return default

    return Fonts(
        place=_load_font(bold_path, _size("place", 26)),
        date=_load_font(regular_path, _size("date", 21)),
        temp=_load_font(bold_path, _size("temperature", 63)),
        placeholder_title=_load_font(bold_path, 30),
        placeholder_body=_load_font(regular_path, 17),
        placeholder_path=_load_font(regular_path, 15),
    )


def format_date(value):
    """Format a date as 14 Jun 2024 without relying on locale."""
    return f"{value.day:02d} {MONTHS[value.month - 1]} {value.year}"


def parse_exif_date(value):
    """Parse an EXIF/sidecar date string into a date, or return None."""
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("ascii", "ignore")
    text = str(value).strip().replace("\x00", "")
    match = re.match(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})", text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def gps_to_decimal(values, ref=None, positive="N", negative="S"):
    """Convert EXIF (degrees, minutes, seconds) to signed decimal degrees."""
    if values is None:
        return None
    try:
        if isinstance(values, (tuple, list)):
            parts = [_as_float(item) for item in values]
            if not parts or any(item is None for item in parts):
                return None
            if len(parts) >= 2 and not 0 <= parts[1] < 60:
                return None
            if len(parts) >= 3 and not 0 <= parts[2] < 60:
                return None
            if len(parts) == 1:
                decimal = parts[0]
            elif len(parts) == 2:
                decimal = parts[0] + parts[1] / 60.0
            else:
                decimal = parts[0] + parts[1] / 60.0 + parts[2] / 3600.0
        else:
            decimal = float(values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None

    if ref is not None:
        if isinstance(ref, bytes):
            ref = ref.decode("ascii", "ignore")
        ref = str(ref).strip().upper()
        if ref in ("E", "W") and (positive, negative) == ("N", "S"):
            positive, negative = "E", "W"

    limit = 90.0 if positive == "N" else 180.0
    if not -limit <= decimal <= limit:
        return None

    if ref is not None:
        if ref == negative:
            decimal = -decimal
        elif ref and ref != positive:
            return None
    return round(decimal, 6)


def _exif_tag(exif, tag):
    """Read a tag from the top-level EXIF dict or the Exif sub-IFD."""
    try:
        value = exif.get(tag)
    except Exception:
        value = None
    if value:
        return value
    try:
        sub_ifd = exif.get_ifd(EXIF_EXIF_IFD)
    except Exception:
        return None
    return sub_ifd.get(tag) if isinstance(sub_ifd, dict) else None


def _gps_ifd(exif):
    try:
        gps = exif.get_ifd(EXIF_GPS_IFD)
    except Exception:
        gps = None
    if isinstance(gps, dict) and gps:
        return gps
    try:
        value = exif.get(EXIF_GPS_IFD)
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def read_photo_metadata(path):
    """Read capture date and GPS coordinates from a photo's EXIF."""
    meta = PhotoMeta()
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            raw_date = _exif_tag(exif, EXIF_DATETIME_ORIGINAL)
            if raw_date is None:
                raw_date = _exif_tag(exif, EXIF_DATETIME_DIGITIZED)
            if raw_date is None:
                raw_date = _exif_tag(exif, EXIF_DATETIME)
            meta.taken = parse_exif_date(raw_date)

            gps = _gps_ifd(exif)
            if gps:
                meta.lat = gps_to_decimal(gps.get(2), gps.get(1), "N", "S")
                meta.lon = gps_to_decimal(gps.get(4), gps.get(3), "E", "W")
    except Exception as exc:
        LOG.warning("Could not read EXIF from %s: %s", path, exc)
    return meta


def format_place(address, fallback_name=None):
    """Build a short place name from a Nominatim address dictionary."""
    if not isinstance(address, dict):
        address = {}
    locality = None
    for key in ("city", "town", "village", "hamlet", "municipality", "county", "state_district", "state"):
        value = address.get(key)
        if value:
            locality = str(value)
            break
    country_code = str(address.get("country_code") or "").strip().upper()
    if locality and country_code:
        return f"{locality}, {country_code}"
    if locality:
        return locality
    if fallback_name:
        return str(fallback_name)
    return None


def format_coordinates(lat, lon):
    """Format coordinates for display when reverse geocoding is unavailable."""
    return f"{lat:.3f}, {lon:.3f}"


def read_json(path, default):
    """Read JSON from path, returning default on any problem."""
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        LOG.warning("Could not read %s: %s", path, exc)
        return default


def write_json_atomic(path, data):
    """Write JSON atomically so a crash cannot leave a partial cache file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def deep_merge(base, override):
    """Recursively merge override into a copy of base."""
    result = copy.deepcopy(base)
    if not isinstance(override, dict):
        return result
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def resolve_path(base, value):
    """Resolve a possibly-relative path against the config file directory."""
    path = Path(os.path.expanduser(str(value)))
    return path if path.is_absolute() else base / path


def _ensure_dict(config, key):
    if not isinstance(config.get(key), dict):
        config[key] = copy.deepcopy(DEFAULT_CONFIG[key])
    return config[key]


def validate_config(config):
    """Apply defaults, clamp unsafe values and resolve paths."""
    if not isinstance(config.get("image_dir"), str) or not config["image_dir"].strip():
        config["image_dir"] = DEFAULT_CONFIG["image_dir"]
    if not isinstance(config.get("state_dir"), str) or not config["state_dir"].strip():
        config["state_dir"] = DEFAULT_CONFIG["state_dir"]

    try:
        refresh = float(config.get("refresh_minutes", 20))
    except (TypeError, ValueError):
        refresh = 20.0
    if refresh <= 0:
        LOG.warning("refresh_minutes must be greater than zero; using 20")
        refresh = 20.0
    config["refresh_minutes"] = refresh

    display = _ensure_dict(config, "display")
    try:
        rotate = int(display.get("rotate", 90))
    except (TypeError, ValueError):
        rotate = 90
    if rotate not in (90, 270):
        LOG.warning("display.rotate must be 90 or 270; using 90")
        rotate = 90
    display["rotate"] = rotate
    saturation = _as_float(display.get("saturation"))
    display["saturation"] = 0.35 if saturation is None else min(1.0, max(0.0, saturation))
    for key, default in (("color", 1.0), ("contrast", 1.25), ("brightness", 1.1)):
        value = _as_float(display.get(key))
        display[key] = default if value is None else min(2.0, max(0.0, value))

    footer = _ensure_dict(config, "footer")
    try:
        footer_height = int(footer.get("height", 140))
    except (TypeError, ValueError):
        footer_height = 140
    if footer_height != 0 and footer_height < 80:
        LOG.warning("footer.height must be 0 or at least 80; using 140")
        footer_height = 140
    footer["height"] = max(0, min(footer_height, 300))

    fonts_config = _ensure_dict(config, "fonts")
    sizes = fonts_config.get("sizes")
    if not isinstance(sizes, dict):
        sizes = {}
    for key, default in (("place", 26), ("date", 21), ("temperature", 63), ("symbol", 42)):
        try:
            size = int(sizes.get(key, default))
        except (TypeError, ValueError):
            size = default
        sizes[key] = min(200, max(8, size))
    fonts_config["sizes"] = sizes

    metadata = _ensure_dict(config, "metadata")
    for key in ("reverse_geocode", "coordinates_fallback", "show_unknown"):
        metadata[key] = bool(metadata.get(key, DEFAULT_CONFIG["metadata"][key]))
    if not isinstance(metadata.get("sidecar"), str):
        metadata["sidecar"] = ""

    weather = _ensure_dict(config, "weather")
    units = str(weather.get("units", "metric")).lower()
    weather["units"] = units if units in ("metric", "imperial") else "metric"
    try:
        weather["retries"] = max(0, int(weather.get("retries", 3)))
    except (TypeError, ValueError):
        weather["retries"] = 3
    delay = _as_float(weather.get("retry_delay_seconds"))
    weather["retry_delay_seconds"] = 10.0 if delay is None else max(0.0, delay)
    weather["location"] = str(weather.get("location") or "").strip()
    weather["country_code"] = str(weather.get("country_code") or "").strip().upper()
    weather["admin1"] = str(weather.get("admin1") or "").strip()

    dashboard = _ensure_dict(config, "dashboard")
    mode = str(dashboard.get("mode") or "photos").strip().lower()
    dashboard["mode"] = mode if mode in ("photos", "dashboard", "alternate", "schedule") else "photos"
    dashboard["schedule_hours"] = str(dashboard.get("schedule_hours") or "06:30-10:00").strip()
    try:
        step = int(dashboard.get("step_hours", 3))
    except (TypeError, ValueError):
        step = 3
    dashboard["step_hours"] = max(1, min(6, step))
    dashboard["use_24h"] = bool(dashboard.get("use_24h", False))
    content = str(dashboard.get("content") or "both").strip().lower()
    dashboard["content"] = content if content in ("both", "facts", "quotes") else "both"
    dashboard["online_wisdom"] = bool(dashboard.get("online_wisdom", False))
    dashboard["custom_text"] = str(dashboard.get("custom_text") or "").strip()
    dashboard["custom_source"] = str(dashboard.get("custom_source") or "").strip()
    dashboard["custom_kind"] = str(dashboard.get("custom_kind") or "note").strip()
    return config


def load_config(config_path):
    """Load config.json (plus optional config.local.json), validate and resolve paths."""
    config_path = Path(config_path).expanduser().resolve()
    user_config = read_json(config_path, {})
    if not isinstance(user_config, dict):
        LOG.warning("%s does not contain a JSON object; using defaults", config_path)
        user_config = {}
    local_path = config_path.with_name(f"{config_path.stem}.local{config_path.suffix}")
    if local_path != config_path and local_path.is_file():
        local_config = read_json(local_path, {})
        if isinstance(local_config, dict):
            user_config = deep_merge(user_config, local_config)
        else:
            LOG.warning("%s does not contain a JSON object; ignoring", local_path)
    config = validate_config(deep_merge(DEFAULT_CONFIG, user_config))

    base_dir = config_path.parent
    config["_config_path"] = config_path
    config["_base_dir"] = base_dir
    config["_image_dir"] = resolve_path(base_dir, config["image_dir"])
    config["_state_dir"] = resolve_path(base_dir, config["state_dir"])
    sidecar = config["metadata"].get("sidecar")
    config["_sidecar"] = resolve_path(base_dir, sidecar) if sidecar else None
    return config


def http_json(url, params=None, timeout=HTTP_TIMEOUT):
    """Fetch and decode a JSON object over HTTP."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read().decode("utf-8")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("Unexpected JSON response")
    return data


def geocode_city(city, country_code="", admin1="", timeout=HTTP_TIMEOUT):
    """Look up a city with Open-Meteo's geocoder."""
    params = {"name": city, "count": 5, "language": "en", "format": "json"}
    data = http_json(GEOCODE_URL, params, timeout=timeout)
    results = data.get("results") or []
    if not results:
        return None

    wanted_country = (country_code or "").strip().upper()
    wanted_admin = (admin1 or "").strip().lower()
    selected = None
    for item in results:
        if wanted_country and str(item.get("country_code") or "").upper() != wanted_country:
            continue
        if wanted_admin and str(item.get("admin1") or "").strip().lower() != wanted_admin:
            continue
        selected = item
        break
    if selected is None and wanted_country:
        for item in results:
            if str(item.get("country_code") or "").upper() == wanted_country:
                selected = item
                break
    if selected is None:
        selected = results[0]

    try:
        return {
            "latitude": float(selected["latitude"]),
            "longitude": float(selected["longitude"]),
            "name": selected.get("name") or city,
            "country_code": selected.get("country_code") or wanted_country,
            "admin1": selected.get("admin1") or str(admin1 or ""),
            "timezone": selected.get("timezone") or "",
        }
    except (KeyError, TypeError, ValueError):
        return None


def resolve_weather_location(config, offline=False):
    """Return cached/geocoded coordinates for the configured weather city."""
    weather = config["weather"]
    latitude = weather.get("latitude")
    longitude = weather.get("longitude")
    if latitude is not None and longitude is not None:
        try:
            return {
                "latitude": float(latitude),
                "longitude": float(longitude),
                "name": weather.get("location") or "Configured location",
                "country_code": weather.get("country_code") or "",
                "admin1": weather.get("admin1") or "",
                "timezone": weather.get("timezone") or "",
            }
        except (TypeError, ValueError):
            LOG.error("Invalid latitude/longitude in config")
            return None

    city = str(weather.get("location") or "").strip()
    if not city:
        LOG.info("No weather location configured; weather will not be shown")
        return None

    cache_path = config["_state_dir"] / "location.json"
    admin1 = weather.get("admin1") or ""
    cache_key = f"{city.lower()}|{str(weather.get('country_code') or '').upper()}|{admin1.lower()}"
    cache = read_json(cache_path, {})
    if isinstance(cache, dict):
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and cached.get("latitude") is not None and cached.get("longitude") is not None:
            return cached

    if offline:
        LOG.info("Offline: no cached coordinates for %s", city)
        return None

    try:
        location = geocode_city(city, weather.get("country_code") or "", admin1)
    except Exception as exc:
        LOG.warning("Could not geocode %s: %s", city, exc)
        return None
    if location is None:
        LOG.warning("No geocoding result for %s", city)
        return None

    if not isinstance(cache, dict):
        cache = {}
    cache[cache_key] = location
    try:
        write_json_atomic(cache_path, cache)
    except OSError as exc:
        LOG.warning("Could not cache geocoding result: %s", exc)
    LOG.info("Weather location: %s (%.4f, %.4f)", location.get("name"), location["latitude"], location["longitude"])
    return location


def _import_dashboard():
    """Import sibling dashboard module whether run as a package or direct script."""
    if __package__:
        from . import dashboard

        return dashboard
    import dashboard

    return dashboard


def parse_weather(payload, step_hours=3, use_24h=False):
    """Build a Weather (including hourly forecast + rain chance) from Open-Meteo."""
    extract_hourly_slots = _import_dashboard().extract_hourly_slots

    current = payload.get("current") if isinstance(payload, dict) else None
    current = current if isinstance(current, dict) else {}
    code = current.get("weather_code")
    is_day = current.get("is_day")
    try:
        code = int(code) if code is not None else None
    except (TypeError, ValueError):
        code = None

    rain_raw = _as_float(current.get("precipitation_probability"))
    rain_chance = max(0, min(100, round(rain_raw))) if rain_raw is not None else None

    daily = payload.get("daily") if isinstance(payload, dict) and isinstance(payload.get("daily"), dict) else {}
    highs = daily.get("temperature_2m_max") or []
    lows = daily.get("temperature_2m_min") or []
    high_val = _as_float(highs[0]) if isinstance(highs, list) and highs else None
    low_val = _as_float(lows[0]) if isinstance(lows, list) and lows else None

    hourly_slots = extract_hourly_slots(payload, columns=4, step_hours=step_hours, use_24h=use_24h) if isinstance(payload, dict) else []
    if rain_chance is None and hourly_slots:
        rain_chance = hourly_slots[0].get("rain")

    return Weather(
        temperature=_as_float(current.get("temperature_2m")),
        code=code,
        is_day=bool(is_day) if is_day is not None else None,
        rain_chance=rain_chance,
        high=high_val,
        low=low_val,
        hourly=hourly_slots or None,
    )


def fetch_weather(location, units="metric", step_hours=3, use_24h=False, timeout=HTTP_TIMEOUT):
    """Fetch current, hourly and daily weather + rain probability from Open-Meteo."""
    temperature_unit = "fahrenheit" if units == "imperial" else "celsius"
    params = {
        "latitude": f"{location['latitude']:.6f}",
        "longitude": f"{location['longitude']:.6f}",
        "current": "temperature_2m,weather_code,is_day,precipitation_probability",
        "hourly": "temperature_2m,precipitation_probability,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min",
        "timezone": "auto",
        "forecast_days": 2,
        "temperature_unit": temperature_unit,
    }
    weather = parse_weather(http_json(FORECAST_URL, params, timeout=timeout), step_hours=step_hours, use_24h=use_24h)
    weather.location_name = str(location.get("name") or "")
    weather.fetched_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return weather


def _fetch_weather_once(location, units, cache_path, cache_key, step_hours=3, use_24h=False):
    """Fetch weather and update its cache; return (weather, error)."""
    try:
        weather = fetch_weather(location, units) if step_hours == 3 and not use_24h else fetch_weather(location, units, step_hours=step_hours, use_24h=use_24h)
    except Exception as exc:
        return None, exc
    try:
        write_json_atomic(cache_path, {"key": cache_key, "weather": asdict(weather)})
    except OSError as exc:
        LOG.warning("Could not cache weather: %s", exc)
    return weather, None


def get_weather(config, offline=False):
    """Return weather, using a cache and short retries when possible."""
    location = resolve_weather_location(config, offline=offline)
    if location is None:
        return None

    units = config["weather"].get("units", "metric")
    dash = config.get("dashboard") or {}
    step_hours = int(dash.get("step_hours", 3))
    use_24h = bool(dash.get("use_24h", False))
    cache_key = f"{location['latitude']:.4f},{location['longitude']:.4f},{units},{step_hours},{int(use_24h)}"
    cache_path = config["_state_dir"] / "weather.json"
    cache = read_json(cache_path, {})
    cached = None
    if isinstance(cache, dict) and str(cache.get("key", "")).startswith(f"{location['latitude']:.4f},{location['longitude']:.4f},{units}"):
        try:
            cached = Weather.from_dict(cache.get("weather") or {})
        except (TypeError, ValueError):
            cached = None

    if offline:
        if cached is not None:
            LOG.info("Offline: using cached weather")
        return cached

    attempts = 1 + max(0, int(config["weather"].get("retries", 0)))
    delay = max(0.0, float(config["weather"].get("retry_delay_seconds", 0)))
    last_error = None
    for attempt in range(attempts):
        weather, error = _fetch_weather_once(location, units, cache_path, cache_key, step_hours=step_hours, use_24h=use_24h)
        if weather is not None:
            return weather
        last_error = error
        LOG.warning("Weather fetch failed (%d/%d): %s", attempt + 1, attempts, error)
        if attempt + 1 < attempts and delay:
            time.sleep(delay)

    if cached is not None:
        LOG.warning("Using cached weather after fetch failure: %s", last_error)
        return cached
    LOG.error("Weather unavailable: %s", last_error)
    return Weather()


class PlaceResolver:
    """Reverse-geocode photo GPS coordinates through Nominatim, with caching."""

    def __init__(self, state_dir, enabled=True, offline=False, timeout=HTTP_TIMEOUT, rate_limit_seconds=1.1):
        self.path = Path(state_dir) / "places.json"
        self.enabled = enabled
        self.offline = offline
        self.timeout = timeout
        self.rate_limit_seconds = rate_limit_seconds
        self._last_request = 0.0

    def resolve(self, lat, lon):
        """Return a cached/network place name for coordinates, or None."""
        key = f"{lat:.3f},{lon:.3f},z12"
        cache = read_json(self.path, {})
        if not isinstance(cache, dict):
            cache = {}
        if key in cache:
            entry = cache[key]
            return entry.get("name") if isinstance(entry, dict) else None

        if not self.enabled or self.offline:
            return None

        try:
            name = self._fetch(lat, lon)
        except Exception as exc:
            LOG.warning("Reverse geocoding failed for %s: %s", key, exc)
            return None

        cache[key] = {"name": name, "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}
        try:
            write_json_atomic(self.path, cache)
        except OSError as exc:
            LOG.warning("Could not cache place name: %s", exc)
        if name:
            LOG.info("Photo location: %s -> %s", key, name)
        return name

    def _fetch(self, lat, lon):
        wait = self.rate_limit_seconds - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()
        params = {
            "format": "jsonv2",
            "lat": f"{lat:.6f}",
            "lon": f"{lon:.6f}",
            "zoom": 12,
            "addressdetails": 1,
            "accept-language": "en",
        }
        payload = http_json(NOMINATIM_URL, params, timeout=self.timeout)
        return format_place(payload.get("address"), payload.get("name"))


def load_sidecar(config, photo_path):
    """Return sidecar metadata for a photo, or an empty dict."""
    sidecar_path = config.get("_sidecar")
    if not sidecar_path:
        return {}
    data = read_json(sidecar_path, {})
    if not isinstance(data, dict):
        return {}
    entry = data.get(photo_path.name)
    if entry is None:
        entry = data.get(photo_path.stem)
    return entry if isinstance(entry, dict) else {}


def build_photo_meta(photo_path, config, resolver):
    """Combine EXIF, sidecar and reverse-geocoded metadata for a photo."""
    meta = read_photo_metadata(photo_path)
    sidecar = load_sidecar(config, photo_path)
    if sidecar:
        location = sidecar.get("location")
        if isinstance(location, str) and location.strip():
            meta.place = location.strip()
        sidecar_date = parse_exif_date(sidecar.get("date"))
        if sidecar_date is not None:
            meta.taken = sidecar_date

    if not meta.place and meta.lat is not None and meta.lon is not None:
        if resolver is not None:
            place = resolver.resolve(meta.lat, meta.lon)
            if place:
                meta.place = place
        if not meta.place and config["metadata"].get("coordinates_fallback", True):
            meta.place = format_coordinates(meta.lat, meta.lon)

    if not meta.place and config["metadata"].get("show_unknown", False):
        meta.place = "Location unknown"
    return meta


def list_images(image_dir):
    """Return supported photo files sorted case-insensitively by name."""
    directory = Path(image_dir)
    if not directory.is_dir():
        return []
    return sorted(
        (path for path in directory.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda path: path.name.lower(),
    )


def choose_next(images, last_name=None, requested_name=None, pinned_name=None):
    """Pick the pinned/requested photo if present, else a random non-repeating photo."""
    if not images:
        return None
    by_name = {path.name: path for path in images}
    if pinned_name and pinned_name in by_name:
        return by_name[pinned_name]
    if requested_name and requested_name in by_name:
        return by_name[requested_name]
    candidates = [path for path in images if path.name != last_name]
    if not candidates:
        candidates = images
    return random.choice(candidates)


def read_frame_state(state_path):
    """Read the full state dictionary from state_path."""
    data = read_json(state_path, {})
    return data if isinstance(data, dict) else {}


def read_last_image(state_path):
    """Read the last displayed image name from the state file."""
    data = read_frame_state(state_path)
    if isinstance(data.get("last_image"), str):
        return data["last_image"]
    return None


def write_last_image(state_path, name):
    """Persist the last displayed image name while preserving persistent state keys."""
    state = read_frame_state(state_path)
    new_state = {"last_image": name, "last_view": "photo"}
    if isinstance(state.get("pinned_image"), str) and state["pinned_image"]:
        new_state["pinned_image"] = state["pinned_image"]
    if isinstance(state.get("wisdom_offset"), int):
        new_state["wisdom_offset"] = state["wisdom_offset"]
    write_json_atomic(state_path, new_state)


def in_schedule_window(window_spec: str, now_dt: Optional[datetime] = None) -> bool:
    """Return True if now_dt falls inside 'HH:MM-HH:MM' (supports overnight spans)."""
    match = re.match(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$", str(window_spec or ""))
    if not match:
        return False
    sh, sm, eh, em = (int(g) for g in match.groups())
    if not (0 <= sh < 24 and 0 <= sm < 60 and 0 <= eh < 24 and 0 <= em < 60):
        return False
    ref = now_dt or datetime.now()
    cur = ref.hour * 60 + ref.minute
    start = sh * 60 + sm
    end = eh * 60 + em
    if start <= end:
        return start <= cur < end
    return cur >= start or cur < end


def should_show_dashboard(config, state, images_available: bool, cli_mode: Optional[str] = None, now_dt: Optional[datetime] = None) -> bool:
    """Decide whether this refresh cycle should render the Weather + Wisdom dashboard."""
    if cli_mode in ("photos", "dashboard"):
        return cli_mode == "dashboard"

    force_view = state.get("force_view")
    if force_view == "dashboard":
        return True
    if force_view == "photo" or state.get("next_image") or state.get("pinned_image"):
        return False

    mode = cli_mode or config.get("dashboard", {}).get("mode", "photos")
    if mode == "dashboard":
        return True
    if mode == "alternate":
        if not images_available:
            return True
        return state.get("last_view") != "dashboard"
    if mode == "schedule":
        return in_schedule_window(config["dashboard"].get("schedule_hours", "06:30-10:00"), now_dt=now_dt)
    return False


def fit_photo(path):
    """Open a photo, honour EXIF orientation and cover-fit it to 480x800."""
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                image = image.convert("RGBA")
                background = Image.new("RGBA", image.size, (255, 255, 255, 255))
                image = Image.alpha_composite(background, image)
            image = image.convert("RGB")
            return ImageOps.fit(image, (WIDTH, HEIGHT), method=LANCZOS, centering=(0.5, 0.5))
    except Exception as exc:
        LOG.warning("Could not load photo %s: %s", path, exc)
        return None


def rotate_for_display(image, degrees):
    """Rotate the portrait canvas to the panel's native landscape size."""
    if degrees == 90:
        return image.transpose(ROTATE_90)
    if degrees == 270:
        return image.transpose(ROTATE_270)
    raise ValueError("display.rotate must be 90 or 270")


def draw_placeholder(image_dir, fonts):
    """Build a friendly screen shown when image/ has no usable photos."""
    image = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((48, 90, WIDTH - 48, 600), outline=BLACK, width=3)
    draw.rectangle(((WIDTH - 100) // 2, 282, (WIDTH + 100) // 2, 286), fill=YELLOW)
    paste_centered(image, 230, "No photos yet", fonts.placeholder_title, BLACK)
    paste_centered(image, 320, "Add 480 x 800 images to:", fonts.placeholder_body, BLACK)
    paste_centered(image, 352, str(image_dir), fonts.placeholder_path, BLACK)
    paste_centered(image, 420, "They will appear here automatically.", fonts.placeholder_body, BLACK)
    return image


def draw_overlay(image, meta, weather, config, fonts):
    """Overlay location/date, temperature and a weather symbol over the photo.

    There is no banner: place and date stack on two lines at the bottom
    left, the weather symbol and temperature sit at the bottom right, and
    everything is pasted onto the photo itself with a small black drop
    shadow so it stays legible over light areas.
    """
    height = int(config["footer"]["height"])
    if height <= 0:
        return
    top = HEIGHT - height

    unit = "°F" if config["weather"].get("units") == "imperial" else "°C"
    temperature = (
        f"{round(weather.temperature)}{unit}"
        if weather is not None and weather.temperature is not None
        else "--"
    )
    icon = None
    is_day = True
    if weather is not None and weather.code is not None:
        _, icon = weather_code_info(weather.code)
        is_day = weather.is_day is not False
    temp_width = text_width(fonts.temp, temperature)
    temp_height = text_metrics(fonts.temp, temperature)[1]
    shadow = 2

    # Right-align the icon + temperature group against the right margin.
    right = WIDTH - 26
    if icon:
        icon_size = min(int(config["fonts"]["sizes"].get("symbol", 42)), height)
        icon_y = top + (height - icon_size) // 2
        paste_icon(image, (right - icon_size, icon_y), icon, is_day, icon_size, YELLOW, shadow=shadow)
        right -= icon_size + 14
    temp_x = right - temp_width
    temp_y = top + (height - temp_height) // 2

    if meta is not None:
        place = meta.place
        if not place and config["metadata"].get("show_unknown", False):
            place = "Location unknown"

        date_text = None
        if meta.taken is not None:
            date_text = format_date(meta.taken)
        elif config["metadata"].get("show_unknown", False):
            date_text = "Date unknown"

        left_max = max(80, temp_x - 26 - 16)
        place_height = text_metrics(fonts.place, "Mg")[1]
        date_height = text_metrics(fonts.date, "Mg")[1]
        gap = 4

        # Place and date stack on two lines, centred in the bottom band.
        both = bool(place and date_text)
        block_height = place_height + gap + date_height if both else max(place_height, date_height)
        block_y = top + (height - block_height) // 2

        if place:
            paste_text(image, (26, block_y), truncate_text(place, fonts.place, left_max), fonts.place, YELLOW, shadow=shadow)
        if date_text:
            date_y = block_y + place_height + gap if both else block_y
            paste_text(image, (26, date_y), truncate_text(date_text, fonts.date, left_max), fonts.date, YELLOW, shadow=shadow)

    paste_text(image, (temp_x, temp_y), temperature, fonts.temp, YELLOW, shadow=shadow)


def enhance_photo(image, config):
    """Apply optional colour, contrast and brightness boosts to the photo."""
    display = config["display"]
    for key, enhancer in (
        ("color", ImageEnhance.Color),
        ("contrast", ImageEnhance.Contrast),
        ("brightness", ImageEnhance.Brightness),
    ):
        factor = float(display.get(key, 1.0))
        if factor != 1.0:
            image = enhancer(image).enhance(factor)
    return image


def render_frame(photo_path, meta, weather, config, fonts):
    """Compose one 480x800 portrait frame."""
    if photo_path is not None:
        image = fit_photo(photo_path)
        if image is not None:
            image = enhance_photo(image, config)
            draw_overlay(image, meta, weather, config, fonts)
            return image
    return draw_placeholder(config["_image_dir"], fonts)


def init_display():
    """Create the Inky display, importing hardware modules only when needed."""
    try:
        from inky.auto import auto

        display = auto()
    except Exception as exc:
        LOG.warning("Inky auto-detect failed (%s); trying InkyE673 directly", exc)
        from inky.inky_e673 import Inky

        display = Inky(resolution=(NATIVE_WIDTH, NATIVE_HEIGHT))

    resolution = getattr(display, "resolution", None)
    if tuple(resolution or ()) != (NATIVE_WIDTH, NATIVE_HEIGHT):
        raise RuntimeError(f"Expected an 800x480 Inky Impression 7.3, got {resolution}")
    return display


def show_frame(display, frame, config, saturation_override=None):
    """Rotate a portrait frame to native size and send it to the panel."""
    native = rotate_for_display(frame, int(config["display"]["rotate"]))
    saturation = float(config["display"]["saturation"]) if saturation_override is None else float(saturation_override)
    try:
        display.set_image(native, saturation=saturation)
    except TypeError:
        display.set_image(native)
    display.show()


def _install_signal_handlers(stop_event, refresh_event=None):
    def stop_handler(signum, _frame):
        LOG.info("Received signal %s; stopping after this cycle", signum)
        stop_event.set()
        if refresh_event is not None:
            refresh_event.set()

    def refresh_handler(signum, _frame):
        LOG.info("Received signal %s; refreshing frame immediately", signum)
        if refresh_event is not None:
            refresh_event.set()

    for signum in (signal.SIGTERM, signal.SIGINT):
        with suppress(OSError, ValueError):
            signal.signal(signum, stop_handler)
    if hasattr(signal, "SIGUSR1") and refresh_event is not None:
        with suppress(OSError, ValueError):
            signal.signal(signal.SIGUSR1, refresh_handler)


def _wait_until(deadline, stop_event, refresh_event=None):
    while not stop_event.is_set():
        if refresh_event is not None and refresh_event.is_set():
            refresh_event.clear()
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        if refresh_event is not None:
            refresh_event.wait(min(remaining, 1.0))
        else:
            stop_event.wait(min(remaining, 30.0))


def _save_latest_preview(state_dir, frame):
    """Save an atomic PNG copy of the rendered frame for the local Web UI."""
    preview_path = Path(state_dir) / "latest_preview.png"
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = preview_path.with_name("latest_preview.tmp.png")
    frame.save(tmp_path, "PNG")
    os.replace(tmp_path, preview_path)


def run_cycle(config, args, fonts, resolver, display):
    """Choose, compose and display either a photo or the Weather + Wisdom dashboard."""
    pfd = _import_dashboard()

    images = list_images(config["_image_dir"])
    LOG.info("Found %d photo(s) in %s", len(images), config["_image_dir"])
    state_path = config["_state_dir"] / "state.json"
    state = read_frame_state(state_path)
    cli_mode = getattr(args, "mode", None)
    use_dashboard = should_show_dashboard(config, state, images_available=bool(images), cli_mode=cli_mode)

    weather = get_weather(config, offline=args.offline)
    photo = None
    saturation_override = None

    new_wisdom_offset: Optional[int] = None
    if use_dashboard:
        # Advance to a fresh quote/fact on every automatic weather refresh
        # (preserve offset if Web UI just forced a specific dashboard preview).
        if state.get("force_view") == "dashboard":
            offset = int(state.get("wisdom_offset") or 0)
        else:
            offset = int(state.get("wisdom_offset") or 0) + 1
            new_wisdom_offset = offset
        wisdom = pfd.select_daily_wisdom(config, config["_state_dir"], offset=offset, offline=args.offline)
        frame = pfd.render_dashboard_frame(weather, wisdom, config)
        # Pure 6-colour palette quantization (saturation=0.0) eliminates dithering speckles on text/icons
        saturation_override = 0.0
    else:
        photo = choose_next(
            images,
            last_name=state.get("last_image") if isinstance(state.get("last_image"), str) else None,
            requested_name=state.get("next_image") if isinstance(state.get("next_image"), str) else None,
            pinned_name=state.get("pinned_image") if isinstance(state.get("pinned_image"), str) else None,
        )
        meta = PhotoMeta()
        if photo is not None:
            meta = build_photo_meta(photo, config, resolver)
        frame = render_frame(photo, meta, weather, config, fonts)

    if args.preview:
        output = Path(args.preview).expanduser()
        if not output.is_absolute():
            output = Path.cwd() / output
        output.parent.mkdir(parents=True, exist_ok=True)
        frame.save(output)
        LOG.info("Preview written to %s (%dx%d)", output, frame.width, frame.height)
        return

    # Persist state and preview BEFORE the ~32s blocking hardware refresh so
    # new clicks in the Web UI during show_frame() are never overwritten!
    with suppress(OSError):
        _save_latest_preview(config["_state_dir"], frame)

    latest_state = read_frame_state(state_path)
    if use_dashboard:
        # Only clear force_view if no newer photo request arrived while rendering
        if latest_state.get("force_view") == "dashboard":
            latest_state.pop("force_view", None)
        if new_wisdom_offset is not None:
            latest_state["wisdom_offset"] = new_wisdom_offset
        latest_state["last_view"] = "dashboard"
        with suppress(OSError):
            write_json_atomic(state_path, latest_state)
    elif photo is not None:
        if latest_state.get("next_image") == photo.name:
            latest_state.pop("next_image", None)
        if latest_state.get("force_view") == "photo":
            latest_state.pop("force_view", None)
        latest_state["last_image"] = photo.name
        latest_state["last_view"] = "photo"
        with suppress(OSError):
            write_json_atomic(state_path, latest_state)

    show_frame(display, frame, config, saturation_override=saturation_override)
    if use_dashboard:
        LOG.info("Displayed Weather + Wisdom dashboard")
    else:
        LOG.info("Displayed %s", photo.name if photo is not None else "(placeholder)")


def run(args):
    """Main loop: display immediately, then every refresh_minutes."""
    config = load_config(args.config)
    if args.image_dir:
        config["_image_dir"] = Path(args.image_dir).expanduser().resolve()
    try:
        config["_image_dir"].mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        LOG.warning("Could not create image directory %s: %s", config["_image_dir"], exc)

    display = None if args.preview else init_display()
    stop_event = threading.Event()
    refresh_event = threading.Event()
    _install_signal_handlers(stop_event, refresh_event=refresh_event)

    while not stop_event.is_set():
        refresh_event.clear()
        # Reload config each cycle so Web Hub changes in config.local.json take effect immediately
        config = load_config(args.config)
        if args.image_dir:
            config["_image_dir"] = Path(args.image_dir).expanduser().resolve()
        fonts = load_fonts(config)
        resolver = PlaceResolver(config["_state_dir"], offline=args.offline) if config["metadata"].get("reverse_geocode", True) else None
        interval = float(config["refresh_minutes"]) * 60.0

        cycle_start = time.monotonic()
        try:
            run_cycle(config, args, fonts, resolver, display)
        except Exception:
            LOG.exception("Frame update failed")
            if args.once or args.preview:
                return 1

        if args.once or args.preview:
            return 0

        _wait_until(cycle_start + interval, stop_event, refresh_event=refresh_event)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description="Inky Impression 7.3 photo frame")
    parser.add_argument(
        "--config",
        default=str(Path(__file__).resolve().parent / "config.json"),
        help="path to config.json (default: next to this script)",
    )
    parser.add_argument("--image-dir", help="override the configured photo directory")
    parser.add_argument(
        "--mode",
        choices=["photos", "dashboard", "alternate", "schedule"],
        help="override screen mode (e.g. --mode dashboard for Weather + Quote)",
    )
    parser.add_argument("--preview", metavar="PATH", help="render one frame to a PNG and exit (no hardware)")
    parser.add_argument("--once", action="store_true", help="display one frame and exit")
    parser.add_argument("--offline", action="store_true", help="do not make network requests")
    parser.add_argument("--verbose", "-v", action="store_true", help="enable debug logging")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    LOG.setLevel(logging.DEBUG if args.verbose else logging.INFO)
    try:
        return run(args)
    except Exception:
        LOG.exception("Fatal error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
