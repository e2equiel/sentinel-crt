"""3D airspace scene: contour terrain, home marker, range rings and aircraft.

Style reference: airspace-3d-card (MIT, github.com/Eastyuk/airspace-3d-card).
World units are metres: x = east, y = up (scaled by the vertical exaggeration),
z = south (so -z points north).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import moderngl
import numpy as np

from .gfx import gl_mat, program
from .terrain import DEM, contour_segments, nice_interval

FT = 0.3048
KT = 0.514444

LINE_VS = """
uniform mat4 mvp;
uniform vec3 eye;
uniform float fog_near;
uniform float fog_far;
in vec3 in_pos;
in vec4 in_col;
out vec4 v_col;
void main() {
    gl_Position = mvp * vec4(in_pos, 1.0);
    float d = distance(in_pos, eye);
    float fog = clamp((d - fog_near) / (fog_far - fog_near), 0.0, 1.0);
    v_col = vec4(in_col.rgb * (1.0 - 0.85 * fog), in_col.a);
}
"""

LINE_FS = """
in vec4 v_col;
out vec4 frag;
void main() { frag = v_col; }
"""


def _rgb(c, k=1.0):
    return [c[0] / 255 * k, c[1] / 255 * k, c[2] / 255 * k]


@dataclass
class Aircraft:
    callsign: str
    east: float          # metres from home
    north: float
    alt_ft: float
    track_deg: float
    gs_kt: float
    vs_fpm: float = 0.0
    trail: list = field(default_factory=list)

    def step(self, dt: float):
        v = self.gs_kt * KT
        a = math.radians(self.track_deg)
        self.east += math.sin(a) * v * dt
        self.north += math.cos(a) * v * dt
        self.alt_ft += self.vs_fpm / 60.0 * dt


ROSE_RADIUS_M = 3000.0


class AirspaceScene:
    def __init__(self, ctx: moderngl.Context, dem: DEM, theme: dict, exaggeration: float | None = None):
        self.ctx = ctx
        self.dem = dem
        self.green = theme.get("default", (0, 255, 65))
        self.amber = theme.get("warning", (255, 165, 0))

        lo, hi = np.percentile(dem.elev, [1, 99])
        relief = float(hi - lo)
        width = 2 * dem.half_m
        auto = min(max(round(0.06 * width / max(relief, 1.0) * 2) / 2, 1.0), 10.0)
        self.exag = exaggeration or auto
        self.max_elev = float(dem.elev.max())
        self.home_elev = dem.height_at(0.0, 0.0)
        self.band_m = self.max_elev + 300.0  # aircraft below this get the stretch

        self.prog = program(ctx, LINE_VS, LINE_FS)
        self._build_static(nice_interval(relief, max_lines=14))
        self.dyn_buf = ctx.buffer(reserve=64 * 1024, dynamic=True)
        self.dyn_vao = ctx.vertex_array(self.prog, [(self.dyn_buf, "3f 4f", "in_pos", "in_col")])
        self.dyn_count = 0

    # ---- geometry -------------------------------------------------------
    def y_of(self, elev_m: float) -> float:
        return elev_m * self.exag

    def y_air(self, alt_m: float) -> float:
        if alt_m <= self.band_m:
            return alt_m * self.exag
        return self.band_m * self.exag + (alt_m - self.band_m)

    def _build_static(self, interval_m: float):
        segs, levels, is_idx = contour_segments(self.dem, interval_m, index_every=5)
        self.contour_interval = interval_m
        k = len(segs)
        pos = np.empty((k, 2, 3), np.float32)
        pos[:, :, 0] = segs[:, :, 0]
        pos[:, :, 1] = (levels * self.exag)[:, None]
        pos[:, :, 2] = -segs[:, :, 1]
        # Depth-ish shading by elevation: low land darker, ridges brighter.
        lo, hi = float(levels.min()), float(levels.max())
        t = (levels - lo) / max(hi - lo, 1.0)
        base = np.array(_rgb(self.green), np.float32)
        bright = np.where(is_idx, 0.95, 0.34 + 0.3 * t).astype(np.float32)
        col = np.empty((k, 2, 4), np.float32)
        col[:, :, :3] = (base[None, :] * bright[:, None])[:, None, :]
        col[:, :, 3] = 1.0
        verts = [np.concatenate([pos, col], axis=2).reshape(-1, 7)]

        # Range rings at home elevation.
        rings = []
        dim = _rgb(self.green, 0.5)
        hy = self.y_of(self.home_elev) + 2
        for r_km in (5, 10, 15, 20):
            r = r_km * 1000.0
            if r > self.dem.half_m * 1.05:
                continue
            n = 96
            for i in range(n):
                a0, a1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
                rings.append([math.sin(a0) * r, hy, -math.cos(a0) * r, *dim, 1.0])
                rings.append([math.sin(a1) * r, hy, -math.cos(a1) * r, *dim, 1.0])
        # Compass rose around home: ring, a tick every 10 deg, longer ones on the
        # eight winds, cardinals across the ring and a pointer outside for north.
        R = ROSE_RADIUS_M
        ring_c, tick_c, card_c = _rgb(self.green, 0.85), _rgb(self.green, 0.6), _rgb((230, 255, 235))

        def line(a, b, c):
            rings.append([*a, *c, 1.0])
            rings.append([*b, *c, 1.0])

        def at(deg, r):
            a = math.radians(deg)
            return (math.sin(a) * r, hy, -math.cos(a) * r)

        for i in range(72):
            line(at(i * 5, R), at((i + 1) * 5, R), ring_c)
        for deg in range(0, 360, 10):
            if deg % 90 == 0:
                line(at(deg, R * 1.0), at(deg, R * 0.62), card_c)
            else:
                line(at(deg, R), at(deg, R * 0.92), tick_c)
        for d in (45, 135, 225, 315):  # the intercardinals fall between the 10 deg ticks
            line(at(d, R), at(d, R * 0.8), ring_c)
        for sgn in (-1, 1):  # north arrowhead outside the ring
            line(at(0, R * 1.22), at(sgn * 5, R * 1.04), card_c)
        line(at(-5, R * 1.04), at(5, R * 1.04), card_c)
        for i in range(48):  # faint inner ring
            line(at(i * 7.5, R * 0.62), at((i + 1) * 7.5, R * 0.62), tick_c)

        # Home marker: mast + cross.
        home_c = _rgb((230, 255, 235))
        top = hy + 220 * self.exag / 10 + 150
        for a, b in (((0, hy, 0), (0, top, 0)), ((-400, hy, 0), (400, hy, 0)), ((0, hy, -400), (0, hy, 400))):
            rings.append([*a, *home_c, 1.0])
            rings.append([*b, *home_c, 1.0])
        verts.append(np.asarray(rings, np.float32))
        data = np.concatenate(verts).astype(np.float32)
        self.static_count = len(data)
        self.static_buf = self.ctx.buffer(data.tobytes())
        self.static_vao = self.ctx.vertex_array(self.prog, [(self.static_buf, "3f 4f", "in_pos", "in_col")])

    def aircraft_world(self, ac: Aircraft) -> np.ndarray:
        return np.array([ac.east, self.y_air(ac.alt_ft * FT), -ac.north], np.float32)

    def update_aircraft(self, aircraft: list[Aircraft], selected: str | None = None):
        out = []
        amber = _rgb(self.amber)
        white = [1.0, 1.0, 1.0]

        def seg(a, b, c, alpha=1.0):
            out.append([*a, *c, alpha])
            out.append([*b, *c, alpha])

        for ac in aircraft:
            c = white if ac.callsign == selected else amber
            p = self.aircraft_world(ac)
            ground = self.y_of(self.dem.height_at(ac.east, ac.north))
            # drop line
            seg(p, (p[0], ground, p[2]), [x * 0.35 for x in c])
            # one-minute leader
            a = math.radians(ac.track_deg)
            d = ac.gs_kt * KT * 60
            seg(p, (p[0] + math.sin(a) * d, p[1], p[2] - math.cos(a) * d), [x * 0.6 for x in c])
            # chevron symbol
            s = 1100.0
            nose = (p[0] + math.sin(a) * s, p[1], p[2] - math.cos(a) * s)
            for side in (-1, 1):
                b = a + math.pi + side * 0.5
                seg(nose, (p[0] + math.sin(b) * s * 0.6, p[1], p[2] - math.cos(b) * s * 0.6), c)
            # trail
            pts = ac.trail[-30:]
            for i in range(1, len(pts)):
                seg(pts[i - 1], pts[i], [x * 0.3 for x in c])
        data = np.asarray(out, np.float32) if out else np.zeros((0, 7), np.float32)
        raw = data.tobytes()
        # Orphan every frame to avoid stalling on a buffer the GPU still reads.
        self.dyn_buf.orphan(max(len(raw), self.dyn_buf.size))
        if raw:
            self.dyn_buf.write(raw)
        self.dyn_count = len(data)

    # ---- draw -----------------------------------------------------------
    def render(self, mvp: np.ndarray, eye: np.ndarray, fog_range: tuple[float, float]):
        ctx = self.ctx
        ctx.enable(moderngl.DEPTH_TEST)
        self.prog["mvp"].write(gl_mat(mvp))
        self.prog["eye"].value = tuple(float(v) for v in eye)
        self.prog["fog_near"].value, self.prog["fog_far"].value = fog_range
        self.static_vao.render(moderngl.LINES, vertices=self.static_count)
        if self.dyn_count:
            self.dyn_vao.render(moderngl.LINES, vertices=self.dyn_count)
