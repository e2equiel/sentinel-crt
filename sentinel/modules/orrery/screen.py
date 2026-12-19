"""ORRERY screen: the solar system today, computed locally.

Orbits and planet positions from the low-precision ephemeris, drawn in 3D
with a square-root distance scale so the inner and outer planets share the
view. A 30-day trail shows each planet's motion; dashed arrows point to
where the two Voyagers are heading out of the system. The panel lists the
distance of each planet from the Sun and from Earth, with light time.
"""

from __future__ import annotations

import math
import time
from typing import Dict, Optional

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.modules.sky import ephem
from sentinel.ui import kit

try:
    from sentinel.gl.gfx import look_at, perspective
    from sentinel.gl.globe import Globe, LineBatch, project
except Exception:  # pragma: no cover - SDL-only installs
    Globe = None

ORDER = ["MERCURY", "VENUS", "EARTH", "MARS", "JUPITER", "SATURN", "URANUS", "NEPTUNE"]
SIZE = {"MERCURY": 2, "VENUS": 3, "EARTH": 3, "MARS": 2, "JUPITER": 5, "SATURN": 4, "URANUS": 3, "NEPTUNE": 3}
AU_LIGHT_MIN = 8.317
# Approximate outbound directions (heliocentric ecliptic longitude, latitude, degrees)
VOYAGERS = {"VOYAGER 1": (255.0, 35.0), "VOYAGER 2": (290.0, -37.0)}


def to_gl(p) -> np.ndarray:
    """Ecliptic AU -> scene units (log-compressed radius, ecliptic plane = XZ)."""
    p = np.asarray(p, dtype=np.float64)
    r = np.linalg.norm(p, axis=-1, keepdims=True)
    k = 2.6 * np.log10(1 + 4 * np.maximum(r, 1e-9)) / np.maximum(r, 1e-9)
    q = p * k
    return np.stack([q[..., 0], q[..., 2], -q[..., 1]], -1).astype(np.float32)


class OrreryModule(ScreenModule):
    slug = "orrery"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.globe = None
        self.mvp = np.eye(4, dtype=np.float32)
        self.yaw = 0.0
        self.pos: Dict[str, tuple] = {}
        self._orbits = None
        self._orbits_day = None
        self._trails = None

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // ORRERY"

    def update(self, dt: float) -> None:
        if not self.active:
            return
        self.yaw += dt * 0.05
        now = time.time()
        if now - getattr(self, "_pos_t", 0) > 5:
            self.pos = ephem.heliocentric(now)
            self._pos_t = now
            # distances for the panel, worked out here instead of every frame
            earth = np.array(self.pos["EARTH"])
            self._dist = {n: (float(np.linalg.norm(np.array(self.pos[n]))), float(np.linalg.norm(np.array(self.pos[n]) - earth)))
                          for n in ORDER}
            self._gl_pos = {n: to_gl(self.pos[n]) for n in ORDER}
        day = int(now // 86400)
        if self._orbits_day != day:
            self._orbits = {n: to_gl(ephem.orbit_path(n, now, 160 if n in ("URANUS", "NEPTUNE") else 120)) for n in ORDER}
            trails = {}
            for n in ORDER:
                pts = [ephem.heliocentric(now - k * 86400 * 3)[n] for k in range(11)]
                trails[n] = to_gl(np.array(pts))
            self._trails = trails
            self._orbits_day = day
            self._static = None

    def _rects(self):
        cr = self.app.content_rect
        return pygame.Rect(cr.left, cr.top, cr.width - 206, cr.height), pygame.Rect(cr.right - 198, cr.top, 198, cr.height)

    # ------------------------------------------------------------ 3D
    def render_gl(self, gl) -> bool:  # pragma: no cover - OpenGL rendering
        if Globe is None or not self.app or not self._orbits:
            return False
        color = self.app.current_theme_color
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        rect, _ = self._rects()
        out = self.app.screen.get_size()
        t = time.monotonic()
        c = np.array([v / 255 for v in color])
        amber = np.array([v / 255 for v in kit.AMBER])
        ink = np.array([v / 255 for v in kit.INK])
        if getattr(self, "_static", None) is None or self._static_color != color:
            sb = LineBatch()
            for n in ORDER:
                sb.polyline(self._orbits[n], c * (0.55 if n == "EARTH" else 0.32))
                sb.polyline(self._trails[n], ink if n == "EARTH" else c * 0.9)
            for k in range(12):
                lo = math.radians(k * 30)
                p = np.array([math.cos(lo), 0.0, -math.sin(lo)])
                sb.seg(tuple(p * 5.8), tuple(p * (6.15 if k % 3 == 0 else 6.0)), c * 0.6)
            self._static = np.concatenate(sb.chunks).astype(np.float32)
            self._static_color = color
        b = LineBatch()
        b.chunks.append(self._static)
        b.count += len(self._static)
        # Sun: small wireframe sphere
        if getattr(self, "_sun_rings", None) is None:
            a = np.linspace(0, 2 * np.pi, 25)
            self._sun_rings = [np.stack([np.cos(a) * math.cos(la), np.full_like(a, math.sin(la)), np.sin(a) * math.cos(la)], 1) * 0.22
                               for la in (-0.6, 0.0, 0.6)]
        for ring in self._sun_rings:
            b.polyline(ring, amber)
        for k in range(4):
            lo = t * 0.2 + k * math.pi / 4
            la = np.linspace(-math.pi / 2, math.pi / 2, 13)
            b.polyline(np.stack([np.cos(la) * math.cos(lo), np.sin(la), np.cos(la) * math.sin(lo)], 1) * 0.22, amber * 0.7)
        # Voyager heading arrows, dashed
        for name, (lon, lat) in VOYAGERS.items():
            lo, la = math.radians(lon), math.radians(lat)
            d = np.array([math.cos(la) * math.cos(lo), math.sin(la), -math.cos(la) * math.sin(lo)])
            for k in range(8):
                s0 = 5.9 + k * 0.4 + (t * 0.3) % 0.4
                b.seg(tuple(d * s0), tuple(d * (s0 + 0.22)), amber * 0.8)
        target = np.zeros(3, np.float32)
        dist = 17.5
        eye = np.array([math.sin(self.yaw) * dist, 13.0, math.cos(self.yaw) * dist], np.float32)
        proj = perspective(36, out[0] / out[1], 0.5, 120)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / out[0] * 2 - 1
        shift[1, 3] = 1 - (rect.centery + 6) / out[1] * 2
        self.mvp = shift @ proj @ look_at(eye, target)
        gl.begin_scene(hi=True, line_width=2.0, clip=rect)
        self.globe.render(self.mvp, np.eye(4, dtype=np.float32), eye, b, draw_globe=False)
        return True

    def _screen(self, p):
        return project(self.mvp, np.asarray(p, np.float32), self.app.screen.get_size())

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app or not self.pos:
            return
        color = app.current_theme_color
        t = app.section_time
        scene, panel = self._rects()
        earth = np.array(self.pos["EARTH"])
        # planets as discs with labels that never sit on each other or on the Sun
        placed = []
        sun = self._screen(np.zeros(3, np.float32))
        if sun:
            placed.append(pygame.Rect(sun[0] - 14, sun[1] - 10, 28, 36))
        for i, n in enumerate(ORDER):
            sp = self._screen(self._gl_pos[n])
            if not sp or not scene.collidepoint(sp) or kit.ease(t, 0.3 + i * 0.07, 0.2) <= 0:
                continue
            col = kit.INK if n == "EARTH" else kit.AMBER if n in ("JUPITER", "SATURN") else color
            pygame.draw.circle(surface, col, sp, SIZE[n])
            if n == "SATURN":
                pygame.draw.ellipse(surface, col, (sp[0] - 8, sp[1] - 3, 16, 6), 1)
            w = kit.text_width(n, "xs")
            for dx, dy in ((7, -12), (7, 2), (-7 - w, -12), (-7 - w, 2)):
                rect = pygame.Rect(sp[0] + dx, sp[1] + dy, w, 12)
                if rect.collidelist(placed) < 0 and scene.contains(rect):
                    placed.append(rect.inflate(4, 2))
                    kit.text(surface, n, rect.topleft, col, "xs")
                    break
        if sun:
            kit.text(surface, "SUN", (sun[0], sun[1] + 12), kit.AMBER, "xs", "midtop")
        for name, (lon, lat) in VOYAGERS.items():
            lo, la = math.radians(lon), math.radians(lat)
            d = np.array([math.cos(la) * math.cos(lo), math.sin(la), -math.cos(la) * math.sin(lo)]) * 9.3
            sp = self._screen(d.astype(np.float32))
            if sp and scene.collidepoint(sp):
                kit.text(surface, f"{name} >", sp, kit.AMBER, "xs", "center")
        kit.text(surface, "DISTANCES LOG-SCALED // TRAILS 30 DAYS", (scene.left, scene.bottom - 12), kit.faint(color), "xs")

        body = kit.panel(surface, panel, "SOLAR SYSTEM", color, t, code=time.strftime("%Y-%m-%d"))
        kit.text(surface, "BODY", (body.left, body.top), kit.dim(color), "xs")
        kit.text(surface, "SUN", (body.left + 92, body.top), kit.dim(color), "xs", "topright")
        kit.text(surface, "EARTH", (body.right - 46, body.top), kit.dim(color), "xs", "topright")
        kit.text(surface, "LIGHT", (body.right, body.top), kit.dim(color), "xs", "topright")
        y = body.top + 14
        for i, n in enumerate(ORDER):
            if kit.ease(t, 0.2 + i * 0.06, 0.15) <= 0:
                break
            r_sun, r_e = self._dist[n]
            col = kit.INK if n == "EARTH" else color
            kit.text(surface, n[:7], (body.left, y), col, "s")
            kit.text(surface, f"{r_sun:.2f}", (body.left + 92, y + 2), color, "xs", "topright")
            if n != "EARTH":
                lt = r_e * AU_LIGHT_MIN
                light = f"{lt:.0f}M" if lt < 60 else f"{lt / 60:.1f}H"
                kit.text(surface, f"{r_e:.2f}", (body.right - 46, y + 2), kit.INK, "xs", "topright")
                kit.text(surface, light, (body.right, y + 2), kit.dim(color), "xs", "topright")
            y += 18
        y += 4
        kit.rule(surface, body.left, body.right, y, kit.faint(color))
        y += 8
        # closest planet to Earth today
        others = [(self._dist[n][1], n) for n in ORDER if n != "EARTH"]
        d, n = min(others)
        y = kit.kv(surface, body.left, y, body.width, "CLOSEST", n, color, kit.AMBER, "s")
        y = kit.kv(surface, body.left, y, body.width, "AT", f"{d:.2f} AU", color, size="s")
        mars = self._dist["MARS"][1]
        y = kit.kv(surface, body.left, y, body.width, "MARS SIGNAL", f"{mars * AU_LIGHT_MIN:.1f} MIN", color, size="s")
        y = kit.kv(surface, body.left, y, body.width, "SUNLIGHT AGE", f"{self._dist['EARTH'][0] * AU_LIGHT_MIN:.1f} MIN", color, size="s")
        df, nf = max(others)
        y = kit.kv(surface, body.left, y, body.width, "FARTHEST", f"{nf} {df:.0f} AU", color, size="s")
        kit.text(surface, "UNITS AU // LIGHT ONE-WAY", (body.left, body.bottom - 12), kit.faint(color), "xs")
        app.status_line = f"CLOSEST PLANET {n} {d:.2f} AU"
