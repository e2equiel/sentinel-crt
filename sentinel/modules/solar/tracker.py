"""NOAA SWPC space weather: Kp, X-ray flux, real-time solar wind, NOAA scales."""

from __future__ import annotations

import threading
from typing import Dict, List, Optional

import requests

BASE = "https://services.swpc.noaa.gov/"
URLS = {
    "kp": BASE + "products/noaa-planetary-k-index.json",
    "xray": BASE + "json/goes/primary/xrays-1-day.json",
    "wind": BASE + "json/rtsw/rtsw_wind_1m.json",
    "mag": BASE + "json/rtsw/rtsw_mag_1m.json",
    "scales": BASE + "products/noaa-scales.json",
}


def flare_class(flux: Optional[float]) -> str:
    """GOES 0.1-0.8 nm flux (W/m^2) to a flare class such as C3.2."""
    if not flux or flux <= 0:
        return "--"
    for letter, base in (("X", 1e-4), ("M", 1e-5), ("C", 1e-6), ("B", 1e-7), ("A", 1e-8)):
        if flux >= base:
            return f"{letter}{flux / base:.1f}"
    return "A0.0"


def _active_latest(rows: list, *fields) -> Dict[str, float]:
    """Newest row from the active spacecraft (the feeds interleave ACE/DSCOVR/SOLAR1)."""
    for row in rows:  # newest first
        if row.get("active") and all(row.get(f) is not None for f in fields):
            return {f: float(row[f]) for f in fields}
    return {}


class SpaceWeatherTracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.kp: List[tuple] = []          # (time_tag, kp)
        self.xray: List[float] = []        # flux, oldest first, ~15 min steps
        self.wind: Dict[str, float] = {}
        self.mag: Dict[str, float] = {}
        self.scales: Dict[str, str] = {"R": "0", "S": "0", "G": "0"}
        self.ok = False
        self._stop = threading.Event()

    def fetch(self):
        got = {}
        for key, url in URLS.items():
            try:
                r = requests.get(url, timeout=15)
                r.raise_for_status()
                got[key] = r.json()
            except Exception as exc:  # pragma: no cover - network
                print(f"WARNING: SWPC {key} fetch failed: {exc}")
        with self.lock:
            if "kp" in got:
                self.kp = [(row["time_tag"], float(row["Kp"])) for row in got["kp"] if row.get("Kp") is not None][-24:]
            if "xray" in got:
                flux = [row["flux"] for row in got["xray"] if row.get("energy") == "0.1-0.8nm" and row.get("flux")]
                self.xray = flux[::15][-96:]
            if "wind" in got:
                self.wind = _active_latest(got["wind"], "proton_speed", "proton_density") or self.wind
            if "mag" in got:
                self.mag = _active_latest(got["mag"], "bt", "bz_gsm") or self.mag
            if "scales" in got:
                now = got["scales"].get("0", {})
                self.scales = {k: str((now.get(k) or {}).get("Scale") or "0") for k in ("R", "S", "G")}
            self.ok = bool(got)

    def start(self, interval_s: float = 300):
        def loop():
            while True:
                self.fetch()
                if self._stop.wait(interval_s):
                    return
        threading.Thread(target=loop, daemon=True, name="swpc").start()

    def stop(self):
        self._stop.set()

    def snapshot(self):
        with self.lock:
            return {"kp": list(self.kp), "xray": list(self.xray), "wind": dict(self.wind),
                    "mag": dict(self.mag), "scales": dict(self.scales), "ok": self.ok}
