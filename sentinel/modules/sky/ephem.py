"""Low-precision Sun, Moon and planet positions (Paul Schlyter's method).

Accurate to roughly a degree for the planets and half a degree for the Moon,
which is plenty for a sky chart. Angles in degrees unless noted.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Dict, Tuple

import numpy as np

R = math.radians
D = math.degrees

PLANETS = {
    # name: (N0, N1, i0, i1, w0, w1, a, e0, e1, M0, M1, typical magnitude)
    "MERCURY": (48.3313, 3.24587e-5, 7.0047, 5.00e-8, 29.1241, 1.01444e-5, 0.387098, 0.205635, 5.59e-10, 168.6562, 4.0923344368, 0.0),
    "VENUS": (76.6799, 2.46590e-5, 3.3946, 2.75e-8, 54.8910, 1.38374e-5, 0.723330, 0.006773, -1.302e-9, 48.0052, 1.6021302244, -4.2),
    "MARS": (49.5574, 2.11081e-5, 1.8497, -1.78e-8, 286.5016, 2.92961e-5, 1.523688, 0.093405, 2.516e-9, 18.6021, 0.5240207766, 0.6),
    "JUPITER": (100.4542, 2.76854e-5, 1.3030, -1.557e-7, 273.8777, 1.64505e-5, 5.20256, 0.048498, 4.469e-9, 19.8950, 0.0830853001, -2.3),
    "SATURN": (113.6634, 2.38980e-5, 2.4886, -1.081e-7, 339.3939, 2.97661e-5, 9.55475, 0.055546, -9.499e-9, 316.9670, 0.0334442282, 0.7),
}


# Outer planets for the orrery (not naked-eye, so not in PLANETS)
OUTER = {
    "URANUS": (74.0005, 1.3978e-5, 0.7733, 1.9e-8, 96.6612, 3.0565e-5, 19.18171, 0.047318, 7.45e-9, 142.5905, 0.011725806, 5.7),
    "NEPTUNE": (131.7806, 3.0173e-5, 1.7700, -2.55e-7, 272.8461, -6.027e-6, 30.05826, 0.008606, 2.15e-9, 260.2471, 0.005995147, 7.8),
}


def heliocentric(t: float) -> Dict[str, Tuple[float, float, float]]:
    """Heliocentric ecliptic coordinates (AU) of the planets and Earth at time ``t``."""
    d = day_number(t)
    out = {}
    for name, el in {**PLANETS, **OUTER}.items():
        N0, N1, i0, i1, w0, w1, a, e0, e1, M0, M1, _ = el
        out[name] = _orbit(N0 + N1 * d, i0 + i1 * d, w0 + w1 * d, a, e0 + e1 * d, M0 + M1 * d)
    sx, sy, sz = _sun_ecl(d)
    out["EARTH"] = (-sx, -sy, -sz)
    return out


def orbit_path(name: str, t: float, n: int = 120) -> np.ndarray:
    """One full orbit of a planet as heliocentric ecliptic points (AU)."""
    if name == "EARTH":
        d = day_number(t)
        pts = []
        for k in range(n + 1):
            sx, sy, sz = _sun_ecl(d + k * 365.256 / n)
            pts.append((-sx, -sy, -sz))
        return np.array(pts)
    el = {**PLANETS, **OUTER}[name]
    N0, N1, i0, i1, w0, w1, a, e0, e1, M0, M1, _ = el
    d = day_number(t)
    return np.array([_orbit(N0 + N1 * d, i0 + i1 * d, w0 + w1 * d, a, e0 + e1 * d, M0 + M1 * d + 360.0 * k / n)
                     for k in range(n + 1)])


def day_number(t: float) -> float:
    """Days since 2000 Jan 0.0 UT."""
    return t / 86400.0 + 2440587.5 - 2451543.5


def _kepler(M: float, e: float) -> float:
    E = M + e * math.sin(M) * (1 + e * math.cos(M))
    for _ in range(5):
        E -= (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
    return E


def _orbit(N, i, w, a, e, M):
    """Heliocentric (or geocentric for the Moon) ecliptic rectangular coordinates."""
    N, i, w, M = R(N), R(i), R(w), R(M % 360)
    E = _kepler(M, e)
    xv, yv = a * (math.cos(E) - e), a * math.sqrt(1 - e * e) * math.sin(E)
    v, r = math.atan2(yv, xv), math.hypot(xv, yv)
    vw = v + w
    return (r * (math.cos(N) * math.cos(vw) - math.sin(N) * math.sin(vw) * math.cos(i)),
            r * (math.sin(N) * math.cos(vw) + math.cos(N) * math.sin(vw) * math.cos(i)),
            r * math.sin(vw) * math.sin(i))


def _sun_ecl(d: float) -> Tuple[float, float, float]:
    w = R(282.9404 + 4.70935e-5 * d)
    e = 0.016709 - 1.151e-9 * d
    M = R((356.0470 + 0.9856002585 * d) % 360)
    E = _kepler(M, e)
    xv, yv = math.cos(E) - e, math.sqrt(1 - e * e) * math.sin(E)
    v, r = math.atan2(yv, xv), math.hypot(xv, yv)
    lon = v + w
    return r * math.cos(lon), r * math.sin(lon), 0.0


def _ecl_to_radec(x, y, z, d):
    ecl = R(23.4393 - 3.563e-7 * d)
    ye = y * math.cos(ecl) - z * math.sin(ecl)
    ze = y * math.sin(ecl) + z * math.cos(ecl)
    return D(math.atan2(ye, x)) % 360, D(math.atan2(ze, math.hypot(x, ye)))


def _moon_ecl(d: float):
    N = 125.1228 - 0.0529538083 * d
    i, w = 5.1454, 318.0634 + 0.1643573223 * d
    M = 115.3654 + 13.0649929509 * d
    x, y, z = _orbit(N, i, w, 60.2666, 0.054900, M)
    lon, lat = math.atan2(y, x), math.atan2(z, math.hypot(x, y))
    # main perturbations in longitude (evection, variation, yearly equation)
    Ms = R(356.0470 + 0.9856002585 * d)
    Mm = R(M % 360)
    Ls = Ms + R(282.9404 + 4.70935e-5 * d)
    Lm = Mm + R(w) + R(N)
    Dm = Lm - Ls
    F = Lm - R(N)
    lon += R(-1.274 * math.sin(Mm - 2 * Dm) + 0.658 * math.sin(2 * Dm) - 0.186 * math.sin(Ms)
             - 0.059 * math.sin(2 * Mm - 2 * Dm) - 0.057 * math.sin(Mm - 2 * Dm + Ms))
    lat += R(-0.173 * math.sin(F - 2 * Dm))
    return math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)


def lst_deg(t: float, lon: float) -> float:
    jd = t / 86400.0 + 2440587.5
    return (280.46061837 + 360.98564736629 * (jd - 2451545.0) + lon) % 360


def horizon_matrix(t: float, lat: float, lon: float) -> np.ndarray:
    """3x3 matrix taking equatorial unit vectors to (east, north, up)."""
    th = R(lst_deg(t, lon))
    rz = np.array([[math.cos(th), math.sin(th), 0], [-math.sin(th), math.cos(th), 0], [0, 0, 1]])
    p = R(lat)
    local = np.array([[0, 1, 0], [-math.sin(p), 0, math.cos(p)], [math.cos(p), 0, math.sin(p)]])
    return (local @ rz).astype(np.float32)


def radec_vec(ra: float, dec: float) -> np.ndarray:
    return np.array([math.cos(R(dec)) * math.cos(R(ra)), math.cos(R(dec)) * math.sin(R(ra)), math.sin(R(dec))])


def altaz(m: np.ndarray, v: np.ndarray) -> Tuple[float, float]:
    e, n, u = m @ v
    return D(math.asin(max(-1.0, min(1.0, u)))), D(math.atan2(e, n)) % 360


@dataclass
class Body:
    name: str
    ra: float
    dec: float
    alt: float
    az: float
    mag: float


def bodies(t: float, lat: float, lon: float) -> Tuple[Dict[str, Body], float]:
    """Sun, Moon and planets for time ``t``; also returns the Moon's illuminated fraction."""
    d = day_number(t)
    m = horizon_matrix(t, lat, lon)
    sx, sy, sz = _sun_ecl(d)
    out = {}
    ra, dec = _ecl_to_radec(sx, sy, sz, d)
    out["SUN"] = Body("SUN", ra, dec, *altaz(m, radec_vec(ra, dec)), -26.7)
    mx, my, mz = _moon_ecl(d)
    ra, dec = _ecl_to_radec(mx, my, mz, d)
    out["MOON"] = Body("MOON", ra, dec, *altaz(m, radec_vec(ra, dec)), -11.0)
    # phase: angle between Sun and Moon as seen from Earth
    sun_dir = np.array([sx, sy, sz]) / math.sqrt(sx * sx + sy * sy + sz * sz)
    elong = math.acos(max(-1.0, min(1.0, float(np.dot(sun_dir, [mx, my, mz])))))
    illum = (1 - math.cos(elong)) / 2
    waxing = (math.atan2(my, mx) - math.atan2(sy, sx)) % (2 * math.pi) < math.pi
    for name, el in PLANETS.items():
        N0, N1, i0, i1, w0, w1, a, e0, e1, M0, M1, mag = el
        x, y, z = _orbit(N0 + N1 * d, i0 + i1 * d, w0 + w1 * d, a, e0 + e1 * d, M0 + M1 * d)
        ra, dec = _ecl_to_radec(x + sx, y + sy, z + sz, d)
        out[name] = Body(name, ra, dec, *altaz(m, radec_vec(ra, dec)), mag)
    return out, illum if waxing else -illum


def twilight(sun_alt: float) -> str:
    if sun_alt > 0:
        return "DAYLIGHT"
    if sun_alt > -6:
        return "CIVIL TWILIGHT"
    if sun_alt > -12:
        return "NAUTICAL TWILIGHT"
    if sun_alt > -18:
        return "ASTRONOMICAL TWILIGHT"
    return "FULL NIGHT"


def now() -> float:
    return time.time()
