"""Govee Wi-Fi Thermometer Hygrometer (H5103 & compatible) Open API client & alert monitor."""

import json
import logging
import threading
import time
import urllib.error
import urllib.request
import uuid
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from vpn import manager as vm

LOG = logging.getLogger("webui.govee")

GOVEE_API_BASE = "https://openapi.api.govee.com/router/api/v1"


def _extract_numeric(val: Any, keys: tuple[str, ...]) -> Optional[float]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str):
        with suppress(ValueError):
            return float(val.strip())
    if isinstance(val, dict):
        for k in keys:
            if k in val and val[k] is not None:
                found = _extract_numeric(val[k], keys)
                if found is not None:
                    return found
    return None


def parse_govee_device_state(device_meta: dict[str, Any], state_payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize Govee Open API v1 `/device/state` capabilities into clean sensor metrics."""
    caps = state_payload.get("capabilities") if isinstance(state_payload, dict) else []
    if not isinstance(caps, list):
        caps = []

    is_online = True
    temp_f: Optional[float] = None
    temp_c: Optional[float] = None
    humidity: Optional[float] = None
    battery: Optional[int] = None

    for cap in caps:
        if not isinstance(cap, dict):
            continue
        inst = str(cap.get("instance") or "").strip()
        st = cap.get("state") if isinstance(cap.get("state"), dict) else {}
        val = st.get("value")

        if inst == "online":
            is_online = bool(val)
        elif inst == "sensorTemperature":
            raw_t = _extract_numeric(val, ("currentTemperature", "temperature", "value"))
            if raw_t is not None:
                # Some firmware revisions report scaled integers (e.g. 7250 -> 72.50)
                if abs(raw_t) > 250:
                    raw_t = raw_t / 100.0
                unit_hint = str(val.get("unit") or "").lower() if isinstance(val, dict) else ""
                if "celsius" in unit_hint or unit_hint == "c":
                    temp_c = round(raw_t, 1)
                    temp_f = round(raw_t * 9.0 / 5.0 + 32.0, 1)
                else:
                    # Govee Open API sensorTemperature defaults to Fahrenheit
                    temp_f = round(raw_t, 1)
                    temp_c = round((raw_t - 32.0) * 5.0 / 9.0, 1)
        elif inst == "sensorHumidity":
            raw_h = _extract_numeric(val, ("currentHumidity", "humidity", "value"))
            if raw_h is not None:
                if raw_h > 100:
                    raw_h = raw_h / 100.0
                humidity = round(raw_h, 1)
        elif inst in ("battery", "sensorBattery"):
            raw_b = _extract_numeric(val, ("battery", "value"))
            if raw_b is not None:
                battery = round(raw_b)

    return {
        "device": str(device_meta.get("device") or state_payload.get("device") or ""),
        "sku": str(device_meta.get("sku") or state_payload.get("sku") or ""),
        "name": str(device_meta.get("deviceName") or device_meta.get("name") or device_meta.get("sku") or "Govee Sensor"),
        "type": str(device_meta.get("type") or ""),
        "is_online": is_online,
        "temperature_f": temp_f,
        "temperature_c": temp_c,
        "humidity": humidity,
        "battery": battery,
    }


def is_thermometer_device(dev: dict[str, Any]) -> bool:
    """Return True if a Govee device entry is a thermometer/hygrometer (e.g. H5103)."""
    sku = str(dev.get("sku") or "").upper()
    dtype = str(dev.get("type") or "").lower()
    if "thermometer" in dtype or "hygrometer" in dtype or sku.startswith(("H51", "H50", "H517")):
        return True
    caps = dev.get("capabilities")
    if isinstance(caps, list):
        for cap in caps:
            if isinstance(cap, dict) and str(cap.get("instance") or "") in ("sensorTemperature", "sensorHumidity"):
                return True
    return False


class GoveeMonitor:
    """Thread-safe Govee H5103 Open API client, history logger & Watchdog alert monitor."""

    def __init__(
        self,
        webui_config_getter: Callable[[], dict[str, Any]],
        local_config_updater: Callable[[dict[str, Any]], Path],
        state_dir: Path,
    ):
        self._get_cfg = webui_config_getter
        self._update_local = local_config_updater
        self._history_path = Path(state_dir).expanduser().resolve() / "govee_history.json"
        self._last_path = Path(state_dir).expanduser().resolve() / "govee_last.json"
        self._lock = threading.Lock()
        self._refreshing = False
        self._cache: Optional[dict[str, Any]] = None
        self._cache_mono: float = 0.0
        self._alert_state: dict[str, dict[str, bool]] = {}
        self._history: list[dict[str, Any]] = self._load_history()
        self._load_last_snapshot()

    def _load_last_snapshot(self) -> None:
        raw = vm.read_json(self._last_path, {})
        if isinstance(raw, dict) and isinstance(raw.get("devices"), list):
            self._cache = raw

    def _save_last_snapshot(self, payload: dict[str, Any]) -> None:
        with suppress(OSError):
            self._last_path.parent.mkdir(parents=True, exist_ok=True)
            vm.write_json_atomic(self._last_path, payload, mode=0o600)

    def _cfg(self) -> dict[str, Any]:
        raw = self._get_cfg().get("govee")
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

    def _api_request(self, method: str, endpoint: str, api_key: str, body: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        url = f"{GOVEE_API_BASE}{endpoint}"
        headers = {
            "Govee-API-Key": api_key.strip(),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "coco-dashboard/1.0",
        }
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                if not isinstance(parsed, dict):
                    raise ValueError("Unexpected Govee API response.")
                return parsed
        except urllib.error.HTTPError as exc:
            detail = f"HTTP {exc.code}"
            with suppress(Exception):
                err_body = json.loads(exc.read().decode("utf-8", errors="replace"))
                if isinstance(err_body, dict) and err_body.get("message"):
                    detail = f"HTTP {exc.code}: {err_body['message']}"
            raise RuntimeError(f"Govee API error ({detail})") from exc

    def _fetch_all_sensors(self, api_key: str) -> list[dict[str, Any]]:
        devs_resp = self._api_request("GET", "/user/devices", api_key)
        raw_devices = devs_resp.get("data")
        if not isinstance(raw_devices, list):
            return []

        therms = [d for d in raw_devices if isinstance(d, dict) and is_thermometer_device(d)]
        results: list[dict[str, Any]] = []
        for dev in therms:
            sku = str(dev.get("sku") or "")
            mac = str(dev.get("device") or "")
            if not sku or not mac:
                continue
            st_resp = self._api_request(
                "POST",
                "/device/state",
                api_key,
                body={"requestId": str(uuid.uuid4()), "payload": {"sku": sku, "device": mac}},
            )
            payload = st_resp.get("payload") if isinstance(st_resp.get("payload"), dict) else {}
            results.append(parse_govee_device_state(dev, payload))
        return results

    def _base_payload(self) -> dict[str, Any]:
        cfg = self._cfg()
        key = str(cfg.get("api_key") or "").strip()
        masked = f"{key[:4]}...{key[-4:]}" if len(key) > 10 else ("***" if key else "")
        with self._lock:
            hist = list(self._history[-144:])
        return {
            "configured": bool(key),
            "api_key_masked": masked,
            "temp_unit": str(cfg.get("temp_unit") or "F").upper(),
            "alerts_enabled": bool(cfg.get("alerts_enabled", True)),
            "temp_high_f": float(cfg.get("temp_high_f", 82.0) or 82.0),
            "temp_low_f": float(cfg.get("temp_low_f", 58.0) or 58.0),
            "humidity_high": float(cfg.get("humidity_high", 70.0) or 70.0),
            "updated_at": "",
            "error": "",
            "devices": [],
            "history": hist,
        }

    def _trigger_bg_refresh(self) -> None:
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True

        def _worker() -> None:
            try:
                self.get_status(force=True)
            finally:
                with self._lock:
                    self._refreshing = False

        threading.Thread(target=_worker, name="coco-govee-bg", daemon=True).start()

    def get_status(self, force: bool = False) -> dict[str, Any]:
        """Return Govee sensor readings immediately (stale-while-revalidate) unless force=True."""
        base = self._base_payload()
        if not base["configured"]:
            return base

        if not force:
            with self._lock:
                cached = dict(self._cache) if self._cache is not None else None
                stale = (time.monotonic() - self._cache_mono) >= 60.0
            if cached is not None:
                cached.update(
                    {
                        "configured": True,
                        "api_key_masked": base["api_key_masked"],
                        "temp_unit": base["temp_unit"],
                        "alerts_enabled": base["alerts_enabled"],
                        "temp_high_f": base["temp_high_f"],
                        "temp_low_f": base["temp_low_f"],
                        "humidity_high": base["humidity_high"],
                        "history": base["history"],
                    }
                )
                if stale:
                    self._trigger_bg_refresh()
                return cached
            # First-ever load with no persisted cache yet: fetch in background if already running, or sync once
            # Wait: synchronous on very first uncached load so initial setup sees data right away

        api_key = str(self._cfg().get("api_key") or "").strip()
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            devices = self._fetch_all_sensors(api_key)
            history_dirty = False
            with self._lock:
                if devices:
                    primary = devices[0]
                    if primary.get("temperature_f") is not None or primary.get("humidity") is not None:
                        self._history.append(
                            {
                                "t": now_iso,
                                "temp_f": primary.get("temperature_f"),
                                "temp_c": primary.get("temperature_c"),
                                "humidity": primary.get("humidity"),
                            }
                        )
                        self._history = self._history[-144:]
                        history_dirty = True
                base["devices"] = devices
                base["updated_at"] = now_iso
                base["history"] = list(self._history[-144:])
                self._cache = dict(base)
                self._cache_mono = time.monotonic()
            if history_dirty:
                self._save_history()
            self._save_last_snapshot(base)
            return base
        except Exception as exc:
            LOG.warning("Govee API fetch failed: %s", exc)
            base["error"] = str(exc)
            return base

    def save_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Save Govee API key & alert thresholds to webui/config.local.json."""
        patch: dict[str, Any] = {}
        if payload.get("clear_key"):
            patch["api_key"] = ""
        elif str(payload.get("api_key") or "").strip():
            patch["api_key"] = str(payload["api_key"]).strip()

        if "temp_unit" in payload:
            unit = str(payload.get("temp_unit") or "F").strip().upper()
            if unit not in ("C", "F"):
                raise ValueError("temp_unit must be 'C' or 'F'")
            patch["temp_unit"] = unit
        if "alerts_enabled" in payload:
            patch["alerts_enabled"] = bool(payload["alerts_enabled"])
        if "temp_high_f" in payload:
            patch["temp_high_f"] = max(32.0, min(140.0, float(payload["temp_high_f"])))
        if "temp_low_f" in payload:
            patch["temp_low_f"] = max(-20.0, min(100.0, float(payload["temp_low_f"])))
        if "humidity_high" in payload:
            patch["humidity_high"] = max(20.0, min(100.0, float(payload["humidity_high"])))

        self._update_local({"govee": patch})
        with self._lock:
            self._cache = None
            self._cache_mono = 0.0
        return self.get_status(force=True)

    def check_alerts(self, on_alert: Callable[[str, str, str, str], None]) -> None:
        """Background alert check for high/low temperature or high humidity."""
        cfg = self._cfg()
        if not cfg.get("alerts_enabled", True) or not str(cfg.get("api_key") or "").strip():
            return

        snap = self.get_status(force=True)
        if snap.get("error"):
            return

        high_f = float(cfg.get("temp_high_f", 82.0) or 82.0)
        low_f = float(cfg.get("temp_low_f", 58.0) or 58.0)
        hum_high = float(cfg.get("humidity_high", 70.0) or 70.0)

        for dev in snap.get("devices") or []:
            did = dev["device"]
            name = dev["name"]
            st = self._alert_state.setdefault(did, {"high_t": False, "low_t": False, "high_h": False})
            tf = dev.get("temperature_f")
            tc = dev.get("temperature_c")
            hum = dev.get("humidity")

            if tf is not None:
                if tf >= high_f and not st["high_t"]:
                    st["high_t"] = True
                    on_alert(name, "down", f"[ALERT] {name} High Temp ({tf}°F)", f"{name} reached {tf}°F ({tc}°C), above {high_f}°F.")
                elif tf <= (high_f - 2.0) and st["high_t"]:
                    st["high_t"] = False
                    on_alert(name, "recovered", f"[RECOVERED] {name} Temp Normal ({tf}°F)", f"{name} cooled down to {tf}°F ({tc}°C).")

                if tf <= low_f and not st["low_t"]:
                    st["low_t"] = True
                    on_alert(name, "down", f"[ALERT] {name} Low Temp ({tf}°F)", f"{name} dropped to {tf}°F ({tc}°C), below {low_f}°F.")
                elif tf >= (low_f + 2.0) and st["low_t"]:
                    st["low_t"] = False
                    on_alert(name, "recovered", f"[RECOVERED] {name} Temp Normal ({tf}°F)", f"{name} warmed back to {tf}°F ({tc}°C).")

            if hum is not None:
                if hum >= hum_high and not st["high_h"]:
                    st["high_h"] = True
                    on_alert(name, "down", f"[ALERT] {name} High Humidity ({hum}%)", f"{name} humidity reached {hum}% (threshold {hum_high}%).")
                elif hum <= (hum_high - 5.0) and st["high_h"]:
                    st["high_h"] = False
                    on_alert(name, "recovered", f"[RECOVERED] {name} Humidity Normal ({hum}%)", f"{name} humidity dropped to {hum}%.")
