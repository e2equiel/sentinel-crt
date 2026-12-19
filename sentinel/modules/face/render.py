"""OpenGL drawing for the face: flat textured pieces stacked in depth.

Each piece is a small grid mesh so a mouth can bend into a smile or a frown.
The atlas is luminance + alpha; the shader grades it to the theme colour like
the camera feed. The eyes look around by sliding the picture inside their
own cut-out, so the outline stays put while the iris moves.
"""

from __future__ import annotations

import math
from typing import Dict, Optional

import moderngl
import numpy as np
import pygame

from sentinel.gl.gfx import gl_mat, look_at, perspective

from .rig import ATLAS, Piece

VS = """
in vec2 in_p;                // -0.5..0.5 across the piece
uniform mat4 mvp;
uniform vec3 center;
uniform vec2 size;
uniform float curve;         // + bends the ends up (smile), - down
uniform float tilt;          // rotation in the face plane, radians
uniform vec4 uvr;            // u0 v0 u1 v1
out vec2 uv;
out vec2 lp;
void main() {
    vec2 p = in_p * size;
    p.y += curve * size.y * 0.55 * (4.0 * in_p.x * in_p.x - 0.35);
    float c = cos(tilt), s = sin(tilt);
    p = vec2(c * p.x - s * p.y, s * p.x + c * p.y);
    uv = vec2(mix(uvr.x, uvr.z, in_p.x + 0.5), mix(uvr.y, uvr.w, 0.5 - in_p.y));
    lp = in_p;
    gl_Position = mvp * vec4(center + vec3(p, 0.0), 1.0);
}
"""

FS = """
uniform sampler2D tex;
uniform vec4 uvr;
uniform vec2 gaze;           // shift of the picture inside the cut-out, in uv
uniform vec3 tint;
uniform float bright;
uniform float alpha;
uniform float tear;          // 0..1 horizontal slice displacement
uniform float seed;
in vec2 uv;
in vec2 lp;
out vec4 frag;
float hash(float n) { return fract(sin(n) * 43758.5453); }
void main() {
    vec2 u = uv;
    if (tear > 0.0) {
        float band = floor((lp.y + 0.5) * 9.0);
        float h = hash(band * 7.13 + seed);
        if (h > 0.55) u.x += (h - 0.55) * tear * (uvr.z - uvr.x) * 0.6;
    }
    float a = texture(tex, uv).g;
    vec2 uc = clamp(u + gaze, uvr.xy, uvr.zw);
    float l = texture(tex, uc).r;
    l = smoothstep(0.03, 1.0, l);
    l = pow(l, 1.15);
    frag = vec4(tint * l * bright, a * alpha);
}
"""

# Layout in head units (eye line at y = 0, eyes 0.5 apart).
LAYOUT = {
    "ghost": dict(c=(0.06, -0.24, -0.16), s=(1.38, 1.73)),
    "base": dict(c=(0.0, -0.225, 0.0), s=(1.35, 1.7)),
    "nose": dict(c=(0.0, -0.26, 0.17), s=(0.28, 0.36)),
    "mouth": dict(c=(0.0, -0.6, 0.09), s=(0.46, 0.27)),
    "eye_l": dict(c=(-0.25, 0.0, 0.08), s=(0.34, 0.19)),
    "eye_r": dict(c=(0.25, 0.0, 0.08), s=(0.34, 0.19)),
    "brow_l": dict(c=(-0.26, 0.17, 0.12), s=(0.4, 0.165)),
    "brow_r": dict(c=(0.26, 0.17, 0.12), s=(0.4, 0.165)),
}


def _rot(yaw, pitch, roll):
    cy, sy, cp, sp, cr, sr = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch), math.cos(roll), math.sin(roll)
    ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], np.float32)
    rx = np.array([[1, 0, 0, 0], [0, cp, -sp, 0], [0, sp, cp, 0], [0, 0, 0, 1]], np.float32)
    rz = np.array([[cr, -sr, 0, 0], [sr, cr, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], np.float32)
    return ry @ rx @ rz


class FaceRenderer:
    def __init__(self, gl):
        ctx = gl.ctx
        self.ctx = ctx
        self.prog = gl.program(VS, FS)
        img = pygame.image.load(str(ATLAS / "face_atlas.png"))
        w, h = img.get_size()
        rgba = np.frombuffer(pygame.image.tobytes(img, "RGBA"), np.uint8).reshape(h, w, 4)
        la = np.ascontiguousarray(rgba[:, :, (0, 3)])
        self.tex = ctx.texture((w, h), 2, la.tobytes(), alignment=1)
        self.tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        nx, ny = 9, 5
        xs, ys = np.linspace(-0.5, 0.5, nx), np.linspace(-0.5, 0.5, ny)
        verts = np.array([(x, y) for y in ys for x in xs], np.float32)
        idx = []
        for j in range(ny - 1):
            for i in range(nx - 1):
                a = j * nx + i
                idx += [a, a + 1, a + nx, a + 1, a + nx + 1, a + nx]
        self.vbo = ctx.buffer(verts.tobytes())
        self.ibo = ctx.buffer(np.array(idx, np.int32).tobytes())
        self.vao = ctx.vertex_array(self.prog, [(self.vbo, "2f", "in_p")], self.ibo)
        self.mvp = np.eye(4, dtype=np.float32)
        self.model = np.eye(4, dtype=np.float32)

    def draw(self, gl, rect, out_size, color, pose: dict, parts: Dict[str, Piece], ghost: Optional[Piece],
             jitter: Dict[str, tuple], tear: float, seed: float) -> None:
        """pose: yaw, pitch, roll, gaze (gx, gy), blink_l/r (0 open..1 shut), expr dict, mouth (open, wide)."""
        W, H = out_size
        proj = perspective(30, W / H, 0.5, 20)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / W * 2 - 1
        shift[1, 3] = 1 - rect.centery / H * 2
        view = look_at(np.array([0, 0, 4.4], np.float32), np.array([0, -0.2, 0], np.float32))
        self.model = _rot(pose["yaw"], pose["pitch"], pose["roll"])
        self.mvp = shift @ proj @ view @ self.model

        gl.begin_scene(hi=True, clip=rect)
        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        self.tex.use(0)
        pr = self.prog
        pr["tex"] = 0
        pr["mvp"].write(gl_mat(self.mvp))
        pr["tint"].value = tuple(c / 255 for c in color)
        pr["seed"].value = seed
        e = pose["expr"]
        m_open, m_wide = pose["mouth"]
        m_open = max(m_open, e["open"])

        def piece(name, p: Piece, c, s, curve=0.0, tilt=0.0, gaze=(0.0, 0.0), alpha=1.0, bright=1.0, t=0.0):
            j = jitter.get(name, (0.0, 0.0, 0.0))
            pr["center"].value = (c[0] + j[0], c[1] + j[1], c[2])
            pr["size"].value = s
            pr["curve"].value = curve
            pr["tilt"].value = tilt + j[2]
            pr["uvr"].value = p.uv
            pr["gaze"].value = gaze
            pr["alpha"].value = alpha
            pr["bright"].value = bright
            pr["tear"].value = t
            self.vao.render(moderngl.TRIANGLES)

        if ghost is not None:
            L = LAYOUT["ghost"]
            piece("ghost", ghost, L["c"], L["s"], alpha=0.35, bright=0.7, t=tear)
        L = LAYOUT["base"]
        piece("base", parts["base"], L["c"], L["s"], bright=0.8, t=tear * 0.5)
        L = LAYOUT["nose"]
        piece("nose", parts["nose"], L["c"], L["s"], alpha=0.9)

        # mouth: closed piece bends with the expression; past half-open the open piece takes over
        L = LAYOUT["mouth"]
        cx, cy, cz = L["c"]
        sx, sy = L["s"]
        if m_open > 0.45:
            pm = parts["mouth_open"]
            hgt = sy * (0.9 + m_open * 0.9)
            piece("mouth", pm, (cx, cy - hgt * 0.15, cz), (sx * m_wide * 0.95, hgt), curve=e["curve"] * 0.3)
        else:
            piece("mouth", parts["mouth"], (cx, cy - m_open * 0.04, cz), (sx * m_wide, sy * (1.0 + m_open * 1.4)),
                  curve=e["curve"])

        gx, gy = pose["gaze"]
        for side, sgn in (("l", -1), ("r", 1)):
            L = LAYOUT[f"eye_{side}"]
            p = parts[f"eye_{side}"]
            blink = pose[f"blink_{side}"]
            open_k = max(0.04, e["eye"] * (1.0 - blink))
            # squinting or wide eyes: the cut-out scales, the picture slides inside
            du, dv = (p.uv[2] - p.uv[0]), (p.uv[3] - p.uv[1])
            piece(f"eye_{side}", p, L["c"], (L["s"][0], L["s"][1] * open_k),
                  gaze=(-gx * du * 0.16, gy * dv * 0.2), bright=1.08)
        for side, sgn in (("l", -1), ("r", 1)):
            L = LAYOUT[f"brow_{side}"]
            # tilt: + lifts the inner ends (worried); asym raises the left brow alone (doubt)
            lift = e["brow"] + (e["asym"] * 0.05 if side == "l" else 0.0)
            tilt = -sgn * e["tilt"] * 0.28
            piece(f"brow_{side}", parts[f"brow_{side}"], (L["c"][0], L["c"][1] + lift, L["c"][2]), L["s"], tilt=tilt,
                  alpha=0.95)
        ctx.disable(moderngl.BLEND)

    def project(self, p, out_size):
        v = self.mvp @ np.array([p[0], p[1], p[2], 1.0], np.float32)
        if v[3] <= 0:
            return None
        return int((v[0] / v[3] * 0.5 + 0.5) * out_size[0]), int((0.5 - v[1] / v[3] * 0.5) * out_size[1])
