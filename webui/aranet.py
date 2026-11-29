"""Aranet4 CO2 Bluetooth Low Energy (BLE) monitor, history logger & CO2 threshold alerts."""

import asyncio
import importlib.util
import logging
import struct
import threading
import time
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from vpn import manager as vm

LOG = logging.getLogger("webui.aranet")

ARANET_MANUFACTURER_ID = 0x0702  # SAF Tehnika
ARANET_CURRENT_READINGS_UUID = "f0cd3001-95da-4f4b-9ac8-aa55d312af0c"

STATUS_LABELS: dict[int, str] = {
    1: "green",
    2: "yellow",
    3: "red",
}


def is_ble_installed() -> bool:
    """Return True if either `aranet4` or `bleak` is importable."""
    return (
        importlib.util.find_spec("aranet4") is not None
        or importlib.util.find_spec("bleak") is not None
    )


def _run_async(coro: Any) -> Any:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        with suppress(Exception):
            loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


def parse_aranet_manufacturer_data(data: bytes) -> Optional[dict[str, Any]]:
    """Parse Aranet4 BLE manufacturer data payload (company ID 0x0702 stripped or included).

    Returns sensor readings dict when Smart Home Integration broadcast bytes are present,
    or a minimal dict with `smart_home_enabled: False` if only header bytes are broadcast.
    """
    if not data:
        return None
    raw = data[2:] if len(data) >= 23 and data[:2] == b"\x02\x07" else data
    if len(raw) < 2:
        return None

    # Byte 0 bit 5 (0x20) indicates Smart Home Integration is enabled on Aranet4 v1.2+
    flags = raw[0]
    smart_home = bool(flags & 0x20)
    if len(raw) < 21:
        return {"smart_home_enabled": smart_home, "co2": None}

    # Layout after 2-byte company ID: 8-byte header + <HHHBBBHH (13 bytes)
    co2, temp_raw, press_raw, humidity, battery, status_code, interval, age = struct.unpack(
        "<8xHHHBBBHH", raw[:21]
    )
    if co2 == 0 or co2 > 10000:
        return {"smart_home_enabled": smart_home, "co2": None}

    temp_c = round(temp_raw / 20.0, 1)
    return {
        "smart_home_enabled": True,
        "co2": int(co2),
        "temperature_c": temp_c,
        "temperature_f": round(temp_c * 9.0 / 5.0 + 32.0, 1),
        "humidity": int(humidity),
        "pressure_hpa": round(press_raw / 10.0, 1),
        "battery": int(battery),
        "status": STATUS_LABELS.get(int(status_code), "green" if co2 < 1000 else ("yellow" if co2 < 1400 else "red")),
        "interval_seconds": int(interval),
        "age_seconds": int(age),
    }


def parse_aranet_gatt_current(data: bytes) -> Optional[dict[str, Any]]:
    """Parse Aranet4 GATT characteristic f0cd3001-95da-4f4b-9ac8-aa55d312af0c (13 bytes)."""
    if not data or len(data) < 9:
        return None
    if len(data) >= 13:
        co2, temp_raw, press_raw, humidity, battery, status_code, interval, age = struct.unpack("<HHHBBBHH", data[:13])
    else:
        co2, temp_raw, press_raw, humidity, battery, status_code = struct.unpack("<HHHBBB", data[:9])
        interval, age = 0, 0

    temp_c = round(temp_raw / 20.0, 1)
    return {
        "smart_home_enabled": True,
        "co2": int(co2),
        "temperature_c": temp_c,
        "temperature_f": round(temp_c * 9.0 / 5.0 + 32.0, 1),
        "humidity": int(humidity),
        "pressure_hpa": round(press_raw / 10.0, 1),
        "battery": int(battery),
        "status": STATUS_LABELS.get(int(status_code), "green" if co2 < 1000 else ("yellow" if co2 < 1400 else "red")),
        "interval_seconds": int(interval),
        "age_seconds": int(age),
    }


async def _ble_scan_aranet4(duration: float = 5.0, target_address: str = "") -> list[dict[str, Any]]:
    """Scan BLE advertisements for Aranet4 sensors (and optionally read GATT if needed)."""
    from bleak import BleakClient, BleakScanner  # type: ignore[import-not-found]

    found: dict[str, dict[str, Any]] = {}
    target_norm = target_address.strip().upper()

    devices_and_adv = await BleakScanner.discover(timeout=duration, return_adv=True)
    for dev, adv in devices_and_adv.values():
        addr = str(getattr(dev, "address", "") or "").upper()
        name = str(getattr(dev, "name", "") or getattr(adv, "local_name", "") or "")
        mdata = getattr(adv, "manufacturer_data", None) or {}
        is_aranet = (
            ARANET_MANUFACTURER_ID in mdata
            or "aranet" in name.lower()
            or (target_norm and addr == target_norm)
        )
        if not is_aranet:
            continue

        parsed = parse_aranet_manufacturer_data(mdata.get(ARANET_MANUFACTURER_ID, b"")) or {}
        rssi = getattr(adv, "rssi", None)
        entry: dict[str, Any] = {
            "address": addr,
            "name": name or f"Aranet4 ({addr[-5:]})",
            "rssi": int(rssi) if rssi is not None else None,
            "smart_home_enabled": bool(parsed.get("smart_home_enabled", False)),
            "co2": parsed.get("co2"),
            "temperature_c": parsed.get("temperature_c"),
            "temperature_f": parsed.get("temperature_f"),
            "humidity": parsed.get("humidity"),
            "pressure_hpa": parsed.get("pressure_hpa"),
            "battery": parsed.get("battery"),
            "status": parsed.get("status", "unknown"),
            "interval_seconds": parsed.get("interval_seconds"),
            "age_seconds": parsed.get("age_seconds"),
        }

        # If passive broadcast had no CO2 (Smart Home Integration disabled) and this is our target, try GATT read
        if entry["co2"] is None and (not target_norm or addr == target_norm):
            with suppress(Exception):
                async with BleakClient(dev, timeout=6.0) as client:
                    raw = await client.read_gatt_char(ARANET_CURRENT_READINGS_UUID)
                    gatt_parsed = parse_aranet_gatt_current(bytes(raw))
                    if gatt_parsed:
                        entry.update(gatt_parsed)

        found[addr] = entry

    return sorted(found.values(), key=lambda d: (0 if d.get("co2") is not None else 1, d["name"]))


class AranetMonitor:
    """Thread-safe Aranet4 BLE scanner, 12-hour CO2 history logger & Watchdog alert monitor."""

    def __init__(
        self,
        webui_config_getter: Callable[[], dict[str, Any]],
        local_config_updater: Callable[[dict[str, Any]], Path],
        state_dir: Path,
    ):
        self._get_cfg = webui_config_getter
        self._update_local = local_config_updater
        self._history_path = Path(state_dir).expanduser().resolve() / "aranet_history.json"
        self._last_path = Path(state_dir).expanduser().resolve() / "aranet_last.json"
        self._lock = threading.Lock()
        self._refreshing = False
        self._last_devices: list[dict[str, Any]] = []
        self._last_reading: Optional[dict[str, Any]] = None
        self._last_scan_mono: float = 0.0
        self._last_error: str = ""
        self._co2_alerting: bool = False
        self._history: list[dict[str, Any]] = self._load_history()
        self._load_last_snapshot()

    def _load_last_snapshot(self) -> None:
        raw = vm.read_json(self._last_path, {})
        if isinstance(raw, dict):
            if isinstance(raw.get("reading"), dict):
                self._last_reading = raw["reading"]
            if isinstance(raw.get("devices"), list):
                self._last_devices = raw["devices"]

    def _save_last_snapshot(self) -> None:
        with self._lock:
            payload = {"reading": self._last_reading, "devices": self._last_devices}
        with suppress(OSError):
            self._last_path.parent.mkdir(parents=True, exist_ok=True)
            vm.write_json_atomic(self._last_path, payload, mode=0o600)

    def _cfg(self) -> dict[str, Any]:
        raw = self._get_cfg().get("aranet")
        return raw if isinstance(raw, dict) else {}

    def _load_history(self) -> list[dict[str, Any]]:
        raw = vm.read_json(self._history_path, [])
        return raw[-144:] if isinstance(raw, list) else []

    def _save_history(self) -> None:
        with self._lock:
            payload = list(self._history[-144:])
        with suppress(OSError):
            self._history_path.parent.mkdir(parents=True, exist_ok=True)
            vm.write_json_atomic(self._history_path, payload, mode=0o600)

    def _select_primary(self, devices: list[dict[str, Any]], preferred_addr: str) -> Optional[dict[str, Any]]:
        if not devices:
            return None
        pref = preferred_addr.strip().upper()
        if pref:
            for d in devices:
                if d.get("address", "").upper() == pref:
                    return d
        return next((d for d in devices if d.get("co2") is not None), devices[0])

    def _build_snapshot(self) -> dict[str, Any]:
        cfg = self._cfg()
        with self._lock:
            reading = dict(self._last_reading) if self._last_reading else None
            devices = list(self._last_devices)
            history = list(self._history[-144:])
            err = self._last_error
        return {
            "installed": is_ble_installed(),
            "address": str(cfg.get("address") or "").strip().upper(),
            "room_name": str(cfg.get("room_name") or "").strip(),
            "alerts_enabled": bool(cfg.get("alerts_enabled", True)),
            "co2_threshold_ppm": int(cfg.get("co2_threshold_ppm", 1000) or 1000),
            "temp_unit": str(cfg.get("temp_unit") or "C").upper(),
            "alerting": self._co2_alerting,
            "error": err,
            "reading": reading,
            "devices": devices,
            "history": history,
        }

    def scan(self, duration: float = 5.0) -> dict[str, Any]:
        """Run a BLE scan for nearby Aranet4 sensors, update reading & append CO2 history."""
        if not is_ble_installed():
            return self._build_snapshot()

        cfg = self._cfg()
        preferred = str(cfg.get("address") or "").strip().upper()
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            devices = _run_async(_ble_scan_aranet4(duration=duration, target_address=preferred))
            primary = self._select_primary(devices, preferred)
            history_dirty = False
            with self._lock:
                self._last_devices = devices
                self._last_scan_mono = time.monotonic()
                self._last_error = ""
                if primary is not None:
                    primary_copy = dict(primary)
                    primary_copy["updated_at"] = now_iso
                    self._last_reading = primary_copy
                    if primary_copy.get("co2") is not None:
                        self._history.append(
                            {
                                "t": now_iso,
                                "co2": int(primary_copy["co2"]),
                                "temp_c": primary_copy.get("temperature_c"),
                                "humidity": primary_copy.get("humidity"),
                            }
                        )
                        self._history = self._history[-144:]
                        history_dirty = True
            if history_dirty:
                self._save_history()
            self._save_last_snapshot()
        except Exception as exc:
            LOG.warning("Aranet4 BLE scan failed: %s", exc)
            with self._lock:
                self._last_error = str(exc)

        return self._build_snapshot()

    def _trigger_bg_scan(self) -> None:
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True

        def _worker() -> None:
            try:
                self.scan(duration=4.0)
            finally:
                with self._lock:
                    self._refreshing = False

        threading.Thread(target=_worker, name="coco-aranet-bg", daemon=True).start()

    def get_status(self, force_scan: bool = False) -> dict[str, Any]:
        """Return cached Aranet4 status immediately (stale-while-revalidate) unless force_scan=True."""
        if force_scan:
            return self.scan(duration=5.0)
        with self._lock:
            has_data = self._last_reading is not None
            stale = (time.monotonic() - self._last_scan_mono) > 90.0
        if is_ble_installed() and (not has_data or stale):
            self._trigger_bg_scan()
        return self._build_snapshot()

    def save_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Save Aranet4 BLE address, room name, CO2 alert threshold & unit."""
        patch: dict[str, Any] = {}
        if "address" in payload:
            patch["address"] = str(payload.get("address") or "").strip().upper()[:32]
        if "room_name" in payload:
            patch["room_name"] = str(payload.get("room_name") or "").strip()[:48]
        if "alerts_enabled" in payload:
            patch["alerts_enabled"] = bool(payload["alerts_enabled"])
        if "co2_threshold_ppm" in payload:
            ppm = max(450, min(5000, int(payload["co2_threshold_ppm"] or 1000)))
            patch["co2_threshold_ppm"] = ppm
        if "temp_unit" in payload:
            unit = str(payload.get("temp_unit") or "C").strip().upper()
            if unit not in ("C", "F"):
                raise ValueError("temp_unit must be 'C' or 'F'")
            patch["temp_unit"] = unit

        self._update_local({"aranet": patch})
        return self._build_snapshot()

    def check_alerts(self, on_alert: Callable[[str, str, str, str], None]) -> None:
        """Background BLE poll + CO2 threshold alert with 100 ppm hysteresis."""
        if not is_ble_installed():
            return
        cfg = self._cfg()
        if not cfg.get("alerts_enabled", True):
            return

        snap = self.scan(duration=4.0)
        reading = snap.get("reading")
        if not reading or reading.get("co2") is None:
            return

        co2 = int(reading["co2"])
        threshold = int(cfg.get("co2_threshold_ppm", 1000) or 1000)
        label = str(cfg.get("room_name") or reading.get("name") or "Aranet4").strip()

        if co2 >= threshold and not self._co2_alerting:
            self._co2_alerting = True
            on_alert(
                label,
                "down",
                f"[ALERT] High CO2: {co2} ppm ({label})",
                f"{label} CO2 reached {co2} ppm (threshold {threshold} ppm). Temp {reading.get('temperature_c')}°C, Humidity {reading.get('humidity')}%. Open a window!",
            )
        elif co2 <= max(400, threshold - 100) and self._co2_alerting:
            self._co2_alerting = False
            on_alert(
                label,
                "recovered",
                f"[RECOVERED] CO2 Normal: {co2} ppm ({label})",
                f"{label} CO2 dropped back to {co2} ppm.",
            )
