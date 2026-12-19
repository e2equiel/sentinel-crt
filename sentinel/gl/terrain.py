"""Terrain loading and contour extraction for the GL airspace view.

Elevation comes from the public Terrarium tiles (AWS Terrain Tiles), the same
source used by airspace-3d-card (MIT, github.com/Eastyuk/airspace-3d-card).
The DEM is resampled onto a local square grid centred on home and cached on
disk, so the network is only needed the first time for a given location.
"""

from __future__ import annotations

import hashlib
import io
import math
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

TERRARIUM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
TILE = 256
EARTH_M = 40075016.686
M_PER_DEG_LAT = 111320.0


@dataclass
class DEM:
    elev: np.ndarray  # (n, n) float32 metres; row 0 = north, col 0 = west
    half_m: float
    step_m: float
    lat0: float
    lon0: float

    @property
    def n(self) -> int:
        return self.elev.shape[0]

    def xy_axes(self) -> tuple[np.ndarray, np.ndarray]:
        """East (x) and north (y) coordinates in metres for columns/rows."""
        ax = np.linspace(-self.half_m, self.half_m, self.n, dtype=np.float32)
        return ax, ax[::-1].copy()

    def height_at(self, east_m: float, north_m: float) -> float:
        c = (east_m + self.half_m) / self.step_m
        r = (self.half_m - north_m) / self.step_m
        c = min(max(c, 0.0), self.n - 1.001)
        r = min(max(r, 0.0), self.n - 1.001)
        c0, r0 = int(c), int(r)
        fc, fr = c - c0, r - r0
        e = self.elev
        top = e[r0, c0] * (1 - fc) + e[r0, c0 + 1] * fc
        bot = e[r0 + 1, c0] * (1 - fc) + e[r0 + 1, c0 + 1] * fc
        return float(top * (1 - fr) + bot * fr)


def _lon2px(lon: float, z: int) -> float:
    return (lon + 180.0) / 360.0 * TILE * 2**z


def _lat2px(lat: float, z: int) -> float:
    s = math.sin(math.radians(lat))
    return (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * TILE * 2**z


def _pick_zoom(lat0: float, step_m: float) -> int:
    for z in range(4, 14):
        mpp = EARTH_M * math.cos(math.radians(lat0)) / (TILE * 2**z)
        if mpp <= step_m * 0.75:
            return z
    return 13


def _fetch_tile(z: int, x: int, y: int, url: str) -> np.ndarray:
    from PIL import Image

    req = urllib.request.Request(url.format(z=z, x=x, y=y), headers={"User-Agent": "sentinel-crt"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        img = Image.open(io.BytesIO(resp.read())).convert("RGB")
    d = np.asarray(img, dtype=np.float32)
    return d[..., 0] * 256.0 + d[..., 1] + d[..., 2] / 256.0 - 32768.0


def load_dem(lat0: float, lon0: float, half_m: float, step_m: float,
             cache_dir: Path, url: str = TERRARIUM_URL) -> DEM:
    n = 2 * round(half_m / step_m) + 1
    half_m = (n - 1) / 2 * step_m
    key = hashlib.sha1(f"{lat0:.5f}|{lon0:.5f}|{half_m}|{step_m}|{url}".encode()).hexdigest()[:16]
    cache = cache_dir / f"dem_{key}.npy"
    if cache.exists():
        return DEM(np.load(cache), half_m, step_m, lat0, lon0)

    z = _pick_zoom(lat0, step_m)
    m_lon = M_PER_DEG_LAT * math.cos(math.radians(lat0))
    lat_n, lat_s = lat0 + half_m / M_PER_DEG_LAT, lat0 - half_m / M_PER_DEG_LAT
    lon_w, lon_e = lon0 - half_m / m_lon, lon0 + half_m / m_lon
    px0, px1 = _lon2px(lon_w, z), _lon2px(lon_e, z)
    py0, py1 = _lat2px(lat_n, z), _lat2px(lat_s, z)
    tx0, tx1 = int(px0 // TILE), int(px1 // TILE)
    ty0, ty1 = int(py0 // TILE), int(py1 // TILE)

    mosaic = np.zeros(((ty1 - ty0 + 1) * TILE, (tx1 - tx0 + 1) * TILE), np.float32)
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            mosaic[(ty - ty0) * TILE:(ty - ty0 + 1) * TILE,
                   (tx - tx0) * TILE:(tx - tx0 + 1) * TILE] = _fetch_tile(z, tx, ty, url)

    # Sample the mosaic on the local metric grid (bilinear).
    east = np.linspace(-half_m, half_m, n)
    north = np.linspace(half_m, -half_m, n)
    lons = lon0 + east / m_lon
    lats = lat0 + north / M_PER_DEG_LAT
    gx = np.array([_lon2px(v, z) for v in lons]) - tx0 * TILE - 0.5
    gy = np.array([_lat2px(v, z) for v in lats]) - ty0 * TILE - 0.5
    X, Y = np.meshgrid(gx, gy)
    x0 = np.clip(np.floor(X).astype(int), 0, mosaic.shape[1] - 2)
    y0 = np.clip(np.floor(Y).astype(int), 0, mosaic.shape[0] - 2)
    fx, fy = X - x0, Y - y0
    m = mosaic
    elev = (m[y0, x0] * (1 - fx) * (1 - fy) + m[y0, x0 + 1] * fx * (1 - fy)
            + m[y0 + 1, x0] * (1 - fx) * fy + m[y0 + 1, x0 + 1] * fx * fy).astype(np.float32)

    cache_dir.mkdir(parents=True, exist_ok=True)
    np.save(cache, elev)
    return DEM(elev, half_m, step_m, lat0, lon0)


def nice_interval(relief_m: float, max_lines: int = 28) -> float:
    """Contour interval in metres giving at most ~max_lines lines over the relief."""
    raw = max(relief_m, 1.0) / max_lines
    for v in (1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 250, 500):
        if v >= raw:
            return float(v)
    return 1000.0


def smoothed(elev: np.ndarray, passes: int = 2) -> np.ndarray:
    """Cheap 3x3 box blur, repeated; removes DEM noise that makes contours fuzzy."""
    e = elev.astype(np.float32)
    for _ in range(passes):
        p = np.pad(e, 1, mode="edge")
        e = sum(p[dy:dy + e.shape[0], dx:dx + e.shape[1]] for dy in range(3) for dx in range(3)) / 9.0
    return e


def contour_segments(dem: DEM, interval_m: float, index_every: int = 5, smooth_passes: int = 2):
    """Return (segments, levels, is_index).

    segments: (k, 2, 2) float32 array of east/north metre pairs.
    levels:   (k,) elevation of each segment.
    is_index: (k,) bool, True for the bright index contours.
    """
    import contourpy

    x, y = dem.xy_axes()
    gen = contourpy.contour_generator(x, y, smoothed(dem.elev, smooth_passes),
                                      line_type=contourpy.LineType.SeparateCode)
    lo = math.ceil(float(dem.elev.min()) / interval_m) * interval_m
    hi = float(dem.elev.max())
    segs, levs, idx = [], [], []
    level = lo
    while level <= hi:
        lines, _codes = gen.lines(level)
        k = round(level / interval_m)
        for line in lines:
            if len(line) < 2:
                continue
            pairs = np.stack([line[:-1], line[1:]], axis=1).astype(np.float32)
            segs.append(pairs)
            levs.append(np.full(len(pairs), level, np.float32))
            idx.append(np.full(len(pairs), k % index_every == 0))
        level += interval_m
    if not segs:
        return np.zeros((0, 2, 2), np.float32), np.zeros(0, np.float32), np.zeros(0, bool)
    return np.concatenate(segs), np.concatenate(levs), np.concatenate(idx)
