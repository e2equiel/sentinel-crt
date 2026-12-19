"""Frame compositor shared by every screen.

Per frame:
  1. Modules with a 3D layer draw into a low-resolution scene target.
  2. The 2D HUD (the pygame surface modules already draw on) is uploaded as a
     texture and laid over the scene at output resolution.
  3. A phosphor-style bloom is computed from that frame and added on top.
  4. During a screen change, the previous frame is wiped away by a glitchy
     scan line.
"""

from __future__ import annotations

import moderngl
import numpy as np
import pygame

from .gfx import FULLSCREEN_VS, program

COPY_FS = """
uniform sampler2D tex;
in vec2 uv;
out vec4 frag;
void main() { frag = texture(tex, uv); }
"""

BLUR_FS = """
uniform sampler2D tex;
uniform vec2 dir;
uniform float threshold;
in vec2 uv;
out vec4 frag;
vec3 tap(vec2 p) {
    vec3 c = texture(tex, p).rgb;
    return max(c - vec3(threshold), vec3(0.0));
}
void main() {
    vec3 c = tap(uv) * 0.227;
    c += (tap(uv + dir * 1.385) + tap(uv - dir * 1.385)) * 0.316;
    c += (tap(uv + dir * 3.231) + tap(uv - dir * 3.231)) * 0.070;
    frag = vec4(c, 1.0);
}
"""

LAYER_FS = """
uniform sampler2D scene;
uniform sampler2D hud;
uniform float has_scene;
in vec2 uv;
out vec4 frag;
void main() {
    vec3 c = texture(scene, uv).rgb * has_scene;
    vec4 h = texture(hud, vec2(uv.x, 1.0 - uv.y));
    frag = vec4(mix(c, h.rgb, h.a), 1.0);
}
"""

FINAL_FS = """
uniform sampler2D frame;
uniform sampler2D prev;
uniform sampler2D bloom_a;
uniform sampler2D bloom_b;
uniform float gain;
uniform float trans;      // 0..1 progress of a screen change, >=1 means none
uniform float time;
uniform vec3 accent;
in vec2 uv;
out vec4 frag;

float hash(float n) { return fract(sin(n) * 43758.5453); }

vec3 look(sampler2D t, vec2 p) { return texture(t, p).rgb; }

void main() {
    vec2 p = uv;
    float y = 1.0 - uv.y;                       // 0 at top
    vec3 bloom = look(bloom_a, p) * 0.6 + look(bloom_b, p) * 0.9;
    vec3 cur = look(frame, p) + bloom * gain;
    if (trans < 1.0) {
        float row = floor(y * 96.0);
        float n = hash(row + floor(time * 40.0));
        float edge = trans * 1.15 - 0.05 + (n - 0.5) * 0.04;
        float near = smoothstep(0.08, 0.0, abs(y - edge));
        vec2 q = p + vec2((n - 0.5) * 0.08 * near, 0.0);
        vec3 a = look(frame, q) + bloom * gain;
        vec3 b = look(prev, q) * (1.0 - 0.7 * trans);
        cur = y < edge ? a : b;
        cur += accent * smoothstep(0.010, 0.0, abs(y - edge)) * 1.6;
        cur += accent * near * 0.12 * hash(row * 7.0 + time);
    }
    frag = vec4(cur, 1.0);
}
"""


class Compositor:
    def __init__(self, ctx: moderngl.Context, out_size, render_size, screen_viewport=None):
        self.ctx = ctx
        self.out_size = tuple(out_size)
        self.render_size = tuple(render_size)
        self.screen_viewport = tuple(screen_viewport or (0, 0, *out_size))

        def tex(size, filt=moderngl.LINEAR):
            t = ctx.texture(size, 4)
            t.filter = (filt, filt)
            t.repeat_x = t.repeat_y = False
            return t

        self.scene_tex = tex(self.render_size)
        self.scene_fbo = ctx.framebuffer([self.scene_tex], ctx.depth_renderbuffer(self.render_size))
        # Full-resolution target for crisp line art (globes, video).
        self.scene_hi_tex = tex(self.out_size)
        self.scene_hi_fbo = ctx.framebuffer([self.scene_hi_tex], ctx.depth_renderbuffer(self.out_size))
        self._scene_src = self.scene_tex
        self.hud_tex = tex(self.out_size, moderngl.NEAREST)
        self.frame_tex = tex(self.out_size)
        self.frame_fbo = ctx.framebuffer([self.frame_tex])
        self.prev_tex = tex(self.out_size)
        self.prev_fbo = ctx.framebuffer([self.prev_tex])
        # Two bloom radii: half and quarter resolution.
        w, h = self.out_size
        self.bloom = []
        for div in (2, 4):
            size = (max(w // div, 1), max(h // div, 1))
            a, b = tex(size), tex(size)
            self.bloom.append((size, a, ctx.framebuffer([a]), b, ctx.framebuffer([b])))

        quad = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], np.float32).tobytes())
        self.p_blur = program(ctx, FULLSCREEN_VS, BLUR_FS)
        self.p_copy = program(ctx, FULLSCREEN_VS, COPY_FS)
        self.v_copy = ctx.vertex_array(self.p_copy, [(quad, "2f", "in_pos")])
        self.p_layer = program(ctx, FULLSCREEN_VS, LAYER_FS)
        self.p_final = program(ctx, FULLSCREEN_VS, FINAL_FS)
        self.v_blur = ctx.vertex_array(self.p_blur, [(quad, "2f", "in_pos")])
        self.v_layer = ctx.vertex_array(self.p_layer, [(quad, "2f", "in_pos")])
        self.v_final = ctx.vertex_array(self.p_final, [(quad, "2f", "in_pos")])
        self._has_scene = False
        self.trans = 1.0

    # ---- scene ----------------------------------------------------------
    def begin_scene(self, hi: bool = False, line_width: float = 1.0, clip=None):
        """Bind a 3D target; call before a module draws its 3D layer.

        ``hi=False`` renders at the reduced render size (cheap fill, chunky
        lines once upscaled); ``hi=True`` renders at output resolution.
        """
        fbo, size = (self.scene_hi_fbo, self.out_size) if hi else (self.scene_fbo, self.render_size)
        self._scene_src = self.scene_hi_tex if hi else self.scene_tex
        fbo.use()
        self.ctx.viewport = (0, 0, *size)  # after use(): use() resets it
        self.ctx.scissor = None
        self.ctx.clear(0.0, 0.0, 0.0, 1.0, depth=1.0)
        if clip is not None:
            # clip is an output-pixel rect (pygame coords, y down); scale to this target.
            sx, sy = size[0] / self.out_size[0], size[1] / self.out_size[1]
            x, y, w, h = clip
            self.ctx.scissor = (int(x * sx), int((self.out_size[1] - y - h) * sy), int(w * sx), int(h * sy))
        self.ctx.enable(moderngl.DEPTH_TEST)
        try:
            self.ctx.line_width = line_width
        except Exception:
            pass
        self._has_scene = True

    def snapshot(self):
        """Keep the last presented frame for a transition."""
        # A draw pass, not ctx.copy_framebuffer: on the Pi (V3D/GLES under X) the
        # blit left later frames going to the wrong target, freezing the screen
        # on the last frame before the first transition.
        self.ctx.disable(moderngl.DEPTH_TEST | moderngl.BLEND)
        self.prev_fbo.use()
        self.ctx.viewport = (0, 0, *self.out_size)
        self.frame_tex.use(0)
        self.p_copy["tex"] = 0
        self.v_copy.render(moderngl.TRIANGLE_STRIP)

    # ---- present --------------------------------------------------------
    def present(self, hud: pygame.Surface, *, time: float, accent=(0, 1, 0.25),
                gain: float = 0.0, threshold: float = 0.15):
        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST | moderngl.BLEND)
        ctx.scissor = None

        self.hud_tex.write(pygame.image.tobytes(hud, "RGBA"))
        self.frame_fbo.use()
        ctx.viewport = (0, 0, *self.out_size)
        self._scene_src.use(0)
        self.hud_tex.use(1)
        self.p_layer["scene"], self.p_layer["hud"] = 0, 1
        self.p_layer["has_scene"] = 1.0 if self._has_scene else 0.0
        self.v_layer.render(moderngl.TRIANGLE_STRIP)
        self._has_scene = False

        src = self.frame_tex
        # Bloom is off by default: the output is a real CRT, which glows by itself.
        for i, (size, a, fa, b, fb) in enumerate(self.bloom if gain > 0 else ()):
            fa.use()
            ctx.viewport = (0, 0, *size)
            src.use(0)
            self.p_blur["tex"] = 0
            self.p_blur["threshold"] = threshold if i == 0 else 0.0
            self.p_blur["dir"] = (1.0 / size[0], 0.0)
            self.v_blur.render(moderngl.TRIANGLE_STRIP)
            fb.use()
            ctx.viewport = (0, 0, *size)
            a.use(0)
            self.p_blur["threshold"] = 0.0
            self.p_blur["dir"] = (0.0, 1.0 / size[1])
            self.v_blur.render(moderngl.TRIANGLE_STRIP)
            src = b

        ctx.screen.use()
        ctx.viewport = self.screen_viewport
        self.frame_tex.use(0)
        self.prev_tex.use(1)
        self.bloom[0][3].use(2)
        self.bloom[1][3].use(3)
        f = self.p_final
        f["frame"], f["prev"], f["bloom_a"], f["bloom_b"] = 0, 1, 2, 3
        f["gain"] = gain
        f["trans"] = min(self.trans, 1.0)
        f["time"] = time % 1000.0
        f["accent"] = tuple(accent)
        self.v_final.render(moderngl.TRIANGLE_STRIP)

    def save_screen(self, path):
        """Save the composited frame (read from our own FBO: default-framebuffer
        reads are unreliable on some GLES/X drivers and can return a stale buffer)."""
        w, h = self.out_size
        data = self.frame_fbo.read(components=4)
        pygame.image.save(pygame.image.frombytes(data, (w, h), "RGBA", True), str(path))
