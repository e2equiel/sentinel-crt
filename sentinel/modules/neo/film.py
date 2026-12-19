"""Deep space screen, OpenGL edition: the closest NEO of the week flying past Earth.

Distances use a log scale so Earth, the Moon's orbit and a flyby millions of
kilometres away all fit in one view:  r = 1 + K * log10(d / R_earth).
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import List, Optional

import numpy as np
import pygame

from sentinel.gl.gfx import look_at, perspective
from sentinel.gl.globe import Globe, LineBatch, project, rot_y
from sentinel.ui import kit

R_EARTH_KM = 6371.0
MOON_KM = 384400.0
K = 1.05

REFERENCES = [(12, "A CITY BUS"), (30, "A BLUE WHALE"), (70, "A JUMBO JET"), (110, "A FOOTBALL PITCH"),
              (330, "THE EIFFEL TOWER"), (830, "THE BURJ KHALIFA"), (1e9, "A MOUNTAIN")]


def r_vis(d_km: float) -> float:
    return 1.0 + K * math.log10(max(d_km, R_EARTH_KM) / R_EARTH_KM)


_RINGS: dict = {}


def _ring(n: int) -> np.ndarray:
    """Closed unit circle in the XZ plane, (n + 1, 3)."""
    r = _RINGS.get(n)
    if r is None:
        a = np.linspace(0, 2 * math.pi, n + 1)
        r = _RINGS[n] = np.stack([np.cos(a), np.zeros_like(a), np.sin(a)], 1).astype(np.float32)
    return r


def _countdown(epoch_ms) -> str:
    if not epoch_ms:
        return "--"
    s = epoch_ms / 1000 - time.time()
    sign = "T-" if s >= 0 else "T+"
    s = abs(s)
    return f"{sign}{int(s // 86400)}D {int(s % 86400 // 3600):02d}H {int(s % 3600 // 60):02d}M"


def _size_ref(d_m: float) -> str:
    if d_m < REFERENCES[0][0]:
        return f"SMALLER THAN {REFERENCES[0][1]}"
    size, name = max((r for r in REFERENCES if r[0] <= d_m), key=lambda r: r[0])
    return f"~{d_m / size:.1f}x {name}"


class NeoView:
    def __init__(self):
        self.globe: Optional[Globe] = None
        self.yaw = 0.5
        self._t = 0.0
        self.mvp = np.eye(4, dtype=np.float32)
        self.labels = []

    def update(self, dt: float):
        # Sway instead of orbiting: from this arc the flyby always shows to the
        # side of Earth, so the closest-approach point and its labels never sit
        # in front of the globe.
        self._t += dt
        self.yaw = 0.5 + 0.3 * math.sin(self._t * 0.09)

    def render_gl(self, gl, neo: Optional[dict], color, rect: pygame.Rect, out_size, clip=None,
                  upcoming: Optional[List[dict]] = None) -> bool:
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        c = [v / 255 for v in color]
        amber = [v / 255 for v in kit.AMBER]
        ink = [v / 255 for v in kit.INK]
        t = time.monotonic()
        b = LineBatch()

        # Moon orbit (dashed) and the Moon itself.
        rm = r_vis(MOON_KM)
        ring = _ring(96)
        # dashed: keep every other segment of the closed polyline
        dashed = np.stack([ring[:-1], ring[1:]], 1)[::2].reshape(-1, 3) * rm
        b._add(dashed, [v * 0.5 for v in c])
        ma = t * 0.05
        moon = (rm * math.cos(ma), 0.0, rm * math.sin(ma))
        m = _ring(8)[:, [0, 2, 1]] * 0.12 + moon  # small vertical circle
        b.polyline(m, c)

        # Range rings in the ecliptic-ish plane: 10 LD and 100 LD.
        for ld, k in ((10, 0.22), (100, 0.14)):
            b.polyline(_ring(128) * r_vis(MOON_KM * ld), [v * k for v in c])

        # Labels in priority order: render_hud skips any that would overlap one drawn before it.
        self.labels = [("EARTH", (0.0, -1.45, 0.0), color), ("MOON", (moon[0], 0.35, moon[2]), color)]
        a_eye = math.atan2(math.cos(self.yaw), math.sin(self.yaw)) + 0.55  # ring side facing the camera
        ring_labels = []
        for ld, name in ((1, "1 LD"), (10, "10 LD"), (100, "100 LD")):
            r = r_vis(MOON_KM * ld) + 0.12
            ring_labels.append((name, (r * math.cos(a_eye), 0.0, r * math.sin(a_eye)), kit.dim(color)))

        # The rest of the week's flybys as faint markers at their own miss distance,
        # spread round the plane by the golden angle. Built once per data refresh.
        others = (upcoming or [])[1:40]
        key = tuple(round(float(o.get("miss_distance_km") or 0)) for o in others)
        if key != getattr(self, "_marks_key", None):
            pts = []
            for i, km in enumerate(key):
                if km <= 0:
                    continue
                r, a = r_vis(km), i * 2.39996 + 0.7
                x, z, k = r * math.cos(a), r * math.sin(a), 0.06
                pts += [(x - k, 0, z), (x + k, 0, z), (x, 0, z - k), (x, 0, z + k)]
            self._marks = np.asarray(pts, np.float32).reshape(-1, 3)
            self._marks_key = key
        if len(self._marks):
            b._add(self._marks, [v * 0.6 for v in amber])
        if neo:
            d = r_vis(float(neo.get("miss_distance_km") or MOON_KM * 20))
            # Flyby path: a straight line tilted out of the plane, passing at distance d.
            tilt = math.radians(28)
            ca = np.array([d, 0.0, 0.0])
            direction = np.array([0.0, math.sin(tilt), math.cos(tilt)])
            span = 5.2
            p0, p1 = ca - direction * span, ca + direction * span
            b.seg(tuple(p0), tuple(p1), [v * 0.55 for v in amber])
            # the asteroid travels along the path on a loop, leaving a short trail
            phase = (t * 0.08) % 1.0
            pos = p0 + (p1 - p0) * phase
            for j in range(1, 8):
                q = p0 + (p1 - p0) * max(phase - j * 0.006, 0)
                b.seg(tuple(q), tuple(p0 + (p1 - p0) * max(phase - (j - 1) * 0.006, 0)), [v * (1 - j / 8) for v in amber])
            s = 0.14
            for axis in ((s, 0, 0), (0, s, 0), (0, 0, s)):
                b.seg(tuple(pos - axis), tuple(pos + axis), ink)
            # closest-approach marker and the miss-distance line
            f = np.linspace(0, 1, 21)[:, None] * ca
            b._add(np.stack([f[:-1], f[1:]], 1)[::2].reshape(-1, 3), [v * 0.7 for v in amber])
            b.seg(tuple(ca + (0, 0.25, 0)), tuple(ca - (0, 0.25, 0)), amber)
            self.labels = [(str(neo.get("name", "")).strip("() ").upper(), tuple(pos + (0.25, 0.3, 0)), kit.INK),
                           (f"CLOSEST {neo.get('miss_distance_ld', 0):.1f} LD", tuple(ca + (0, 0.7, 0)), kit.AMBER)] \
                + self.labels
        self.labels += ring_labels

        fov = 34
        target = np.array([0.8, 0.5, 0.0], np.float32)
        dist = 19.5
        eye = np.array([target[0] + math.sin(self.yaw) * dist, 8.0, math.cos(self.yaw) * dist], np.float32)
        proj = perspective(fov, out_size[0] / out_size[1], 0.5, 100)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / out_size[0] * 2 - 1
        shift[1, 3] = 1 - rect.centery / out_size[1] * 2
        self.mvp = shift @ proj @ look_at(eye, target)
        gl.begin_scene(hi=True, line_width=2.0, clip=clip or rect)
        model = rot_y(t * 0.15)  # Earth spins; overlays are in world space, so draw them separately
        self.globe.render(self.mvp, model, eye, None, tint=color)
        self.globe.render(self.mvp, np.eye(4, dtype=np.float32), eye, b, draw_globe=False)
        return True

    def render_hud(self, surface: pygame.Surface, neo: Optional[dict], upcoming: List[dict], app):
        color = app.current_theme_color
        t = app.section_time
        cr = app.content_rect
        size = surface.get_size()
        taken: list = []
        for text, p, col in self.labels:
            sp = project(self.mvp, p, size)
            if not sp or not cr.collidepoint(sp):
                continue
            box = pygame.Rect(0, 0, kit.text_width(text, "xs") + 6, 16)
            box.center = sp
            if box.collidelist(taken) >= 0:
                continue
            taken.append(box)
            kit.text(surface, text, sp, col, "xs", "center")

        panel = pygame.Rect(cr.right - 214, cr.top, 214, cr.height)
        body = kit.panel(surface, panel, "TARGET", color, t, code="NEO // 7 DAY WINDOW")
        if not neo:
            kit.text(surface, kit.typed("ACQUIRING NASA NEOWS...", t, 0.4), body.topleft, color, "s")
            return
        name = str(neo.get("name", "")).strip("() ").upper()
        kit.text(surface, kit.typed(name, t, 0.3, 40), (body.left, body.top), kit.INK, "l")
        y = body.top + 34
        hazard = bool(neo.get("is_hazardous"))
        tag = pygame.Rect(body.left, y, body.width, 20)
        if hazard:
            if kit.blink(t, 1.5):
                surface.fill(kit.RED, tag)
                kit.text(surface, "POTENTIALLY HAZARDOUS", tag.center, (0, 0, 0), "s", "center")
            else:
                pygame.draw.rect(surface, kit.RED, tag, 2)
                kit.text(surface, "POTENTIALLY HAZARDOUS", tag.center, kit.RED, "s", "center")
        else:
            pygame.draw.rect(surface, kit.dim(color), tag, 2)
            kit.text(surface, "NO IMPACT RISK", tag.center, kit.dim(color), "s", "center")
        y += 28
        w = body.width
        kmh = float(neo.get("velocity_kmh") or 0)
        rows = [
            ("DIAMETER", f"{neo.get('diameter_min_m', 0)}-{neo.get('diameter_m', 0)} M"),
            ("VELOCITY", f"{kmh / 3600:.1f} KM/S"),
            ("MISS DIST", f"{neo.get('miss_distance_ld', 0):.1f} LD"),
            ("", f"{int(neo.get('miss_distance_km', 0)):,} KM".replace(",", " ")),
            ("APPROACH", str(neo.get("approach_date", ""))[5:].upper()),
        ]
        for i, (k, v) in enumerate(rows):
            if kit.ease(t, 0.5 + i * 0.08, 0.2) <= 0:
                break
            y = kit.kv(surface, body.left, y, w, k, v, color, size="m") if k else \
                (kit.text(surface, v, (body.right, y - 2), kit.dim(color), "s", "topright").bottom + 2)
        y += 6
        kit.text(surface, "TIME TO CLOSEST APPROACH", (body.left, y), kit.dim(color), "xs")
        kit.text(surface, _countdown(neo.get("approach_epoch_ms")), (body.left, y + 12), kit.AMBER, "l")
        y += 46
        kit.text(surface, "SIZE", (body.left, y), kit.dim(color), "xs")
        kit.text(surface, _size_ref(float(neo.get("diameter_m") or 0)), (body.left, y + 12), color, "s")

        # Upcoming list, bottom-left
        lst = pygame.Rect(cr.left, cr.bottom - 112, 250, 112)
        inner = kit.panel(surface, lst, "NEXT FLYBYS", color, t, code=f"{len(upcoming):02d} OBJ", delay=0.6)
        rows = [(str(n.get("name", "")).strip("() ").upper()[:14], f"{n.get('miss_distance_ld', 0):5.1f} LD")
                for n in upcoming[:4]]
        kit.list_rows(surface, inner, rows, color, t, selected=0, row_h=18, delay=0.8)
        kit.text(surface, "LOG SCALE // 1 LD = 384 400 KM", (cr.left, cr.top + 2), kit.faint(color), "xs")
        app.status_line = f"{len(upcoming)} NEAR-EARTH OBJECTS THIS WEEK // SOURCE NASA NEOWS"
