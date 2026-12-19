"""ISS position, ground track and pass prediction from a CelesTrak TLE.

The TLE is fetched every few hours (and cached on disk so a restart works
offline); positions are propagated locally with SGP4, so nothing is polled
per frame. Accuracy is a few kilometres, plenty for a display.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import requests
from sgp4.api import Satrec, jday

TLE_URL = "https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=TLE"
ASTROS_URL = "http://api.open-notify.org/astros.json"
R_EARTH = 6371.0
MIN_ELEV = 10.0


def _jd(t: float) -> Tuple[float, float]:
    g = time.gmtime(t)
    jd, fr = jday(g.tm_year, g.tm_mon, g.tm_mday, g.tm_hour, g.tm_min, g.tm_sec + (t % 1))
    return jd, fr


def _gmst(jd_full: np.ndarray) -> np.ndarray:
    """Greenwich mean sidereal time in radians (IAU 1982, enough for display)."""
    d = jd_full - 2451545.0
    return np.radians((280.46061837 + 360.98564736629 * d) % 360.0)


def _sun_eci(jd_full: float) -> np.ndarray:
    """Unit vector to the Sun (low-precision almanac formula)."""
    n = jd_full - 2451545.0
    L = math.radians((280.460 + 0.9856474 * n) % 360)
    g = math.radians((357.528 + 0.9856003 * n) % 360)
    lam = L + math.radians(1.915) * math.sin(g) + math.radians(0.020) * math.sin(2 * g)
    eps = math.radians(23.439 - 0.0000004 * n)
    return np.array([math.cos(lam), math.cos(eps) * math.sin(lam), math.sin(eps) * math.sin(lam)])


def _ecef(r_teme: np.ndarray, gmst: np.ndarray) -> np.ndarray:
    c, s = np.cos(gmst), np.sin(gmst)
    x, y, z = r_teme[..., 0], r_teme[..., 1], r_teme[..., 2]
    return np.stack([c * x + s * y, -s * x + c * y, z], -1)


def _latlon(ecef: np.ndarray):
    x, y, z = ecef[..., 0], ecef[..., 1], ecef[..., 2]
    lat = np.degrees(np.arctan2(z, np.hypot(x, y)))
    lon = np.degrees(np.arctan2(y, x))
    return lat, lon, np.linalg.norm(ecef, axis=-1) - R_EARTH


def _observer(lat: float, lon: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    la, lo = math.radians(lat), math.radians(lon)
    up = np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
    east = np.array([-math.sin(lo), math.cos(lo), 0.0])
    north = np.cross(up, east)
    return up * R_EARTH, up, east, north


def look_angles(ecef: np.ndarray, obs) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Elevation, azimuth (deg) and range (km) of points seen from the observer."""
    pos, up, east, north = obs
    d = ecef - pos
    rng = np.linalg.norm(d, axis=-1)
    el = np.degrees(np.arcsin(np.clip((d @ up) / rng, -1, 1)))
    az = (np.degrees(np.arctan2(d @ east, d @ north)) + 360) % 360
    return el, az, rng


def compass(az: float) -> str:
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((az + 22.5) % 360 // 45)]


@dataclass
class Pass:
    aos: float
    los: float
    max_el: float
    t_max: float
    az_aos: float
    az_los: float
    visible: bool  # ISS sunlit while the observer's sky is dark


@dataclass
class State:
    t: float
    lat: float
    lon: float
    alt_km: float
    speed_kms: float
    sunlit: bool
    el: float
    az: float
    rng_km: float
    footprint_deg: float
    subsolar: Tuple[float, float]


class OrbitalTracker:
    def __init__(self, home_lat: float, home_lon: float, cache_dir: Path):
        self.home = (home_lat, home_lon)
        self.obs = _observer(home_lat, home_lon)
        self.cache = cache_dir / "iss.tle"
        self.sat: Optional[Satrec] = None
        self.tle_epoch = ""
        self.crew: Optional[int] = None
        self.passes: List[Pass] = []
        self._passes_until = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._load_cached()

    # ------------------------------------------------------------ data
    def _set_tle(self, l1: str, l2: str):
        sat = Satrec.twoline2rv(l1, l2)
        with self._lock:
            self.sat = sat
            self.tle_epoch = l1[18:32].strip()
            self._passes_until = 0.0

    def _load_cached(self):
        try:
            lines = [l.strip() for l in self.cache.read_text().splitlines() if l.strip()]
            l1 = next(l for l in lines if l.startswith("1 "))
            l2 = next(l for l in lines if l.startswith("2 "))
            self._set_tle(l1, l2)
        except Exception:
            pass

    def fetch(self):
        try:
            r = requests.get(TLE_URL, timeout=15)
            r.raise_for_status()
            lines = [l.strip() for l in r.text.splitlines() if l.strip()]
            l1 = next(l for l in lines if l.startswith("1 "))
            l2 = next(l for l in lines if l.startswith("2 "))
            self._set_tle(l1, l2)
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_text(r.text)
            print("INFO: ISS TLE updated, epoch", self.tle_epoch)
        except Exception as exc:
            print(f"WARNING: ISS TLE fetch failed: {exc}")
        try:
            r = requests.get(ASTROS_URL, timeout=10)
            people = r.json().get("people", [])
            self.crew = sum(1 for p in people if str(p.get("craft", "")).upper() == "ISS") or None
        except Exception:
            pass

    def start(self, interval_hours: float = 6.0):
        def loop():
            # CelesTrak blocks clients that re-download the same TLE too often,
            # so a restart reuses the on-disk copy while it is fresh.
            try:
                age = time.time() - self.cache.stat().st_mtime
            except OSError:
                age = float("inf")
            wait = 0.0 if (self.sat is None or age > interval_hours * 3600) else interval_hours * 3600 - age
            while not self._stop.wait(wait):
                self.fetch()
                wait = interval_hours * 3600
        threading.Thread(target=loop, daemon=True, name="iss-tle").start()

    def stop(self):
        self._stop.set()

    # ------------------------------------------------------------ propagation
    def _propagate(self, times: np.ndarray):
        sat = self.sat
        jd = np.empty_like(times)
        fr = np.empty_like(times)
        for i, t in enumerate(times):
            jd[i], fr[i] = _jd(float(t))
        err, r, v = sat.sgp4_array(jd, fr)
        ecef = _ecef(r, _gmst(jd + fr))
        return ecef, r, v, err

    def state(self, now: Optional[float] = None) -> Optional[State]:
        if self.sat is None:
            return None
        now = time.time() if now is None else now
        ecef, r, v, err = self._propagate(np.array([now]))
        if err[0]:
            return None
        lat, lon, alt = _latlon(ecef)
        el, az, rng = look_angles(ecef, self.obs)
        jd, fr = _jd(now)
        sun = _sun_eci(jd + fr)
        rv = r[0]
        proj = rv @ sun
        sunlit = proj > 0 or np.linalg.norm(rv - proj * sun) > R_EARTH
        gmst = float(_gmst(np.array([jd + fr]))[0])
        sun_ecef = _ecef(sun[None, :], np.array([gmst]))[0]
        s_lat, s_lon, _ = _latlon(sun_ecef * 1e6)
        footprint = math.degrees(math.acos(R_EARTH / (R_EARTH + float(alt[0]))))
        return State(now, float(lat[0]), float(lon[0]), float(alt[0]), float(np.linalg.norm(v[0])),
                     bool(sunlit), float(el[0]), float(az[0]), float(rng[0]), footprint,
                     (float(s_lat), float(s_lon)))

    def ground_track(self, now: float, back_min: float = 45, ahead_min: float = 95, step_s: float = 30):
        if self.sat is None:
            return None
        times = np.arange(now - back_min * 60, now + ahead_min * 60, step_s)
        ecef, _, _, err = self._propagate(times)
        lat, lon, alt = _latlon(ecef)
        return times, lat, lon, alt

    def upcoming_passes(self, now: Optional[float] = None, hours: float = 36) -> List[Pass]:
        """Passes above MIN_ELEV over home, recomputed when the window runs out."""
        now = time.time() if now is None else now
        with self._lock:
            if self.sat is not None and (now > self._passes_until or not self.passes):
                self.passes = self._compute_passes(now, hours)
                self._passes_until = now + 1800
            return [p for p in self.passes if p.los > now]

    def _compute_passes(self, now: float, hours: float) -> List[Pass]:
        step = 20.0
        times = np.arange(now - 900, now + hours * 3600, step)
        ecef, r, _, err = self._propagate(times)
        el, az, _ = look_angles(ecef, self.obs)
        up = el >= MIN_ELEV
        passes = []
        i = 0
        n = len(times)
        while i < n:
            if not up[i]:
                i += 1
                continue
            j = i
            while j < n and up[j]:
                j += 1
            k = i + int(np.argmax(el[i:j]))
            # visibility at culmination: ISS sunlit, observer in darkness
            jd, fr = _jd(float(times[k]))
            sun = _sun_eci(jd + fr)
            rv = r[k]
            proj = rv @ sun
            sunlit = proj > 0 or np.linalg.norm(rv - proj * sun) > R_EARTH
            gmst = float(_gmst(np.array([jd + fr]))[0])
            sun_ecef = _ecef(sun[None, :], np.array([gmst]))[0]
            sun_el = float(np.degrees(np.arcsin(np.clip(sun_ecef @ self.obs[1], -1, 1))))
            passes.append(Pass(float(times[i]), float(times[j - 1]), float(el[k]), float(times[k]),
                               float(az[i]), float(az[j - 1]), bool(sunlit and sun_el < -6)))
            i = j
        return passes
