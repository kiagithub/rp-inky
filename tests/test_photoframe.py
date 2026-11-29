"""Offline tests for the Inky photo frame application."""

import argparse
import json
from datetime import date

import pytest
from PIL import Image, ImageOps, TiffImagePlugin

from photoframe import photoframe as pf
from photoframe import prepare_images as pfp


def make_photo(path, size=(480, 800), color=(120, 80, 40), exif=None):
    """Write a small JPEG with optional EXIF."""
    image = Image.new("RGB", size, color)
    options = {"exif": exif} if exif is not None else {}
    image.save(path, "JPEG", **options)


def exif_with_gps(date_value="2024:06:14 15:30:00", orientation=None):
    """Build EXIF containing a capture date, GPS coordinates and orientation."""
    exif = Image.Exif()
    exif[pf.EXIF_DATETIME_ORIGINAL] = date_value
    if orientation is not None:
        exif[274] = orientation
    exif[pf.EXIF_GPS_IFD] = {
        1: "N",
        2: (
            TiffImagePlugin.IFDRational(52, 1),
            TiffImagePlugin.IFDRational(12, 1),
            TiffImagePlugin.IFDRational(0, 1),
        ),
        3: "E",
        4: (
            TiffImagePlugin.IFDRational(0, 1),
            TiffImagePlugin.IFDRational(7, 1),
            TiffImagePlugin.IFDRational(0, 1),
        ),
    }
    return exif


def test_parse_exif_date():
    assert pf.parse_exif_date("2024:06:14 15:30:00") == date(2024, 6, 14)
    assert pf.parse_exif_date("2024-06-14") == date(2024, 6, 14)
    assert pf.parse_exif_date("14/06/2024") is None
    assert pf.parse_exif_date("2024:13:40 00:00:00") is None
    assert pf.parse_exif_date(None) is None


def test_gps_to_decimal():
    assert pf.gps_to_decimal((52, 12, 0), "N") == pytest.approx(52.2)
    assert pf.gps_to_decimal((0, 7, 0), "E") == pytest.approx(0.116667, abs=1e-6)
    assert pf.gps_to_decimal((52, 12, 0), "S") == pytest.approx(-52.2)
    assert pf.gps_to_decimal((0, 7, 0), "W") == pytest.approx(-0.116667, abs=1e-6)
    assert pf.gps_to_decimal((91, 0, 0), "N") is None
    assert pf.gps_to_decimal((0, 61, 0), "E") is None
    assert pf.gps_to_decimal(None, "N") is None


def test_format_place():
    assert pf.format_place({"city": "Cambridge", "country_code": "gb"}) == "Cambridge, GB"
    assert pf.format_place({"town": "Springfield", "country_code": "US"}) == "Springfield, US"
    assert pf.format_place({"village": "Smallville"}) == "Smallville"
    assert pf.format_place({}, "Fallback") == "Fallback"
    assert pf.format_place({}) is None


def test_geocode_city_selects_admin1(monkeypatch):
    results = [
        {"name": "McLean", "admin1": "Texas", "country_code": "US", "latitude": 35.23255, "longitude": -100.59986},
        {"name": "McLean", "admin1": "Virginia", "country_code": "US", "latitude": 38.93428, "longitude": -77.17748},
    ]
    monkeypatch.setattr(pf, "http_json", lambda *args, **kwargs: {"results": results})
    location = pf.geocode_city("McLean", "US", "Virginia")
    assert location["latitude"] == pytest.approx(38.93428)
    assert location["longitude"] == pytest.approx(-77.17748)
    assert location["admin1"] == "Virginia"


def test_resolve_weather_location_uses_admin1(tmp_path, monkeypatch):
    config = pf.load_config(tmp_path / "config.json")
    results = [
        {"name": "McLean", "admin1": "Texas", "country_code": "US", "latitude": 35.23255, "longitude": -100.59986},
        {"name": "McLean", "admin1": "Virginia", "country_code": "US", "latitude": 38.93428, "longitude": -77.17748},
    ]
    monkeypatch.setattr(pf, "http_json", lambda *args, **kwargs: {"results": results})
    location = pf.resolve_weather_location(config)
    assert location["latitude"] == pytest.approx(38.93428)
    assert location["admin1"] == "Virginia"


def test_parse_weather():
    payload = {"current": {"temperature_2m": 13.3, "weather_code": 3, "is_day": 1}}
    weather = pf.parse_weather(payload)
    assert weather.temperature == pytest.approx(13.3)
    assert weather.code == 3
    assert weather.is_day is True


def test_parse_weather_missing_fields():
    weather = pf.parse_weather({})
    assert weather.temperature is None
    assert weather.code is None
    assert weather.is_day is None


def test_icon_mask():
    icons = ("clear", "partly", "cloudy", "fog", "drizzle", "rain", "snow", "thunder", "unknown")
    for icon in icons:
        mask = pf.icon_mask(icon, True, 42)
        assert mask.size == (42, 42)
        assert mask.getextrema()[1] == 255  # something was drawn
    assert pf.icon_mask("clear", False, 42).getextrema()[1] == 255  # night crescent


def test_weather_code_info():
    assert pf.weather_code_info(0) == ("Clear sky", "clear")
    assert pf.weather_code_info(63) == ("Rain", "rain")
    assert pf.weather_code_info(1234) == ("Unknown", "unknown")


def test_read_photo_metadata(tmp_path):
    photo = tmp_path / "photo.jpg"
    make_photo(photo, exif=exif_with_gps())
    meta = pf.read_photo_metadata(photo)
    assert meta.taken == date(2024, 6, 14)
    assert meta.lat == pytest.approx(52.2)
    assert meta.lon == pytest.approx(0.116667, abs=1e-6)


def test_read_photo_metadata_from_sub_ifd(tmp_path):
    exif = Image.Exif()
    exif[pf.EXIF_EXIF_IFD] = {pf.EXIF_DATETIME_ORIGINAL: "2023:01:02 03:04:05"}
    photo = tmp_path / "nested.jpg"
    make_photo(photo, exif=exif)
    assert pf.read_photo_metadata(photo).taken == date(2023, 1, 2)


def test_read_photo_metadata_without_exif(tmp_path):
    photo = tmp_path / "plain.jpg"
    make_photo(photo)
    meta = pf.read_photo_metadata(photo)
    assert meta.taken is None
    assert meta.lat is None and meta.lon is None


def test_load_config_defaults(tmp_path):
    config = pf.load_config(tmp_path / "config.json")
    assert config["refresh_minutes"] == 20
    assert config["display"]["rotate"] == 90
    assert config["display"]["saturation"] == 0.35
    assert config["display"]["color"] == 1.0
    assert config["display"]["contrast"] == 1.25
    assert config["display"]["brightness"] == 1.1
    assert config["footer"]["height"] == 140
    assert config["fonts"]["sizes"]["place"] == 26
    assert config["fonts"]["sizes"]["date"] == 21
    assert config["fonts"]["sizes"]["temperature"] == 63
    assert config["fonts"]["sizes"]["symbol"] == 42
    assert config["_image_dir"] == tmp_path / "image"
    assert config["_state_dir"] == tmp_path / ".state"
    assert config["_sidecar"] == tmp_path / "image" / "metadata.json"
    assert config["metadata"]["reverse_geocode"] is True
    assert config["weather"]["location"] == "McLean"
    assert config["weather"]["country_code"] == "US"
    assert config["weather"]["admin1"] == "Virginia"


def test_load_config_overrides_and_validation(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "image_dir": "photos",
                "refresh_minutes": 5,
                "display": {"rotate": 270, "saturation": 2},
                "footer": {"height": 40},
                "weather": {"location": "Cambridge", "units": "IMPERIAL", "retry_delay_seconds": -1},
            }
        ),
        encoding="utf-8",
    )
    config = pf.load_config(path)
    assert config["refresh_minutes"] == 5
    assert config["display"]["rotate"] == 270
    assert config["display"]["saturation"] == 1.0
    assert config["footer"]["height"] == 140  # 40 is too small, falls back
    assert config["weather"]["units"] == "imperial"
    assert config["weather"]["retry_delay_seconds"] == 0.0
    assert config["_image_dir"] == tmp_path / "photos"


def test_list_images_and_choose_next(tmp_path):
    for name in ("b.jpg", "A.PNG", "notes.txt"):
        (tmp_path / name).write_bytes(b"placeholder")
    images = pf.list_images(tmp_path)
    assert [path.name for path in images] == ["A.PNG", "b.jpg"]
    assert pf.choose_next(images).name in {"A.PNG", "b.jpg"}
    assert pf.choose_next(images, "A.PNG").name == "b.jpg"
    assert pf.choose_next(images, "b.jpg").name == "A.PNG"
    assert pf.choose_next(images, "gone.jpg").name in {"A.PNG", "b.jpg"}
    assert pf.choose_next([images[0]], "A.PNG").name == "A.PNG"
    assert pf.choose_next([]) is None


def test_new_photos_are_picked_up(tmp_path):
    make_photo(tmp_path / "one.jpg")
    assert [path.name for path in pf.list_images(tmp_path)] == ["one.jpg"]
    make_photo(tmp_path / "two.jpg")
    assert [path.name for path in pf.list_images(tmp_path)] == ["one.jpg", "two.jpg"]


def test_state_round_trip(tmp_path):
    state = tmp_path / "state.json"
    assert pf.read_last_image(state) is None
    pf.write_last_image(state, "photo.jpg")
    assert pf.read_last_image(state) == "photo.jpg"


def test_fit_photo_and_rotation(tmp_path):
    photo = tmp_path / "wide.jpg"
    make_photo(photo, size=(1200, 800))
    image = pf.fit_photo(photo)
    assert image.size == (480, 800)
    assert pf.rotate_for_display(image, 90).size == (800, 480)
    assert pf.rotate_for_display(image, 270).size == (800, 480)
    with pytest.raises(ValueError):
        pf.rotate_for_display(image, 180)


def test_render_frame(tmp_path):
    photo = tmp_path / "photo.jpg"
    make_photo(photo)
    config = pf.load_config(tmp_path / "config.json")
    fonts = pf.load_fonts(config)
    meta = pf.PhotoMeta(taken=date(2024, 6, 14), place="McLean, US")
    weather = pf.Weather(temperature=13.3, code=63, is_day=True)
    frame = pf.render_frame(photo, meta, weather, config, fonts)
    assert frame.size == (480, 800)
    # No black banner: the photo shows through the bottom band...
    assert frame.getpixel((5, 795)) != (0, 0, 0)
    # ...and the yellow overlay text and weather symbol are drawn over the photo.
    band = frame.crop((0, pf.HEIGHT - config["footer"]["height"], pf.WIDTH, pf.HEIGHT))
    colors = {color for _, color in band.getcolors(maxcolors=1000000)}
    assert (255, 255, 0) in colors


def test_font_sizes_are_configurable_and_clamped(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"fonts": {"sizes": {"place": 400, "date": 2, "temperature": "big"}}}),
        encoding="utf-8",
    )
    config = pf.load_config(path)
    sizes = config["fonts"]["sizes"]
    assert sizes["place"] == 200  # clamped from above
    assert sizes["date"] == 8  # clamped from below
    assert sizes["temperature"] == 63  # invalid value falls back to the default
    fonts = pf.load_fonts(config)
    if hasattr(fonts.place, "size"):
        assert fonts.place.size == 200


def test_render_placeholder(tmp_path):
    config = pf.load_config(tmp_path / "config.json")
    fonts = pf.load_fonts(config)
    frame = pf.render_frame(None, None, None, config, fonts)
    assert frame.size == (480, 800)
    assert frame.getpixel((5, 795)) == (255, 255, 255)


class FakeDisplay:
    def __init__(self):
        self.image = None
        self.saturation = None
        self.shown = False

    def set_image(self, image, saturation=0.5):
        self.image = image
        self.saturation = saturation

    def show(self):
        self.shown = True


def test_show_frame_rotates_to_native(tmp_path):
    photo = tmp_path / "photo.jpg"
    make_photo(photo)
    config = pf.load_config(tmp_path / "config.json")
    fonts = pf.load_fonts(config)
    frame = pf.render_frame(photo, pf.PhotoMeta(), None, config, fonts)
    display = FakeDisplay()
    pf.show_frame(display, frame, config)
    assert display.image.size == (800, 480)
    assert display.saturation == 0.35
    assert display.shown is True


def test_run_cycle_displays_and_advances(tmp_path):
    image_dir = tmp_path / "image"
    image_dir.mkdir()
    make_photo(image_dir / "a.jpg")
    make_photo(image_dir / "b.jpg")
    config = pf.load_config(tmp_path / "config.json")
    fonts = pf.load_fonts(config)
    display = FakeDisplay()
    args = argparse.Namespace(preview=None, once=True, offline=True)
    state = config["_state_dir"] / "state.json"

    pf.run_cycle(config, args, fonts, None, display)
    first = pf.read_last_image(state)
    assert first in {"a.jpg", "b.jpg"}
    assert display.shown is True
    assert display.image.size == (800, 480)

    pf.run_cycle(config, args, fonts, None, display)
    second = pf.read_last_image(state)
    assert second in {"a.jpg", "b.jpg"}
    assert second != first


def test_sidecar_overrides_exif(tmp_path):
    image_dir = tmp_path / "image"
    image_dir.mkdir()
    photo = image_dir / "paris.jpg"
    make_photo(photo, exif=exif_with_gps("2020:01:01 12:00:00"))
    (image_dir / "metadata.json").write_text(
        json.dumps({"paris.jpg": {"location": "Paris, France", "date": "2024-06-14"}}),
        encoding="utf-8",
    )
    config = pf.load_config(tmp_path / "config.json")
    meta = pf.build_photo_meta(photo, config, resolver=None)
    assert meta.place == "Paris, France"
    assert meta.taken == date(2024, 6, 14)


def test_coordinates_fallback(tmp_path):
    photo = tmp_path / "photo.jpg"
    make_photo(photo, exif=exif_with_gps())
    config = pf.load_config(tmp_path / "config.json")
    config["metadata"]["show_unknown"] = True
    meta = pf.build_photo_meta(photo, config, resolver=None)
    assert meta.place == "52.200, 0.117"


def test_place_resolver_cache(tmp_path, monkeypatch):
    resolver = pf.PlaceResolver(tmp_path, rate_limit_seconds=0)
    monkeypatch.setattr(
        pf,
        "http_json",
        lambda *args, **kwargs: {"address": {"city": "Cambridge", "country_code": "gb"}},
    )
    assert resolver.resolve(52.2, 0.12) == "Cambridge, GB"
    assert (tmp_path / "places.json").is_file()

    def fail(*args, **kwargs):
        raise RuntimeError("should have been cached")

    monkeypatch.setattr(pf, "http_json", fail)
    assert resolver.resolve(52.2, 0.12) == "Cambridge, GB"


def test_weather_uses_cache(tmp_path, monkeypatch):
    config = pf.load_config(tmp_path / "config.json")
    config["weather"]["location"] = "Cambridge"
    config["weather"]["retries"] = 0
    monkeypatch.setattr(
        pf,
        "geocode_city",
        lambda *args, **kwargs: {
            "latitude": 52.2,
            "longitude": 0.12,
            "name": "Cambridge",
            "country_code": "GB",
            "timezone": "Europe/London",
        },
    )
    monkeypatch.setattr(
        pf,
        "fetch_weather",
        lambda location, units: pf.Weather(temperature=10),
    )
    weather = pf.get_weather(config)
    assert weather.temperature == 10
    assert (tmp_path / ".state" / "weather.json").is_file()

    def fail(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(pf, "fetch_weather", fail)
    cached = pf.get_weather(config)
    assert cached.temperature == 10


def test_offline_weather(tmp_path, monkeypatch):
    config = pf.load_config(tmp_path / "config.json")
    config["weather"]["location"] = "Cambridge"
    monkeypatch.setattr(
        pf,
        "geocode_city",
        lambda *args, **kwargs: {
            "latitude": 52.2,
            "longitude": 0.12,
            "name": "Cambridge",
            "country_code": "GB",
            "timezone": "Europe/London",
        },
    )
    assert pf.get_weather(config, offline=True) is None
    # Offline must not touch the network.
    monkeypatch.setattr(pf, "fetch_weather", lambda *args, **kwargs: pytest.fail("network used"))
    assert pf.get_weather(config, offline=True) is None


def test_prepare_images_preserves_exif(tmp_path):
    source = tmp_path / "source.jpg"
    make_photo(source, size=(960, 1600), exif=exif_with_gps())
    output = tmp_path / "out" / "source.jpg"
    assert pfp.convert_image(source, output) == "converted"
    with Image.open(output) as image:
        assert image.size == (480, 800)
        exif = image.getexif()
        assert exif.get(pf.EXIF_DATETIME_ORIGINAL) == "2024:06:14 15:30:00"
        gps = exif.get_ifd(pf.EXIF_GPS_IFD)
        assert gps.get(1) == "N"
        assert float(gps.get(2)[0]) == 52.0


def test_prepare_images_strip_metadata(tmp_path):
    source = tmp_path / "source.jpg"
    make_photo(source, exif=exif_with_gps())
    output = tmp_path / "out" / "source.jpg"
    assert pfp.convert_image(source, output, strip_metadata=True) == "converted"
    with Image.open(output) as image:
        assert not image.getexif().get(pf.EXIF_DATETIME_ORIGINAL)


def test_prepare_images_clears_orientation(tmp_path):
    source = tmp_path / "rotated.jpg"
    make_photo(source, exif=exif_with_gps(orientation=6))
    output = tmp_path / "out" / "rotated.jpg"
    assert pfp.convert_image(source, output) == "converted"
    with Image.open(output) as image:
        assert image.size == (480, 800)
        assert image.getexif().get(274) in (None, 1)
        assert ImageOps.exif_transpose(image).size == (480, 800)


def test_prepare_images_skips_existing(tmp_path):
    source = tmp_path / "source.jpg"
    make_photo(source)
    output = tmp_path / "out" / "source.jpg"
    output.parent.mkdir()
    output.write_bytes(b"existing")
    assert pfp.convert_image(source, output).startswith("skipped")


def test_load_config_merges_local_override(tmp_path):
    cfg = tmp_path / "config.json"
    local_cfg = tmp_path / "config.local.json"
    cfg.write_text(json.dumps({"weather": {"location": "McLean", "country_code": "US", "units": "metric"}}), encoding="utf-8")
    local_cfg.write_text(json.dumps({"weather": {"location": "London", "country_code": "GB"}}), encoding="utf-8")
    loaded = pf.load_config(cfg)
    assert loaded["weather"]["location"] == "London"
    assert loaded["weather"]["country_code"] == "GB"
    assert loaded["weather"]["units"] == "metric"


def test_parse_hourly_weather_and_render_dashboard(tmp_path):
    from photoframe import dashboard as pfd

    payload = {
        "current": {"time": "2026-11-24T14:15", "temperature_2m": 18.4, "weather_code": 2, "is_day": 1, "precipitation_probability": 25},
        "daily": {"temperature_2m_max": [21.2], "temperature_2m_min": [9.8]},
        "hourly": {
            "time": [f"2026-11-24T{h:02d}:00" for h in range(24)] + [f"2026-11-25T{h:02d}:00" for h in range(12)],
            "temperature_2m": [15.0 + (h % 6) for h in range(36)],
            "precipitation_probability": [10 if h != 16 else 85 for h in range(36)],
            "weather_code": [2 if h != 16 else 61 for h in range(36)],
            "is_day": [1 if 7 <= (h % 24) <= 17 else 0 for h in range(36)],
        },
    }
    weather = pf.parse_weather(payload, step_hours=3, use_24h=False)
    assert weather.rain_chance == 25
    assert weather.high == pytest.approx(21.2)
    assert weather.low == pytest.approx(9.8)
    assert len(weather.hourly) == 4
    assert weather.hourly[0]["label"] == "3PM"
    # Window 15:00..17:00 captures the 85% rain spike at 16:00!
    assert weather.hourly[0]["rain"] == 85

    cfg = pf.load_config(tmp_path / "config.json")
    wisdom = pfd.select_daily_wisdom(cfg, tmp_path, offline=True)
    frame = pfd.render_dashboard_frame(weather, wisdom, cfg)
    assert frame.size == (480, 800)
    # Uses only pure Spectra 6 palette colours (zero grey anti-aliasing)
    palette_set = {pfd.BLACK, pfd.WHITE, pfd.YELLOW, pfd.RED, pfd.BLUE, pfd.GREEN}
    used_colors = {color for _, color in frame.getcolors(maxcolors=1000)}
    assert used_colors.issubset(palette_set)

    # Normalizes smart quotes, apostrophes and em-dashes so fallback fonts never draw x-boxes
    assert pfd.clean_display_text("\u201cDon\u2019t\u2014stop\u2026\u201d") == '"Don\'t-stop..."'


def test_schedule_window_and_mode_selection(tmp_path):
    from datetime import datetime

    assert pf.in_schedule_window("06:30-10:00", datetime(2026, 11, 24, 7, 15)) is True
    assert pf.in_schedule_window("06:30-10:00", datetime(2026, 11, 24, 12, 0)) is False
    # Overnight window
    assert pf.in_schedule_window("22:00-06:00", datetime(2026, 11, 24, 23, 30)) is True
    assert pf.in_schedule_window("22:00-06:00", datetime(2026, 11, 24, 5, 30)) is True

    cfg = pf.load_config(tmp_path / "config.json")
    cfg["dashboard"]["mode"] = "alternate"
    assert pf.should_show_dashboard(cfg, {"last_view": "photo"}, images_available=True) is True
    assert pf.should_show_dashboard(cfg, {"last_view": "dashboard"}, images_available=True) is False


def test_direct_script_execution_matches_systemd_service(tmp_path):
    """Ensure running photoframe/photoframe.py directly (as systemd does) imports dashboard cleanly."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    script = Path(pf.__file__).resolve()
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"image_dir": str(tmp_path / "image"), "state_dir": str(tmp_path / ".state")}), encoding="utf-8")
    out_dash = tmp_path / "dash.png"
    out_photo = tmp_path / "photo.png"

    env = dict(os.environ)
    # Strip repo root from PYTHONPATH so sys.path[0] is strictly photoframe/ just like systemd
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p and Path(p).resolve() != script.parent.parent)

    for mode, out_path in (("dashboard", out_dash), ("photos", out_photo)):
        res = subprocess.run(
            [sys.executable, str(script), "--config", str(cfg), "--mode", mode, "--preview", str(out_path), "--offline"],
            cwd=str(script.parent),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        assert out_path.is_file()





def test_dashboard_renders_coco_home_sensor_strip(tmp_path):
    import json

    from photoframe import dashboard as pfd

    cfg = pf.load_config(tmp_path / "config.json")
    cfg["_state_dir"].mkdir(parents=True, exist_ok=True)
    (cfg["_state_dir"] / "home_snapshot.json").write_text(
        json.dumps({"co2_ppm": 710, "indoor_temp_c": 22.0, "indoor_humidity": 46, "litter_drawer_pct": 30}),
        encoding="utf-8",
    )
    loaded = pfd.load_home_sensor_snapshot(cfg)
    assert loaded["co2_ppm"] == 710

    img = pfd.render_dashboard_frame(
        pf.Weather(temperature=19.0, code=0, is_day=True, location_name="McLean"),
        {"kind": "quote", "text": "Stay curious.", "source": "COCO"},
        cfg,
    )
    assert img.size == (480, 800)
    # Bottom strip is solid BLACK (0, 0, 0) on pixel (5, 795)
    assert img.getpixel((5, 795)) == (0, 0, 0)
