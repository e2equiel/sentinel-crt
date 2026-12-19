"""Wireframe Earth for globe-style screens (EONET, deep space, orbital).

Everything is drawn as lines: graticule, Natural Earth coastlines (public
domain), plus per-frame overlays (markers, rings, tracks, arcs) supplied by
the screen. Lines on the far hemisphere are drawn dim instead of hidden, the
classic "hidden line" vector-display look.

Model space: unit sphere, +y = north pole, longitude 0 faces +z.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable, Sequence, Tuple

import moderngl
import numpy as np

from .gfx import gl_mat, program

GEO = Path(__file__).resolve().parents[1] / "assets" / "geo" / "coast110.npz"

VS = """
uniform mat4 mvp;
uniform mat4 model;
uniform vec3 eye;          // camera position in world space
uniform float back_dim;    // brightness of the far hemisphere
uniform vec3 tint;         // static geometry stores intensity; tint gives it the theme colour
uniform float use_tint;
in vec3 in_pos;
in vec4 in_col;
out vec4 v_col;
void main() {
    vec4 w = model * vec4(in_pos, 1.0);
    gl_Position = mvp * w;
    float r = length(w.xyz);
    float facing = 1.0;
    if (r > 0.5 && r < 1.2) {           // only lines on (or near) the surface get the hidden-line dim
        vec3 n = w.xyz / r;
        facing = dot(n, normalize(eye - w.xyz)) > -0.02 ? 1.0 : back_dim;
    }
    vec3 c = mix(in_col.rgb, in_col.r * tint, use_tint);
    v_col = vec4(c * facing, in_col.a);
}
"""

FS = """
in vec4 v_col;
out vec4 frag;
void main() { frag = v_col; }
"""


def xyz(lat: float, lon: float, r: float = 1.0) -> Tuple[float, float, float]:
    la, lo = math.radians(lat), math.radians(lon)
    return (r * math.cos(la) * math.sin(lo), r * math.sin(la), r * math.cos(la) * math.cos(lo))


def xyz_array(lat: np.ndarray, lon: np.ndarray, r: float = 1.0) -> np.ndarray:
    la, lo = np.radians(lat), np.radians(lon)
    return np.stack([r * np.cos(la) * np.sin(lo), r * np.sin(la), r * np.cos(la) * np.cos(lo)], -1)


def rot_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    m = np.eye(4, dtype=np.float32)
    m[0, 0], m[0, 2], m[2, 0], m[2, 2] = c, s, -s, c
    return m


def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    m = np.eye(4, dtype=np.float32)
    m[1, 1], m[1, 2], m[2, 1], m[2, 2] = c, -s, s, c
    return m


def facing_rotation(lat: float, lon: float) -> np.ndarray:
    """Model rotation that brings (lat, lon) to face the +z camera."""
    return rot_x(math.radians(lat)) @ rot_y(math.radians(-lon))


_UNIT_CIRCLES: dict = {}


def _unit_circle(n: int):
    c = _UNIT_CIRCLES.get(n)
    if c is None:
        t = np.linspace(0, 2 * math.pi, n, endpoint=False)
        c = _UNIT_CIRCLES[n] = (np.cos(t)[:, None], np.sin(t)[:, None])
    return c


class LineBatch:
    """Per-frame list of coloured segments uploaded to one dynamic buffer.

    Chunks are numpy arrays of shape (k, 7): xyz + rgba per vertex.
    """

    def __init__(self):
        self.chunks: list = []
        self.count = 0

    @property
    def v(self):  # truthiness / len() compatibility
        return self.count

    def _add(self, pts: np.ndarray, col, alpha=1.0):
        c = np.empty((len(pts), 7), np.float32)
        c[:, :3] = pts
        c[:, 3:6] = col[:3]
        c[:, 6] = alpha
        self.chunks.append(c)
        self.count += len(pts)

    def seg(self, a, b, col, alpha=1.0):
        self._add(np.array([a, b], np.float32), col, alpha)

    def polyline(self, pts, col, closed=False):
        p = np.asarray(pts, np.float32)
        if len(p) < 2:
            return
        if closed:
            p = np.vstack([p, p[:1]])
        self._add(np.stack([p[:-1], p[1:]], 1).reshape(-1, 3), col)

    def surface_circle(self, lat, lon, radius_deg, col, r=1.004, n=32):
        """Small circle on the sphere around (lat, lon)."""
        c = np.array(xyz(lat, lon))
        up = np.array([0.0, 1.0, 0.0]) if abs(lat) < 80 else np.array([1.0, 0.0, 0.0])
        e1 = np.cross(up, c)
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(c, e1)
        a = math.radians(radius_deg)
        cos_t, sin_t = _unit_circle(n)
        pts = (c * math.cos(a) + (e1 * cos_t + e2 * sin_t) * math.sin(a)) * r
        self.polyline(pts, col, closed=True)

    def great_arc(self, lat0, lon0, lat1, lon1, col, lift=0.0, n=48):
        a, b = np.array(xyz(lat0, lon0)), np.array(xyz(lat1, lon1))
        omega = math.acos(max(-1.0, min(1.0, float(a @ b))))
        if omega < 1e-6:
            return
        t = np.linspace(0, 1, n + 1)[:, None]
        p = (np.sin((1 - t) * omega) * a + np.sin(t * omega) * b) / math.sin(omega)
        p *= (1.002 + lift * np.sin(math.pi * t))
        self.polyline(p, col)

    def array(self) -> np.ndarray:
        return np.concatenate(self.chunks) if self.chunks else np.zeros((0, 7), np.float32)


class Globe:
    def __init__(self, ctx: moderngl.Context, color, graticule_deg: int = 30):
        self.ctx = ctx
        self.prog = program(ctx, VS, FS)
        col = np.ones(3, np.float32)  # intensity only; tinted at draw time
        self.color = color
        verts = []

        def add(points: np.ndarray, k: float):
            seg = np.stack([points[:-1], points[1:]], 1).reshape(-1, 3)
            c = np.tile(np.append(col * k, 1.0), (len(seg), 1))
            verts.append(np.hstack([seg, c]).astype(np.float32))

        steps = np.arange(-180, 181, 4.0)
        for lat in range(-60, 61, graticule_deg):
            add(xyz_array(np.full_like(steps, lat), steps, 1.0), 0.35 if lat else 0.55)
        lats = np.arange(-88, 89, 4.0)
        for lon in range(-180, 180, graticule_deg):
            add(xyz_array(lats, np.full_like(lats, lon), 1.0), 0.35)

        coast = np.load(GEO)["seg"]  # (k, 2, [lon, lat])
        p = xyz_array(coast[..., 1], coast[..., 0], 1.003).reshape(-1, 3)
        c = np.tile(np.append(col, 1.0), (len(p), 1))
        verts.append(np.hstack([p, c]).astype(np.float32))

        data = np.concatenate(verts)
        self.static_count = len(data)
        self.static_vao = ctx.vertex_array(self.prog, [(ctx.buffer(data.tobytes()), "3f 4f", "in_pos", "in_col")])
        self.dyn_buf = ctx.buffer(reserve=256 * 1024, dynamic=True)
        self.dyn_vao = ctx.vertex_array(self.prog, [(self.dyn_buf, "3f 4f", "in_pos", "in_col")])

    def render(self, mvp: np.ndarray, model: np.ndarray, eye, overlay: LineBatch | None = None,
               back_dim: float = 0.18, draw_globe: bool = True, tint=None):
        ctx = self.ctx
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.BLEND)
        self.prog["mvp"].write(gl_mat(mvp))
        self.prog["model"].write(gl_mat(model))
        self.prog["eye"].value = tuple(float(v) for v in eye)
        self.prog["back_dim"].value = back_dim
        self.prog["tint"].value = tuple(c / 255 for c in (tint or self.color))
        if draw_globe:
            self.prog["use_tint"].value = 1.0
            self.static_vao.render(moderngl.LINES, vertices=self.static_count)
        self.prog["use_tint"].value = 0.0
        if overlay is not None and overlay.v:
            data = overlay.array().tobytes()
            # Orphan every frame: writing into a buffer the GPU may still be
            # reading from forces a pipeline stall on V3D.
            self.dyn_buf.orphan(max(len(data), self.dyn_buf.size))
            self.dyn_buf.write(data)
            self.dyn_vao.render(moderngl.LINES, vertices=overlay.count)


def project(mvp: np.ndarray, p, size) -> Tuple[int, int] | None:
    v = mvp @ np.array([p[0], p[1], p[2], 1.0], np.float32)
    if v[3] <= 0:
        return None
    return int((v[0] / v[3] * 0.5 + 0.5) * size[0]), int((0.5 - v[1] / v[3] * 0.5) * size[1])


def camera_distance(radius_px: float, view_h_px: float, fov_deg: float) -> float:
    """Eye distance at which a unit sphere appears ``radius_px`` tall on screen."""
    return (view_h_px / 2) / (radius_px * math.tan(math.radians(fov_deg) / 2))
