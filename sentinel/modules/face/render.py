"""OpenGL drawing for the face: a calm synthetic head drawn as glowing contour lines.

The face is a smooth, symmetric height field computed in the vertex shader
(no textures, no donor portraits). It is drawn the way a structured-light
scanner sees a face: horizontal scan lines whose height shifts with depth, so
they bend over the brow, nose, lips and chin. Small dots ride on the lines.

Everything moves on the GPU from a handful of uniforms:

* expressions warp the template (brows lift and tilt, mouth corners curl,
  jaw drops) before the height is applied, so the lines follow the features;
* the eyes are drawn on top: almond lids that close for blinks and squints,
  an iris ring and a bright pupil that follow the gaze;
* the mouth is a pair of lines that part while talking;
* an invisible depth mesh hides the lines behind the nose when the head turns.

Template space: ``u`` right, ``v`` down, both 0..1; eyes and mouth sit at the
same points as before (``EL``, ``ER``, ``MV``).
"""

from __future__ import annotations

import math

import moderngl
import numpy as np

from sentinel.gl.gfx import USE_ES, gl_mat, look_at, perspective

N_ROWS = 54          # scan lines across the face
ROW_PTS = 150        # samples per scan line
DOT_STEP = 11        # roughly one dot every N samples
MESH_N = 56          # depth mesh resolution
FEATURE_SEGS = 48    # samples per lid, lip or brow line

COMMON = """
const float SX = 1.47;
const float SY = 1.84;
const float EYE_V = 0.419;
const vec2 EL = vec2(0.33, 0.419);
const vec2 ER = vec2(0.67, 0.419);
const float MV = 0.735;
const float EA = 0.080;          // eye half width (u)
const float MW = 0.135;          // mouth half width (u)
const float IRU = 0.019;         // iris radius (u)
const float IRV = 0.0152;        // iris radius (v): round in world space
// face half width (u) every 0.1 in v: temples, cheekbones, jaw angle, square chin
const float SW[11] = float[11](0.30, 0.35, 0.375, 0.385, 0.40, 0.405, 0.39, 0.355, 0.31, 0.235, 0.16);

uniform vec2 brow;      // lift per eye (v units)
uniform float tilt;     // + inner brow ends up
uniform float curve;    // + smile, - frown
uniform float open_k;   // jaw open 0..1
uniform float wide;     // mouth width factor
uniform vec2 lid;       // 0 open .. 1 shut, per eye
uniform float eye_open; // >1 wide eyes
uniform vec2 gaze;      // -1..1, v axis down
uniform float shear;    // how much depth lifts a scan line
uniform float relief;   // feature depth on top of the base dome

float g2(vec2 d, vec2 s) { vec2 k = d / s; return exp(-dot(k, k)); }

float halfw(float v) {
    float t = clamp(v, 0.0, 0.999) * 10.0;
    int i = int(t);
    return mix(SW[i], SW[i + 1], t - float(i));
}

float sil(vec2 p) {
    float dx = p.x - 0.5;
    float top = 0.03 + 0.5 * dx * dx;      // forehead edge: a wide arc, not a dome
    float bottom = 0.925 - 1.1 * dx * dx;   // the face ends at the chin: no neck
    return smoothstep(0.0, 0.03, halfw(p.y) - abs(dx)) * smoothstep(top, top + 0.05, p.y)
         * smoothstep(bottom, bottom - 0.03, p.y);
}

float groove(vec2 q, vec2 a, vec2 b, float w) {   // a soft valley along a segment
    vec2 ab = b - a;
    float h = clamp(dot(q - a, ab) / dot(ab, ab), 0.0, 1.0);
    vec2 d = q - a - ab * h;
    return exp(-dot(d, d) / (w * w));
}

// base: rounded across, following the silhouette; forehead and chin slope back
float base_h(vec2 p) {
    float dx = (p.x - 0.5) / (halfw(p.y) + 0.04);
    return 0.50 * sqrt(max(1.0 - dx * dx, 0.0))
         - 0.16 * pow(smoothstep(0.32, 0.0, p.y), 1.5) - 0.10 * smoothstep(0.76, 0.95, p.y);
}

float height(vec2 p) {
    float x = (p.x - 0.5) * SX;
    float y = (EYE_V - p.y) * SY;
    float ax = abs(x);
    float base = base_h(p);
    float z = 0.0;
    z += 0.07 * g2(vec2(ax - 0.25, y - 0.16), vec2(0.20, 0.06));     // brow ridge
    z += 0.03 * g2(vec2(x, y - 0.12), vec2(0.07, 0.06));             // between the brows
    z -= 0.10 * g2(vec2(ax - 0.25, y - 0.01), vec2(0.16, 0.10));     // eye socket
    z += 0.07 * g2(vec2(ax - 0.25, y), vec2(0.085, 0.055));          // eyeball
    z -= 0.04 * g2(vec2(ax - 0.52, y - 0.15), vec2(0.08, 0.15));     // temples
    z += 0.08 * g2(vec2(ax - 0.36, y + 0.16), vec2(0.13, 0.09));     // cheekbones
    z -= 0.05 * g2(vec2(ax - 0.38, y + 0.40), vec2(0.12, 0.12));     // hollow under them
    // nose: a ridge that widens and rises toward the tip
    float k = clamp((0.05 - y) / 0.38, 0.0, 1.0);
    float sx = mix(0.05, 0.09, k);
    z += mix(0.03, 0.13, k) * exp(-(x / sx) * (x / sx)) * smoothstep(0.14, 0.0, y) * smoothstep(-0.46, -0.33, y);
    z += 0.07 * g2(vec2(x, y + 0.35), vec2(0.08, 0.06));             // tip
    z += 0.05 * g2(vec2(ax - 0.10, y + 0.38), vec2(0.06, 0.05));     // wings
    z -= 0.03 * g2(vec2(ax - 0.06, y + 0.41), vec2(0.03, 0.02));     // nostrils
    z -= 0.03 * g2(vec2(x, y + 0.43), vec2(0.12, 0.03));             // under the nose
    z -= 0.035 * groove(vec2(ax, y), vec2(0.15, -0.39), vec2(0.27, -0.63), 0.035);  // nose-to-mouth folds
    z += 0.012 * g2(vec2(ax - 0.025, y + 0.48), vec2(0.012, 0.045)); // philtrum
    // lips and chin
    z += 0.065 * g2(vec2(x, y + 0.55), vec2(0.20, 0.03));
    z += 0.015 * g2(vec2(ax - 0.04, y + 0.535), vec2(0.035, 0.015)); // cupid's bow
    z += 0.07 * g2(vec2(x, y + 0.635), vec2(0.17, 0.04));
    z -= 0.045 * g2(vec2(x, y + 0.582), vec2(0.23, 0.012));
    z -= 0.035 * g2(vec2(x, y + 0.71), vec2(0.14, 0.03));
    z += 0.08 * g2(vec2(x, y + 0.83), vec2(0.14, 0.06));
    z += max(curve, 0.0) * 0.04 * g2(vec2(ax - 0.30, y + 0.38), vec2(0.12, 0.10));  // smiling cheeks
    return base + relief * z;
}

float mouth_c(float t) { return MV - curve * 0.028 * t * t; }
float mouth_up(float t) { return mouth_c(t) - open_k * 0.018 * max(1.0 - t * t, 0.0); }
float mouth_lo(float t) { return mouth_c(t) + open_k * 0.06 * pow(max(1.0 - t * t, 0.0), 0.8); }

// expressions move the template before the height is applied
vec2 warp(vec2 p) {
    vec2 q = p;
    for (int i = 0; i < 2; i++) {
        vec2 e = i == 0 ? EL : ER;
        float side = i == 0 ? -1.0 : 1.0;
        vec2 d = p - (e + vec2(0.0, -0.08));
        float gb = exp(-d.x * d.x / 0.010 - d.y * d.y / 0.0025);
        float inner = clamp(-d.x * side / 0.09, -1.0, 1.0);
        q.y -= (brow[i] + tilt * 0.012 * inner) * gb;
    }
    vec2 m = p - vec2(0.5, MV);
    float w = MW * wide;
    float tm = clamp(m.x / w, -1.4, 1.4);
    float near = exp(-m.y * m.y / 0.004) * exp(-pow(max(abs(m.x) - w, 0.0), 2.0) / 0.003);
    q.y -= curve * 0.028 * tm * tm * near;
    q.x += m.x * (wide - 1.0) * 0.8 * near;
    float jaw = smoothstep(MV - 0.005, MV + 0.05, p.y) * (1.0 - smoothstep(0.30, 0.46, abs(m.x)));
    q.y += open_k * 0.06 * jaw;
    q.y -= open_k * 0.018 * exp(-pow((p.y - (MV - 0.025)) / 0.02, 2.0)) * exp(-m.x * m.x / 0.02);
    q.y -= max(curve, 0.0) * 0.012 * exp(-pow(abs(m.x) - 0.17, 2.0) / 0.006 - pow(p.y - 0.60, 2.0) / 0.006);
    return q;
}

float lid_shape(float t, float side) {
    float b = max(1.0 - t * t, 0.0);
    return pow(b, 0.7) * (1.0 - 0.15 * t * side);
}
float lid_lo(float t, float side, vec2 e) { return e.y + 0.020 * lid_shape(t, side) * (0.9 + 0.1 * eye_open); }
float lid_up(float t, float side, vec2 e, float l) {
    return mix(e.y - 0.036 * eye_open * lid_shape(t, side), lid_lo(t, side, e) - 0.002, l);
}

// 1 inside the open part of an eye
float eye_inside(vec2 q, float margin) {
    for (int i = 0; i < 2; i++) {
        vec2 e = i == 0 ? EL : ER;
        float side = i == 0 ? -1.0 : 1.0;
        float t = (q.x - e.x) / EA;
        if (abs(t) < 1.0 && q.y > lid_up(t, side, e, lid[i]) + margin && q.y < lid_lo(t, side, e) - margin) return 1.0;
    }
    return 0.0;
}

float mouth_inside(vec2 q) {
    if (open_k < 0.02) return 0.0;
    float t = (q.x - 0.5) / (MW * wide);
    return (abs(t) < 1.0 && q.y > mouth_up(t) && q.y < mouth_lo(t)) ? 1.0 : 0.0;
}
"""

VS = COMMON + """
in vec3 in_a;
uniform mat4 mvp;
uniform int mode;          // 0 scan lines/dots, 1 depth mesh, 2 features
uniform float phase;       // scan lines crawl down slowly
uniform float point_size;
uniform float gain;
uniform float scan;        // a brighter band sweeping down
uniform float reveal;      // v below which the face is drawn (intro)
out float a;

void main() {
    vec2 q;
    vec2 p;
    float z;
    float alpha = 1.0;
    if (mode == 0) {
        p = vec2(in_a.x, (in_a.y + phase) / float(%(rows)d));
        q = warp(p);
        z = height(p) + 0.004;
        alpha = sil(p) * (1.0 - eye_inside(q, -0.003)) * (1.0 - mouth_inside(q));
        // shade by the surface slope: light from the upper left, grooves go dark
        float dzu = (height(p + vec2(0.006, 0.0)) - height(p - vec2(0.006, 0.0))) / (0.012 * SX);
        float dzv = (height(p + vec2(0.0, 0.006)) - height(p - vec2(0.0, 0.006))) / (0.012 * SY);
        vec3 n = normalize(vec3(-dzu, dzv, 1.0));
        alpha *= clamp(0.42 + 0.75 * max(dot(n, normalize(vec3(-0.35, 0.45, 0.82))), 0.0), 0.34, 1.1);
        alpha *= 1.0 + 0.7 * exp(-pow((p.y - scan) / 0.025, 2.0));
    } else if (mode == 1) {
        p = in_a.xy;
        q = warp(p);
        z = height(p);
        alpha = 0.0;
    } else {
        int k = int(in_a.y + 0.5);
        float t = in_a.x;
        float side = in_a.z;
        vec2 e = side < 0.0 ? EL : ER;
        float l = side < 0.0 ? lid.x : lid.y;
        if (k == 0) {                       // upper lid
            q = vec2(e.x + t * EA, lid_up(t, side, e, l));
            z = height(q) + 0.014;
        } else if (k == 1) {                // lower lid
            q = vec2(e.x + t * EA, lid_lo(t, side, e));
            z = height(q) + 0.014;
            alpha = 0.8;
        } else if (k <= 4) {                // iris, inner ring, pupil
            float r = k == 2 ? 1.0 : (k == 3 ? 0.45 : 0.0);
            vec2 c = e + clamp(gaze, -1.0, 1.0) * vec2(0.030, 0.012);
            q = c + r * vec2(IRU * cos(t), IRV * sin(t));
            z = height(e) + 0.035;
            alpha = eye_inside(q, 0.0015) * (k == 4 ? 1.6 : (k == 2 ? 0.95 : 0.5));
        } else if (k <= 8) {                // mouth lines and lip outlines
            float b = max(1.0 - t * t, 0.0);
            float y;
            if (k == 5) y = mouth_up(t);
            else if (k == 6) y = mouth_lo(t);
            else if (k == 7) y = mouth_c(t) - 0.030 * pow(b, 0.6) * (1.0 - 0.3 * exp(-t * t / 0.015)) - open_k * 0.018 * b;
            else y = mouth_c(t) + 0.040 * pow(b, 0.7) + open_k * 0.06 * pow(b, 0.8);
            q = vec2(0.5 + t * MW * wide * (k >= 7 ? 1.08 : 1.0), y);
            z = height(vec2(q.x, MV + (y - MV) * 0.5)) + 0.012;
            alpha = k < 7 ? 1.0 : 0.4;
        } else if (k == 11) {               // lid crease
            q = vec2(e.x + t * EA * 1.05, e.y - 0.030 * eye_open * lid_shape(t, side) - 0.014);
            z = height(q) + 0.012;
            alpha = 0.35 * smoothstep(1.0, 0.5, abs(t));
        } else if (k == 12) {               // under the lower lid
            q = vec2(e.x + t * EA * 0.9 - side * 0.005, lid_lo(t, side, e) + 0.014);
            z = height(q) + 0.012;
            alpha = 0.25 * smoothstep(1.0, 0.4, abs(t));
        } else if (k == 13) {               // nostril wing
            float th = t * 1.3;
            p = vec2(0.5 + side * (0.045 + 0.02 * cos(th)), 0.628 + 0.014 * sin(th));
            q = warp(p);
            z = height(p) + 0.012;
            alpha = 0.55;
        } else if (k == 14) {               // nose-to-mouth fold
            float u = (t + 1.0) * 0.5;
            p = vec2(0.5 + side * (0.088 + 0.07 * u + 0.012 * sin(3.1416 * u)), 0.62 + 0.13 * u);
            q = warp(p);
            z = height(p) + 0.012;
            alpha = 0.3 * smoothstep(0.0, 0.25, u) * smoothstep(1.0, 0.7, u);
        } else {                            // brows: two thin strokes
            float off = k == 9 ? 0.0 : 0.007;
            p = vec2(e.x + t * 0.085 + side * 0.01, e.y - 0.078 - off - 0.014 * (1.0 - t * t));
            q = warp(p);
            z = height(p) + 0.01;
            alpha = (k == 9 ? 0.8 : 0.4) * smoothstep(1.0, 0.55, abs(t));
        }
    }
    alpha *= smoothstep(reveal, reveal - 0.04, q.y);
    // the dome bends the scan lines a lot, small features only gently, so lines never fold over
    float zb = base_h(q);
    gl_Position = mvp * vec4((q.x - 0.5) * SX, (EYE_V - q.y) * SY + shear * zb + 0.6 * shear * (z - zb), z, 1.0);
    gl_PointSize = point_size;
    a = alpha * gain;
}
""" % {"rows": N_ROWS}

FS = """
uniform vec3 tint;
in float a;
out vec4 frag;
void main() {
    if (a < 0.01) discard;
    frag = vec4(tint * min(a, 1.6), clamp(a, 0.0, 1.0));
}
"""

DEPTH_FS = """
in float a;
out vec4 frag;
void main() { frag = vec4(0.0); }
"""

# feature kinds (see the vertex shader)
(LID_UP, LID_LO, IRIS, IRIS_IN, PUPIL, MOUTH_UP, MOUTH_LO, LIP_UP, LIP_LO, BROW_A, BROW_B,
 CREASE, UNDER_EYE, NOSTRIL, FOLD) = range(15)


def _strip_pairs(n: int, start: int = 0, closed: bool = False):
    idx = [(start + i, start + i + 1) for i in range(n - 1)]
    if closed:
        idx.append((start + n - 1, start))
    return idx


class FaceRenderer:
    """GPU resources for the contour face; one instance per GL context."""

    def __init__(self, gl):
        ctx = self.ctx = gl.ctx
        self.prog = gl.program(VS, FS)
        self.depth_prog = gl.program(VS, DEPTH_FS)

        # scan lines: (u, row index); one extra row above and below for the crawl
        us = np.linspace(0.08, 0.92, ROW_PTS, dtype=np.float32)
        rows = np.arange(-1, N_ROWS + 1, dtype=np.float32)
        U, R = np.meshgrid(us, rows)
        verts = np.dstack([U, R, np.zeros_like(U)]).reshape(-1, 3).astype(np.float32)
        lines, dots = [], []
        for j in range(len(rows)):
            lines += _strip_pairs(ROW_PTS, j * ROW_PTS)
            dots += [j * ROW_PTS + i for i in range((j * 7) % DOT_STEP, ROW_PTS, DOT_STEP + (j * 5) % 4)]
        self.row_vbo = ctx.buffer(verts.tobytes())
        self.row_lines = self._vao(self.prog, self.row_vbo, np.array(lines, np.int32))
        self.row_dots = self._vao(self.prog, self.row_vbo, np.array(dots, np.int32))

        # depth mesh over the template
        g = np.linspace(0.0, 1.0, MESH_N, dtype=np.float32)
        GU, GV = np.meshgrid(g, g)
        mesh = np.dstack([GU, GV, np.zeros_like(GU)]).reshape(-1, 3).astype(np.float32)
        tri = []
        for j in range(MESH_N - 1):
            for i in range(MESH_N - 1):
                a = j * MESH_N + i
                tri += [a, a + 1, a + MESH_N, a + 1, a + MESH_N + 1, a + MESH_N]
        self.mesh_vbo = ctx.buffer(mesh.tobytes())
        self.mesh = self._vao(self.depth_prog, self.mesh_vbo, np.array(tri, np.int32))

        # features: (t, kind, side)
        feat, flines, fpoints = [], [], []
        ts = np.linspace(-1.0, 1.0, FEATURE_SEGS)
        ang = np.linspace(0.0, 2 * math.pi, FEATURE_SEGS, endpoint=False)

        def add(params, kind, side, closed=False):
            start = len(feat)
            feat.extend((float(t), float(kind), float(side)) for t in params)
            flines.extend(_strip_pairs(len(params), start, closed))

        for side in (-1.0, 1.0):
            add(ts, LID_UP, side)
            add(ts, LID_LO, side)
            add(ang, IRIS, side, closed=True)
            add(ang[::2], IRIS_IN, side, closed=True)
            add(ts, BROW_A, side)
            add(ts, BROW_B, side)
            for kind in (CREASE, UNDER_EYE, NOSTRIL, FOLD):
                add(ts, kind, side)
            fpoints.append(len(feat))
            feat.append((0.0, float(PUPIL), side))
        for kind in (MOUTH_UP, MOUTH_LO, LIP_UP, LIP_LO):
            add(ts, kind, 0.0)
        self.feat_vbo = ctx.buffer(np.array(feat, np.float32).tobytes())
        self.feat_lines = self._vao(self.prog, self.feat_vbo, np.array(flines, np.int32))
        self.feat_points = self._vao(self.prog, self.feat_vbo, np.array(fpoints, np.int32))

    def _vao(self, prog, vbo, idx):
        ibo = self.ctx.buffer(np.ascontiguousarray(idx, np.int32).tobytes())
        return self.ctx.vertex_array(prog, [(vbo, "3f", "in_a")], ibo)

    # ------------------------------------------------------------------ frame
    def draw(self, gl, rect, out_size, color, pose: dict, now: float, reveal: float = 2.0,
             scan_speed: float = 0.25, shear: float = 0.55, relief: float = 1.25) -> None:
        W, H = out_size
        proj = perspective(30, W / H, 0.5, 30)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / W * 2 - 1
        shift[1, 3] = 1 - rect.centery / H * 2
        # fit the face to the rect's height (the face is ~2.1 world units tall)
        dist = 2.25 / (2 * math.tan(math.radians(15)) * max(rect.height / H, 0.2))
        view = look_at(np.array([0, 0.02, dist], np.float32), np.array([0, 0.02, 0], np.float32))
        cy, sy = math.cos(pose["yaw"]), math.sin(pose["yaw"])
        cp, sp = math.cos(pose["pitch"]), math.sin(pose["pitch"])
        cr, sr = math.cos(pose["roll"]), math.sin(pose["roll"])
        ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], np.float32)
        rx = np.array([[1, 0, 0, 0], [0, cp, -sp, 0], [0, sp, cp, 0], [0, 0, 0, 1]], np.float32)
        rz = np.array([[cr, -sr, 0, 0], [sr, cr, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], np.float32)
        centre = np.eye(4, dtype=np.float32)
        centre[1, 3] = -0.05  # turn around the middle of the face, not the eye line
        mvp = shift @ proj @ view @ ry @ rx @ rz @ centre

        e = pose["expr"]
        m_open, m_wide = pose["mouth"]
        squint = max(0.0, 1.0 - e["eye"]) * 0.9
        lift = e["brow"] * 0.5
        uniforms = {
            "brow": (lift + e["asym"] * 0.012, lift),
            "tilt": float(e["tilt"]),
            "curve": float(e["curve"]) + 0.15,  # a faint resting smile
            "open_k": float(min(1.0, max(m_open, e["open"]))),
            "wide": float(m_wide),
            "lid": (min(1.0, squint + pose["blink_l"]), min(1.0, squint + pose["blink_r"])),
            "eye_open": float(max(1.0, e["eye"])),
            "gaze": tuple(float(g) for g in pose["gaze"]),
            "shear": float(shear),
            "relief": float(relief),
            "reveal": float(reveal),
        }

        ctx = self.ctx
        gl.begin_scene(hi=True, clip=rect)
        ctx.enable(moderngl.DEPTH_TEST | moderngl.BLEND)
        if not USE_ES:
            ctx.enable(moderngl.PROGRAM_POINT_SIZE)
        ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA

        for prog in (self.depth_prog, self.prog):
            prog["mvp"].write(gl_mat(mvp))
            for k, v in uniforms.items():
                u = prog.get(k, None)  # the depth pass may optimise some away
                if u is not None:
                    u.value = v
        self.depth_prog["mode"].value = 1
        self.mesh.render(moderngl.TRIANGLES)

        pr = self.prog
        pr["tint"].value = tuple(c / 255 for c in color)
        pr["phase"].value = (now * scan_speed) % 1.0
        pr["scan"].value = ((now / 7.0) % 1.0) * 1.6 - 0.3
        px = max(2.0, H / 240.0)
        pr["mode"].value = 0
        pr["gain"].value = 1.1
        pr["point_size"].value = 1.0
        self.row_lines.render(moderngl.LINES)
        pr["gain"].value = 1.3
        pr["point_size"].value = px
        self.row_dots.render(moderngl.POINTS)
        ctx.disable(moderngl.DEPTH_TEST)  # eyes, brows and mouth always sit on top
        pr["mode"].value = 2
        pr["gain"].value = 1.0
        pr["point_size"].value = px * 1.8
        self.feat_lines.render(moderngl.LINES)
        self.feat_points.render(moderngl.POINTS)
        ctx.disable(moderngl.BLEND)
