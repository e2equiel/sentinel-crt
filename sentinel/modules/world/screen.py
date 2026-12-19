"""WORLD screen: day and night over a flat world map, with world clocks.

Equirectangular coastlines, the live terminator with civil, nautical and
astronomical twilight as dot shading, the subsolar and sublunar points, home,
and a column of city clocks marked day or night. Layers are cached and the
night shading is recomputed once a minute.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.modules.common.feed import home_location
from sentinel.modules.sky import ephem
from sentinel.ui import kit

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

COAST = Path(__file__).resolve().parents[2] / "assets" / "geo" / "coast110.npz"
CITIES = [
    ("BUENOS AIRES", "America/Argentina/Buenos_Aires", -34.6, -58.4),
    ("NEW YORK", "America/New_York", 40.7, -74.0),
    ("LOS ANGELES", "America/Los_Angeles", 34.1, -118.2),
    ("LONDON", "Europe/London", 51.5, -0.1),
    ("MADRID", "Europe/Madrid", 40.4, -3.7),
    ("MOSCOW", "Europe/Moscow", 55.8, 37.6),
    ("DUBAI", "Asia/Dubai", 25.2, 55.3),
    ("TOKYO", "Asia/Tokyo", 35.7, 139.7),
    ("SYDNEY", "Australia/Sydney", -33.9, 151.2),
]


def subpoint(ra: float, dec: float, t: float):
    """Geographic point under a body (lat, lon) from its RA/Dec at time t."""
    gmst = ephem.lst_deg(t, 0.0)
    lon = (ra - gmst + 540) % 360 - 180
    return dec, lon


class WorldModule(ScreenModule):
    slug = "world"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.coast = np.load(COAST)["seg"]
        self.map_layer: Optional[pygame.Surface] = None
        self.night: Optional[pygame.Surface] = None
        self.night_t = 0.0
        self.layer_color = None
        self.home = (0.0, 0.0)
        self.sun = self.moon = (0.0, 0.0)

    def on_load(self) -> None:
        self.home = home_location(self)

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // WORLD"

    def _map_rect(self) -> pygame.Rect:
        cr = self.app.content_rect
        w = cr.width - 176
        h = w // 2
        return pygame.Rect(cr.left, cr.top + max(0, (cr.height - h) // 2 - 10), w, h)

    def _xy(self, lat, lon, r):
        return r.left + (lon + 180) / 360 * r.width, r.top + (90 - lat) / 180 * r.height

    def _build_map(self, r: pygame.Rect, color, target):
        layer = pygame.Surface(r.size, pygame.SRCALPHA, target)
        layer.fill((0, 0, 0, 0))
        for lon in range(-180, 181, 30):
            x = (lon + 180) / 360 * r.width
            for y in range(0, r.height, 4):
                layer.fill(kit.faint(color), (int(x), y, 1, 1))
        for lat in range(-60, 61, 30):
            y = (90 - lat) / 180 * r.height
            for x in range(0, r.width, 4):
                layer.fill(kit.faint(color) if lat else kit.dim(color), (x, int(y), 1, 1))
        seg = self.coast
        x = (seg[..., 0] + 180) / 360 * r.width
        y = (90 - seg[..., 1]) / 180 * r.height
        for i in range(len(seg)):
            if abs(x[i, 0] - x[i, 1]) > r.width / 2:
                continue
            pygame.draw.line(layer, color, (float(x[i, 0]), float(y[i, 0])), (float(x[i, 1]), float(y[i, 1])), 1)
        self.map_layer = layer

    def _build_night(self, r: pygame.Rect, color, target, t):
        bodies, _ = ephem.bodies(t, 0.0, 0.0)
        s, m = bodies["SUN"], bodies["MOON"]
        self.sun = subpoint(s.ra, s.dec, t)
        self.moon = subpoint(m.ra, m.dec, t)
        step = 4
        xs = np.arange(step // 2, r.width, step)
        ys = np.arange(step // 2, r.height, step)
        lon = np.radians(xs / r.width * 360 - 180)[None, :]
        lat = np.radians(90 - ys / r.height * 180)[:, None]
        slat, slon = math.radians(self.sun[0]), math.radians(self.sun[1])
        alt = np.degrees(np.arcsin(np.sin(lat) * math.sin(slat) + np.cos(lat) * math.cos(slat) * np.cos(lon - slon)))
        layer = pygame.Surface(r.size, pygame.SRCALPHA, target)
        layer.fill((0, 0, 0, 0))
        # deeper night = denser dots; daylight stays clean
        levels = ((-18.0, kit.scale(color, 0.5), 1), (-12.0, kit.scale(color, 0.4), 2), (-6.0, kit.scale(color, 0.3), 2), (0.0, kit.scale(color, 0.22), 3))
        for j, y in enumerate(ys):
            row = alt[j]
            for i in np.nonzero(row < 0)[0]:
                a = row[i]
                for lim, col, every in levels:
                    if a < lim or lim == 0.0:
                        if (i + j) % every == 0:
                            layer.fill(col, (int(xs[i]) - 1, int(y) - 1, 2, 2))
                        break
        # terminator line
        pts = []
        for x in range(0, r.width, 3):
            lo = math.radians(x / r.width * 360 - 180)
            # latitude where altitude = 0
            tan_s = math.tan(slat) if abs(slat) > 1e-6 else 1e-6
            la = math.degrees(math.atan(-math.cos(lo - slon) / tan_s))
            pts.append((x, (90 - la) / 180 * r.height))
        pygame.draw.lines(layer, kit.AMBER, False, pts, 1)
        self.night = layer
        self.night_t = t

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        now = time.time()
        r = self._map_rect()
        if self.map_layer is None or self.layer_color != color:
            self._build_map(r, color, surface)
            self.layer_color = color
            self.night = None
        if self.night is None or now - self.night_t > 60:
            self._build_night(r, color, surface, now)
        # wipe-in reveal
        p = kit.ease(t, 0.0, 0.9)
        w = int(r.width * p)
        surface.blit(self.night, r.topleft, (0, 0, w, r.height))
        surface.blit(self.map_layer, r.topleft, (0, 0, w, r.height))
        if p < 1:
            pygame.draw.line(surface, kit.INK, (r.left + w, r.top), (r.left + w, r.bottom), 2)
        kit.brackets(surface, r.inflate(8, 8), color, 10, 2)

        if p >= 1:
            sx, sy = self._xy(*self.sun, r)
            pygame.draw.circle(surface, kit.AMBER, (int(sx), int(sy)), 6, 2)
            pygame.draw.circle(surface, kit.AMBER, (int(sx), int(sy)), 2)
            kit.text(surface, "SUN", (sx + 9, sy - 6), kit.AMBER, "xs")
            mx, my = self._xy(*self.moon, r)
            pygame.draw.circle(surface, kit.INK, (int(mx), int(my)), 4, 1)
            kit.text(surface, "MOON", (mx + 7, my - 6), kit.INK, "xs")
            hx, hy = self._xy(*self.home, r)
            kit.crosshair(surface, (int(hx), int(hy)), kit.INK, 7, 2)
            if kit.blink(t, 1):
                pygame.draw.circle(surface, kit.INK, (int(hx), int(hy)), 10, 1)
            kit.text(surface, "HOME", (hx + 10, hy + 4), kit.INK, "xs")
            # city dots
            for name, _, lat, lon in CITIES:
                cx, cy = self._xy(lat, lon, r)
                surface.fill(color, (int(cx) - 1, int(cy) - 1, 3, 3))
        # longitude labels
        for lon in range(-150, 181, 60):
            x, _ = self._xy(0, lon, r)
            kit.text(surface, f"{abs(lon)}{'E' if lon > 0 else 'W' if lon < 0 else ''}", (x, r.bottom + 6), kit.faint(color), "xs", "midtop")

        # ---- clocks
        cr = app.content_rect
        panel = pygame.Rect(cr.right - 166, cr.top, 166, cr.height)
        body = kit.panel(surface, panel, "WORLD CLOCK", color, t, code="UTC" + datetime.now(timezone.utc).strftime(" %H:%M"))
        y = body.top
        slat, slon = math.radians(self.sun[0]), math.radians(self.sun[1])
        for i, (name, tz, lat, lon) in enumerate(CITIES):
            if kit.ease(t, 0.2 + i * 0.06, 0.15) <= 0 or y > body.bottom - 30:
                break
            try:
                local = datetime.now(ZoneInfo(tz)) if ZoneInfo else datetime.utcnow()
            except Exception:
                local = datetime.utcnow()
            alt = math.degrees(math.asin(math.sin(math.radians(lat)) * math.sin(slat)
                                         + math.cos(math.radians(lat)) * math.cos(slat) * math.cos(math.radians(lon) - slon)))
            day = alt > 0
            kit.text(surface, name, (body.left, y), kit.INK if day else color, "xs")
            kit.text(surface, local.strftime("%H:%M"), (body.right, y - 3), kit.INK if day else kit.dim(color), "m", "topright")
            kit.text(surface, "DAY" if day else "NIGHT", (body.left, y + 11), kit.AMBER if day else kit.faint(color), "xs")
            off = local.utcoffset() or timedelta()
            hours = off.total_seconds() / 3600
            kit.text(surface, f"UTC{hours:+.0f}" if hours == int(hours) else f"UTC{hours:+.1f}", (body.left + 48, y + 11), kit.faint(color), "xs")
            y += 30
        app.status_line = f"SUBSOLAR {abs(self.sun[0]):.1f}{'N' if self.sun[0] >= 0 else 'S'} {abs(self.sun[1]):.1f}{'E' if self.sun[1] >= 0 else 'W'}"
