"""OpenGL drawing for the face: one 3D mask textured with a patchwork of portraits.

The mask is a height field in the portraits' common template space (eyes and
mouth at fixed points), so a single surface carries every feature exactly once.
The fragment shader picks, per cell, which portrait to sample, draws the seams,
and animates the face by warping where it samples: lids, gaze, brows, smile and
jaw all move the picture, not the geometry. A wireframe skull and neck frame
the mask, and the mask's own grid is drawn over it.
"""

from __future__ import annotations

import json
import math

import moderngl
import numpy as np
import pygame

from sentinel.gl.gfx import gl_mat, look_at, perspective

from .rig import ASSETS, MAX_CELLS

# template space: u right, v down (0..1), eyes and mouth from faces.json
SX, SY, EYE_V = 1.47, 1.84, 0.419
SIL_V = np.linspace(0.0, 1.0, 11)
SIL_W = np.array([0.06, 0.30, 0.38, 0.41, 0.43, 0.425, 0.40, 0.355, 0.27, 0.12, -0.05])

COMMON = """
const vec2 EL = vec2(0.33, 0.419);
const vec2 ER = vec2(0.67, 0.419);
const vec2 MO = vec2(0.5, 0.703);
const float SW[11] = float[11](0.06, 0.30, 0.38, 0.41, 0.43, 0.425, 0.40, 0.355, 0.27, 0.12, -0.05);
float sil(vec2 p) {
    float t = clamp(p.y, 0.0, 0.999) * 10.0;
    int i = int(t);
    float w = mix(SW[i], SW[i + 1], t - float(i));
    w += 0.008 * sin(p.y * 41.0 + 1.3) + 0.005 * sin(p.y * 97.0);
    return smoothstep(0.0, 0.025, w - abs(p.x - 0.5)) * smoothstep(0.0, 0.03, p.y - 0.01);
}
"""

FACE_VS = """
in vec3 in_pos;
in vec3 in_n;
in vec2 in_uv;
uniform mat4 mvp;
uniform mat4 model;
out vec2 uv;
out float shade;
void main() {
    vec3 n = normalize(mat3(model) * in_n);
    shade = 0.5 + 0.5 * max(dot(n, normalize(vec3(-0.35, 0.45, 1.0))), 0.0);
    uv = in_uv;
    gl_Position = mvp * vec4(in_pos, 1.0);
}
"""

FACE_FS = COMMON + """
uniform sampler2D faces;
uniform sampler2D cells;
uniform vec2 grid;
uniform int cell_face[32];
uniform float cell_gain[32];
uniform float cell_on[32];
uniform int open_face;
uniform vec3 tint;
uniform float open_k;
uniform float wide;
uniform float curve;
uniform vec2 brow;      // lift per eye (uv)
uniform float tilt;     // + inner ends up
uniform vec2 lid;       // 0 open .. 1 shut, per eye
uniform float eye_zoom;
uniform vec2 gaze;
uniform float tear;
uniform float seed;
in vec2 uv;
in float shade;
out vec4 frag;

float hash(float n) { return fract(sin(n) * 43758.5453); }

vec2 cell_uv(int f, vec2 p) {
    p = clamp(p, vec2(0.004), vec2(0.996));
    float c = mod(float(f), grid.x);
    float r = floor(float(f) / grid.x);
    return (vec2(c, r) + p) / grid;
}

vec2 eye_warp(vec2 p, vec2 e, float side, float b, float l) {
    // brow: lift the band above the eye, inner end more or less than the outer one
    vec2 q = p - (e + vec2(0.0, -0.075));
    float gb = exp(-q.x * q.x / 0.0081 - q.y * q.y / 0.0016);
    float inner = clamp(q.x * side / 0.09, -1.0, 1.0);
    p.y += (b + tilt * 0.012 * inner) * gb;
    // eye: zoom (wide open), gaze, lids
    q = p - e;
    float ge = smoothstep(1.0, 0.55, length(q / vec2(0.09, 0.05)));
    q /= 1.0 + (eye_zoom - 1.0) * ge;
    q -= gaze * vec2(0.022, 0.012) * ge;
    p = e + q;
    float top = e.y - 0.034, bot = e.y + 0.028;
    float hx = smoothstep(0.1, 0.06, abs(q.x));
    if (hx > 0.0 && p.y > top && p.y < bot) {
        float line = top + l * (bot - top);
        float y;
        if (p.y < line) y = top - 0.008 - (line - p.y) * 0.5;            // upper lid skin
        else y = bot - (bot - p.y) * (bot - top) / max(bot - line, 1e-3); // squeezed eye
        p.y = mix(p.y, y, hx);
    }
    return p;
}

void main() {
    vec2 p = uv;
    if (tear > 0.0) {
        float band = floor(p.y * 14.0);
        float h = hash(band * 7.13 + seed);
        if (h > 0.6) p.x += (h - 0.6) * tear * 0.15;
    }
    // mouth width and corners
    vec2 d = p - MO;
    float gm = exp(-d.x * d.x / 0.0121 - d.y * d.y / 0.0025);
    p.x = MO.x + d.x / (1.0 + (wide - 1.0) * gm);
    p.y += curve * 0.03 * min(d.x * d.x / 0.0064, 1.5) * gm;
    // jaw: everything under the lip line drops; the gap shows the inside of a mouth
    float D = open_k * 0.075 * exp(-d.x * d.x / 0.0144);
    bool inside = false;
    float t = 0.0;
    if (p.y > MO.y) {
        if (p.y < MO.y + D && D > 0.002) { inside = true; t = (p.y - MO.y) / D; }
        else p.y -= D;
    }
    p = eye_warp(p, EL, 1.0, brow.x, lid.x);
    p = eye_warp(p, ER, -1.0, brow.y, lid.y);

    float a = sil(p);
    if (a < 0.02) discard;
    float lum;
    if (inside) {
        vec2 s = vec2(MO.x + (p.x - MO.x) * 0.8, MO.y - 0.035 + t * 0.09);
        lum = texture(faces, cell_uv(open_face, s)).r * 0.75 * smoothstep(0.0, 0.15, min(t, 1.0 - t) + 0.05);
    } else {
        vec4 c = texture(cells, p);
        int cell = int(c.r * 255.0 + 0.5);
        int f = cell_face[cell];
        float on = cell_on[cell];
        if (f < 0 || hash(floor(p.y * 160.0) + float(cell) * 3.1) > on) discard;
        lum = texture(faces, cell_uv(f, p)).r * cell_gain[cell];
        float stitch = c.g * step(0.45, fract((p.x + p.y) * 70.0));
        lum = mix(lum, 1.0, stitch * 0.5);
    }
    // the CRT blooms bright greens: keep the mid-tones down so the features read
    lum = pow(smoothstep(0.04, 1.0, clamp(lum, 0.0, 1.0)), 1.35) * 0.78;
    frag = vec4(tint * lum * shade, a);
}
"""

LINE_VS = """
in vec3 in_pos;
in vec3 in_uva;          // uv in template space (or -1 for the skull), alpha
uniform mat4 mvp;
out vec3 uva;
void main() {
    uva = in_uva;
    gl_Position = mvp * vec4(in_pos, 1.0);
}
"""

LINE_FS = COMMON + """
uniform vec3 tint;
in vec3 uva;
out vec4 frag;
void main() {
    float a = uva.z;
    if (uva.x >= 0.0) a *= max(sil(uva.xy), 0.0);
    if (a < 0.01) discard;
    frag = vec4(tint, a);
}
"""


def sil_np(u, v):
    w = np.interp(v, SIL_V, SIL_W)
    return w - np.abs(u - 0.5)


def to_xy(u, v):
    return (u - 0.5) * SX, -(v - EYE_V) * SY


def height(X, Y):
    """Head-unit depth of the mask: a curved front with brow, sockets, nose, lips and chin."""
    g = lambda x0, y0, sx, sy: np.exp(-((X - x0) / sx) ** 2 - ((Y - y0) / sy) ** 2)  # noqa: E731
    z = 0.55 * np.sqrt(np.clip(1 - (X / 0.8) ** 2, 0, 1)) - 0.16 * (Y + 0.2) ** 2
    t = np.clip(-Y / 0.29, 0, 1)
    ridge = (0.03 + 0.15 * t) * np.exp(-(X / (0.05 + 0.05 * t)) ** 2)
    ridge *= np.where(Y < -0.29, np.exp(-((Y + 0.29) / 0.05) ** 2), 1.0) * (Y < 0.08)
    z += ridge
    for s in (-1, 1):
        z += 0.04 * g(s * 0.09, -0.27, 0.05, 0.05)       # nostril wings
        z -= 0.07 * g(s * 0.25, 0.0, 0.11, 0.07)         # eye sockets
        z += 0.03 * g(s * 0.25, 0.14, 0.15, 0.04)        # brow ridge
        z += 0.03 * g(s * 0.38, -0.17, 0.1, 0.1)         # cheekbones
    z += 0.05 * g(0, -0.52, 0.16, 0.06)                  # lips
    z += 0.035 * g(0, -0.8, 0.13, 0.07)                  # chin
    return z - 0.35


class FaceRenderer:
    def __init__(self, gl):
        ctx = gl.ctx
        self.ctx = ctx
        self.prog = gl.program(FACE_VS, FACE_FS)
        self.lprog = gl.program(LINE_VS, LINE_FS)
        meta = json.loads((ASSETS / "faces.json").read_text())
        img = pygame.image.load(str(ASSETS / "faces.png"))
        w, h = img.get_size()
        rgba = np.frombuffer(pygame.image.tobytes(img, "RGBA"), np.uint8).reshape(h, w, 4)
        self.faces = ctx.texture((w, h), 1, np.ascontiguousarray(rgba[:, :, 0]).tobytes(), alignment=1)
        self.faces.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.grid = (float(meta["cols"]), float(meta["rows"]))
        self.cells = None
        self.cells_version = -1
        self._build_mesh(ctx)
        self._build_lines(ctx)
        self.mvp = np.eye(4, dtype=np.float32)

    # ------------------------------------------------------------------ geometry
    def _build_mesh(self, ctx):
        nu, nv = 49, 81
        us, vs = np.linspace(0.0, 1.0, nu), np.linspace(0.0, 1.0, nv)
        U, V = np.meshgrid(us, vs)
        X, Y = to_xy(U, V)
        Z = height(X, Y)
        dzy, dzx = np.gradient(Z, Y[:, 0], X[0, :])
        n = np.dstack([-dzx, -dzy, np.ones_like(Z)])
        n /= np.linalg.norm(n, axis=2, keepdims=True)
        verts = np.dstack([X, Y, Z, n, U, V]).reshape(-1, 8).astype(np.float32)
        # keep triangles near the silhouette (with room for the jaw to drop)
        keep = (np.maximum(sil_np(U, V), sil_np(U, np.maximum(V - 0.09, 0))) > -0.03)
        idx = []
        for j in range(nv - 1):
            for i in range(nu - 1):
                if keep[j, i] or keep[j + 1, i] or keep[j, i + 1] or keep[j + 1, i + 1]:
                    a = j * nu + i
                    idx += [a, a + 1, a + nu, a + 1, a + nu + 1, a + nu]
        self.vbo = ctx.buffer(verts.tobytes())
        self.ibo = ctx.buffer(np.array(idx, np.int32).tobytes())
        self.vao = ctx.vertex_array(self.prog, [(self.vbo, "3f 3f 2f", "in_pos", "in_n", "in_uv")], self.ibo)
        self._mesh = (U, V, X, Y, Z, n)

    def _build_lines(self, ctx):
        U, V, X, Y, Z, n = self._mesh
        segs = []

        def add(pts, uva):
            for k in range(len(pts) - 1):
                segs.append(np.concatenate([pts[k], uva[k]]))
                segs.append(np.concatenate([pts[k + 1], uva[k + 1]]))

        off = 0.006
        P = np.dstack([X, Y, Z]) + n * off
        for i in range(0, U.shape[1], 3):           # mask grid: columns
            add(P[:, i], np.c_[U[:, i], V[:, i], np.full(len(U), 0.1)])
        for j in range(0, U.shape[0], 4):           # rows
            add(P[j], np.c_[U[j], V[j], np.full(U.shape[1], 0.1)])
        # skull and neck, behind the mask
        cx, cy, cz, rx, ry, rz = 0.0, 0.12, -0.42, 0.72, 0.98, 0.62
        th = np.linspace(0, 2 * math.pi, 49)
        for lat in np.linspace(-60, 75, 10):
            la = math.radians(lat)
            pts = np.c_[cx + rx * math.cos(la) * np.sin(th), np.full(len(th), cy + ry * math.sin(la)),
                        cz + rz * math.cos(la) * np.cos(th)]
            add(pts, np.c_[np.full(len(th), -1.0), np.zeros(len(th)), np.full(len(th), 0.3)])
        ph = np.linspace(-math.pi / 2, math.pi * 0.45, 25)
        for lon in np.linspace(0, 2 * math.pi, 17)[:-1]:
            pts = np.c_[cx + rx * np.cos(ph) * math.sin(lon), cy + ry * np.sin(ph), cz + rz * np.cos(ph) * math.cos(lon)]
            add(pts, np.c_[np.full(len(ph), -1.0), np.zeros(len(ph)), np.full(len(ph), 0.3)])
        for lon in np.linspace(0, 2 * math.pi, 13)[:-1]:  # neck
            x, z = 0.3 * math.sin(lon), -0.5 + 0.28 * math.cos(lon)
            add(np.array([[x, -0.7, z], [x * 1.25, -1.7, z]]), np.array([[-1, 0, 0.25], [-1, 0, 0.0]]))
        arr = np.array(segs, np.float32)
        # drop skull lines that would sit in front of the mask
        mid = (arr[0::2, :3] + arr[1::2, :3]) / 2
        skull = arr[0::2, 3] < 0
        u = mid[:, 0] / SX + 0.5
        v = EYE_V - mid[:, 1] / SY
        front = skull & (mid[:, 2] > -0.25) & (sil_np(u, np.clip(v, 0, 1)) > -0.04) & (v > -0.02) & (v < 1.0)
        keep = np.repeat(~front, 2)
        arr = arr[keep]
        self.lbo = ctx.buffer(arr.tobytes())
        self.lvao = ctx.vertex_array(self.lprog, [(self.lbo, "3f 3f", "in_pos", "in_uva")])

    # ------------------------------------------------------------------ frame
    def draw(self, gl, rect, out_size, color, pose: dict, rig, cell_faces, cell_on, tear: float, seed: float) -> None:
        W, H = out_size
        proj = perspective(30, W / H, 0.5, 30)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / W * 2 - 1
        shift[1, 3] = 1 - rect.centery / H * 2
        view = look_at(np.array([0, 0, 6.1], np.float32), np.array([0, -0.05, 0], np.float32))
        cy, sy = math.cos(pose["yaw"]), math.sin(pose["yaw"])
        cp, sp = math.cos(pose["pitch"]), math.sin(pose["pitch"])
        cr, sr = math.cos(pose["roll"]), math.sin(pose["roll"])
        ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], np.float32)
        rx = np.array([[1, 0, 0, 0], [0, cp, -sp, 0], [0, sp, cp, 0], [0, 0, 0, 1]], np.float32)
        rz = np.array([[cr, -sr, 0, 0], [sr, cr, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], np.float32)
        model = ry @ rx @ rz
        self.mvp = shift @ proj @ view @ model

        ctx = self.ctx
        if self.cells is None:
            self.cells = ctx.texture((rig.cells.shape[1], rig.cells.shape[0]), 2, rig.cells.tobytes(), alignment=1)
            self.cells.filter = (moderngl.NEAREST, moderngl.NEAREST)
            self.cells_version = rig.version
        elif self.cells_version != rig.version:
            self.cells.write(rig.cells.tobytes())
            self.cells_version = rig.version

        gl.begin_scene(hi=True, clip=rect)
        ctx.enable(moderngl.DEPTH_TEST | moderngl.BLEND)
        ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        tint = tuple(c / 255 for c in color)
        e = pose["expr"]
        m_open, m_wide = pose["mouth"]
        pr = self.prog
        self.faces.use(0)
        self.cells.use(1)
        pr["faces"] = 0
        pr["cells"] = 1
        pr["grid"].value = self.grid
        pr["mvp"].write(gl_mat(self.mvp))
        pr["model"].write(gl_mat(model))
        pr["cell_face"].value = [int(f) for f in cell_faces[:MAX_CELLS]]
        pr["cell_gain"].value = [float(g) for g in rig.cell_gain[:MAX_CELLS]]
        pr["cell_on"].value = [float(o) for o in cell_on[:MAX_CELLS]]
        pr["open_face"].value = int(rig.open_face)
        pr["tint"].value = tint
        pr["open_k"].value = float(max(m_open, e["open"]))
        pr["wide"].value = float(m_wide)
        pr["curve"].value = float(e["curve"])
        lift = e["brow"] * 0.4
        pr["brow"].value = (lift + e["asym"] * 0.012, lift)
        pr["tilt"].value = float(e["tilt"])
        squint = max(0.0, 1.0 - e["eye"]) * 0.9
        pr["lid"].value = (min(1.0, squint + pose["blink_l"]), min(1.0, squint + pose["blink_r"]))
        pr["eye_zoom"].value = float(max(1.0, e["eye"]))
        pr["gaze"].value = tuple(float(g) for g in pose["gaze"])
        pr["tear"].value = float(tear)
        pr["seed"].value = float(seed)
        self.vao.render(moderngl.TRIANGLES)

        self.lprog["mvp"].write(gl_mat(self.mvp))
        self.lprog["tint"].value = tint
        self.lvao.render(moderngl.LINES)
        ctx.disable(moderngl.BLEND)
