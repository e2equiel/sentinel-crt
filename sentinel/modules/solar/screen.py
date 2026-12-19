"""SPACE WEATHER screen: the Sun, the solar wind and Earth, driven by NOAA SWPC data.

Scene (left): a rotating wireframe Sun with coronal loops, solar-wind streams
flowing at the measured speed, and Earth behind its bow shock (which moves
closer when the wind pressure rises). Panel (right): NOAA R/S/G scales, Kp
for the last three days, X-ray flare class and solar wind.
"""

from __future__ import annotations

import math
import random
import time
from typing import Optional

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.ui import kit

from .tracker import SpaceWeatherTracker, flare_class

try:
    from sentinel.gl.gfx import look_at, perspective
    from sentinel.gl.globe import Globe, LineBatch, rot_y
except Exception:  # pragma: no cover - SDL-only installs
    Globe = None

EARTH_X = 7.0
EARTH_R = 0.42
SCALE_TEXT = {"R": "RADIO BLACKOUT", "S": "RADIATION STORM", "G": "GEOMAG STORM"}


def _kp_label(kp: float) -> str:
    if kp >= 5:
        return f"STORM G{min(5, int(kp) - 4)}"
    return "ACTIVE" if kp >= 4 else "UNSETTLED" if kp >= 3 else "QUIET"


class SpaceWeatherModule(ScreenModule):
    slug = "space_weather"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.tracker: Optional[SpaceWeatherTracker] = None
        self.globe = None
        self.mvp = np.eye(4, dtype=np.float32)
        self.yaw = 0.0
        rng = random.Random(7)
        # solar-wind streamlines: start height/depth offsets and phase
        self.streams = [(rng.uniform(-1.6, 1.6), rng.uniform(-1.6, 1.6), rng.random()) for _ in range(44)]
        self.loops = [(rng.uniform(-35, 35), rng.uniform(0, 360), rng.uniform(6, 14)) for _ in range(4)]
        self._data = None
        self._storm = False

    def on_load(self) -> None:
        self.tracker = SpaceWeatherTracker()
        self.tracker.start(float((self.config or {}).get("refresh_seconds", 300)))

    def on_unload(self) -> None:
        if self.tracker:
            self.tracker.stop()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // SPACE WEATHER"

    def update(self, dt: float) -> None:
        if not self.tracker:
            return
        d = self.tracker.snapshot()
        self._data = d
        kp = d["kp"][-1][1] if d["kp"] else 0.0
        storm = kp >= 6 or int(d["scales"].get("G", "0") or 0) >= 2
        if storm:
            self.report_state("storm", metadata={"kp": kp}, expires_in=900.0)
        elif self._storm:
            self.report_state(None)
        self._storm = storm
        if self.active:
            self.yaw = 0.28 * math.sin(time.monotonic() * 0.05)  # gentle sway, keeps both bodies framed

    def _rects(self):
        cr = self.app.content_rect
        return pygame.Rect(cr.left, cr.top, cr.width - 220, cr.height), pygame.Rect(cr.right - 212, cr.top, 212, cr.height)

    # ------------------------------------------------------------ 3D
    def render_gl(self, gl) -> bool:  # pragma: no cover - OpenGL rendering
        if Globe is None or self.app is None or self._data is None:
            return False
        color = self.app.current_theme_color
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        rect, _ = self._rects()
        out = self.app.screen.get_size()
        t = time.monotonic()
        amber = np.array([v / 255 for v in kit.AMBER])
        c = np.array([v / 255 for v in color])
        ink = np.array([v / 255 for v in kit.INK])
        b = LineBatch()

        # Sun: latitude rings (static) plus meridians that rotate, all as one array each
        spin = t * 0.12
        if not hasattr(self, "_rings"):
            a = np.linspace(0, 2 * np.pi, 49)
            la = np.radians(np.arange(-60, 61, 30))[:, None]
            ring = np.stack([np.cos(a) * np.cos(la), np.broadcast_to(np.sin(la), (len(la), 49)), np.sin(a) * np.cos(la)], -1)
            self._rings = np.stack([ring[:, :-1], ring[:, 1:]], 2).reshape(-1, 3)
            self._mer_la = np.linspace(-np.pi / 2, np.pi / 2, 25)
        b._add(self._rings, amber * 0.8)
        lo = (spin + np.arange(12) * np.pi / 6)[:, None]
        la = self._mer_la
        mer = np.stack([np.cos(la) * np.cos(lo), np.broadcast_to(np.sin(la), (12, 25)), np.cos(la) * np.sin(lo)], -1)
        b._add(np.stack([mer[:, :-1], mer[:, 1:]], 2).reshape(-1, 3), amber * 0.55)
        # coronal loops anchored on the surface, rotating with it
        for lat, lon, h in self.loops:
            lo = math.radians(lon) + spin
            la = math.radians(lat)
            base = np.array([math.cos(la) * math.cos(lo), math.sin(la), math.cos(la) * math.sin(lo)])
            side = np.cross(base, [0.0, 1.0, 0.0])
            side /= np.linalg.norm(side) + 1e-9
            s = np.linspace(0, math.pi, 17)[:, None]
            pts = base * (1 + math.radians(h) * 3 * np.sin(s)) + side * np.cos(s) * 0.18
            b.polyline(pts, ink * (0.6 + 0.4 * math.sin(t * 2 + lon)))

        # solar wind: dashes flowing sun -> earth, bent around the bow shock (vectorized)
        wind = self._data["wind"]
        speed = float(wind.get("proton_speed") or 400.0)
        density = float(wind.get("proton_density") or 5.0)
        # bow-shock standoff shrinks with ram pressure ~ (n v^2)^(-1/6)
        standoff = EARTH_R * 2.6 * (max(density, 0.5) * speed ** 2 / (5 * 400 ** 2)) ** (-1 / 6)
        standoff = min(max(standoff, EARTH_R * 1.6), EARTH_R * 3.2)
        flow = speed / 400.0 * 0.22
        if not hasattr(self, "_st"):
            st = np.array(self.streams)
            self._st = np.repeat(st, 3, 0)
            self._st[:, 2] += np.tile(np.arange(3) / 3, len(st))
        y0, z0, ph = self._st[:, 0], self._st[:, 1], self._st[:, 2]
        u = (ph + t * flow) % 1.0
        x = 1.15 + u * (EARTH_X + 1.5 - 1.15)
        y, z = y0 * (0.5 + 0.5 * u), z0 * (0.5 + 0.5 * u)
        dx = x - (EARTH_X - standoff)
        r = np.maximum(np.hypot(y, z), 1e-3)
        lim = standoff * 1.8 + dx * 0.9
        push = np.where((dx > 0) & (r < lim), lim / r, 1.0)
        p0 = np.stack([x, y * push, z * push], 1)
        p1 = p0 + np.array([0.28, 0.0, 0.0])
        n = len(p0)
        seg = np.empty((n * 2, 7), np.float32)
        seg[0::2, :3], seg[1::2, :3] = p0, p1
        k = (0.35 + 0.5 * (1 - u))[:, None] * c
        seg[0::2, 3:6] = seg[1::2, 3:6] = k
        seg[:, 6] = 1.0
        b.chunks.append(seg)
        b.count += len(seg)
        # bow shock: a paraboloid outline in two planes, sunward of Earth
        s = np.linspace(-1.0, 1.0, 21)
        for plane in (0, 1):
            xs = EARTH_X - standoff + (s * standoff * 1.9) ** 2 / (2 * standoff)
            off = s * standoff * 1.9
            pts = np.stack([xs, off if plane == 0 else np.zeros_like(s), np.zeros_like(s) if plane == 0 else off], 1)
            b.polyline(pts, ink * 0.6)

        target = np.array([3.7, 0.0, 0.0], np.float32)
        dist = 17.5
        eye = target + np.array([math.sin(self.yaw) * dist, 4.5, math.cos(self.yaw) * dist], np.float32)
        proj = perspective(38, out[0] / out[1], 0.3, 80)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / out[0] * 2 - 1
        shift[1, 3] = 1 - rect.centery / out[1] * 2
        self.mvp = shift @ proj @ look_at(eye, target)
        gl.begin_scene(hi=True, line_width=2.0, clip=rect)
        # overlays first (sun, wind, shock), then Earth as a small wireframe globe
        self.globe.render(self.mvp, np.eye(4, dtype=np.float32), eye, b, draw_globe=False)
        m = np.eye(4, dtype=np.float32)
        m[:3, :3] *= EARTH_R
        m[0, 3] = EARTH_X
        self.globe.render(self.mvp, m @ rot_y(t * 0.2), eye, None, tint=color)
        self._standoff = standoff
        return True

    def _proj(self, p):
        v = self.mvp @ np.array([*p, 1.0], np.float32)
        if v[3] <= 0:
            return None
        size = self.app.screen.get_size()
        return int((v[0] / v[3] * 0.5 + 0.5) * size[0]), int((0.5 - v[1] / v[3] * 0.5) * size[1])

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app or self._data is None:
            return
        d = self._data
        color = app.current_theme_color
        t = app.section_time
        scene, panel = self._rects()

        for label, p, col in (("SUN", (0, -1.35, 0), kit.AMBER), ("EARTH", (EARTH_X, -0.8, 0), kit.INK),
                              ("BOW SHOCK", (EARTH_X - getattr(self, "_standoff", 1.0), 1.1, 0), kit.dim(color))):
            sp = self._proj(p)
            if sp and scene.collidepoint(sp):
                kit.text(surface, label, sp, col, "xs", "center")
        kit.text(surface, "NOT TO SCALE", (scene.left + 4, scene.bottom - 16), kit.faint(color), "xs")

        body = kit.panel(surface, panel, "SPACE WEATHER", color, t, code="NOAA SWPC")
        if not d["ok"]:
            kit.text(surface, kit.typed("CONTACTING SWPC...", t, 0.3), body.topleft, color, "s")
            return

        # NOAA scales as three boxes
        w = (body.width - 8) // 3
        for i, k in enumerate(("R", "S", "G")):
            v = int(d["scales"].get(k, "0") or 0)
            box = pygame.Rect(body.left + i * (w + 4), body.top, w, 34)
            col = kit.RED if v >= 3 else kit.AMBER if v >= 1 else kit.dim(color)
            pygame.draw.rect(surface, col, box, 2)
            kit.text(surface, f"{k}{v}", (box.centerx, box.top + 2), kit.INK if v else color, "l", "midtop")
        y = body.top + 40

        # Kp bars, last 3 days (3-hour bins)
        kp = d["kp"]
        cur = kp[-1][1] if kp else 0.0
        kit.text(surface, "PLANETARY K-INDEX", (body.left, y), kit.dim(color), "xs")
        r = kit.text(surface, f"KP {cur:.1f}", (body.left, y + 12), kit.AMBER if cur >= 5 else kit.INK, "l")
        kit.text(surface, _kp_label(cur), (body.right, y + 18), kit.AMBER if cur >= 4 else color, "s", "topright")
        chart = pygame.Rect(body.left, y + 44, body.width, 44)
        if kp:
            bw = chart.width / len(kp)
            for i, (_, v) in enumerate(kp):
                h = max(2, int(v / 9 * chart.height))
                col = kit.RED if v >= 7 else kit.AMBER if v >= 5 else color
                surface.fill(col, (chart.left + int(i * bw), chart.bottom - h, max(2, int(bw) - 2), h))
        pygame.draw.line(surface, kit.faint(color), (chart.left, chart.bottom), (chart.right, chart.bottom), 1)
        g5 = chart.bottom - int(5 / 9 * chart.height)
        for x in range(chart.left, chart.right - 18, 6):
            surface.fill(kit.dim(kit.AMBER), (x, g5, 3, 1))
        kit.text(surface, "G1", (chart.right, g5), kit.dim(kit.AMBER), "xs", "midright")
        kit.text(surface, "-3 D", (chart.left, chart.bottom + 2), kit.faint(color), "xs")
        kit.text(surface, "NOW", (chart.right, chart.bottom + 2), kit.faint(color), "xs", "topright")
        y = chart.bottom + 18

        # X-ray flux (log scale) and flare class
        flux = d["xray"]
        cls = flare_class(flux[-1] if flux else None)
        y = kit.kv(surface, body.left, y, body.width, "X-RAY CLASS", cls, color,
                   kit.AMBER if cls[:1] in "MX" else kit.INK, "m")
        # log flux against the flare classes: A B C M X are decades from 1e-8 W/m2
        xr = pygame.Rect(body.left, y + 4, body.width - 14, 54)
        lo, hi = -7.5, -3.5
        ypos = lambda v: xr.bottom - (min(max(v, lo), hi) - lo) / (hi - lo) * xr.height  # noqa: E731
        for dec, letter in zip(range(-7, -3), "BCMX"):
            yy = int(ypos(dec))
            hot = letter in "MX"
            for x in range(xr.left, xr.right, 4):
                surface.fill(kit.dim(kit.AMBER) if hot else kit.faint(color), (x, yy, 1, 1))
            kit.text(surface, letter, (body.right, yy), kit.dim(kit.AMBER) if hot else kit.dim(color), "xs", "midright")
        if len(flux) > 1:
            logs = [math.log10(max(f, 1e-9)) for f in flux]
            pts = [(xr.left + i / (len(logs) - 1) * xr.width, ypos(v)) for i, v in enumerate(logs)]
            pygame.draw.lines(surface, color, False, pts, 1)
        kit.text(surface, "-24 H", (xr.left, xr.bottom + 2), kit.faint(color), "xs")
        kit.text(surface, "NOW", (xr.right, xr.bottom + 2), kit.faint(color), "xs", "topright")
        y = xr.bottom + 20
        wind, mag = d["wind"], d["mag"]
        y = kit.kv(surface, body.left, y, body.width, "WIND SPEED", f"{wind.get('proton_speed', 0):.0f} KM/S", color, size="m")
        y = kit.kv(surface, body.left, y, body.width, "DENSITY", f"{wind.get('proton_density', 0):.1f} P/CM3", color, size="m")
        bz = mag.get("bz_gsm")
        if bz is not None:
            y = kit.kv(surface, body.left, y, body.width, "IMF BZ", f"{bz:+.1f} NT", color,
                       kit.RED if bz < -10 else kit.AMBER if bz < -5 else kit.INK, "m")
        status = "GEOMAGNETIC STORM IN PROGRESS" if cur >= 5 else "GEOMAGNETIC FIELD " + _kp_label(cur)
        app.status_line = f"{status} // FLARE {cls}"
