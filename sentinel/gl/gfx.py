"""Small helpers around moderngl: context, shader headers, matrices, passes.

Shaders are written once and compiled as GLSL 330 core on desktop (Mac) or
GLSL 300 es on the Raspberry Pi (set SENTINEL_GL_ES=1).
"""

from __future__ import annotations

import math
import os

import moderngl
import numpy as np
import pygame

USE_ES = os.environ.get("SENTINEL_GL_ES") == "1"
HEADER = "#version 300 es\nprecision highp float;\n" if USE_ES else "#version 330 core\n"


def open_window(size: tuple[int, int], fullscreen: bool = False) -> moderngl.Context:
    gl = pygame.display.gl_set_attribute
    if USE_ES:
        gl(pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_ES)
        gl(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
        gl(pygame.GL_CONTEXT_MINOR_VERSION, 1)
    else:
        gl(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
        gl(pygame.GL_CONTEXT_MINOR_VERSION, 3)
        gl(pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_CORE)
        gl(pygame.GL_CONTEXT_FORWARD_COMPATIBLE_FLAG, True)
    flags = pygame.OPENGL | pygame.DOUBLEBUF | (pygame.FULLSCREEN if fullscreen else 0)
    pygame.display.set_mode(size, flags, vsync=1)
    return moderngl.create_context(require=310 if USE_ES else 330)


def program(ctx: moderngl.Context, vs: str, fs: str) -> moderngl.Program:
    return ctx.program(vertex_shader=HEADER + vs, fragment_shader=HEADER + fs)


def perspective(fovy_deg: float, aspect: float, near: float, far: float) -> np.ndarray:
    f = 1.0 / math.tan(math.radians(fovy_deg) / 2)
    m = np.zeros((4, 4), np.float32)
    m[0, 0] = f / aspect
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def look_at(eye, target, up=(0.0, 1.0, 0.0)) -> np.ndarray:
    eye, target, up = (np.asarray(v, np.float32) for v in (eye, target, up))
    f = target - eye
    f /= np.linalg.norm(f)
    s = np.cross(f, up)
    s /= np.linalg.norm(s)
    u = np.cross(s, f)
    m = np.eye(4, dtype=np.float32)
    m[0, :3], m[1, :3], m[2, :3] = s, u, -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


def gl_mat(m: np.ndarray) -> bytes:
    """Row-major numpy -> column-major bytes for a mat4 uniform."""
    return np.ascontiguousarray(m.T, dtype=np.float32).tobytes()


FULLSCREEN_VS = """
in vec2 in_pos;
out vec2 uv;
void main() { uv = in_pos * 0.5 + 0.5; gl_Position = vec4(in_pos, 0.0, 1.0); }
"""

BLUR_FS = """
uniform sampler2D tex;
uniform vec2 dir;
in vec2 uv;
out vec4 frag;
void main() {
    vec4 c = texture(tex, uv) * 0.227;
    c += (texture(tex, uv + dir * 1.385) + texture(tex, uv - dir * 1.385)) * 0.316;
    c += (texture(tex, uv + dir * 3.231) + texture(tex, uv - dir * 3.231)) * 0.070;
    frag = c;
}
"""

COMPOSITE_FS = """
uniform sampler2D scene;
uniform sampler2D glow;
uniform sampler2D hud;
uniform float glow_gain;
in vec2 uv;
out vec4 frag;
void main() {
    vec3 c = texture(scene, uv).rgb + texture(glow, uv).rgb * glow_gain;
    vec4 h = texture(hud, vec2(uv.x, 1.0 - uv.y));
    frag = vec4(mix(c, h.rgb, h.a), 1.0);
}
"""


class PostChain:
    """Low-res scene target + cheap bloom + HUD overlay composited to the screen."""

    def __init__(self, ctx: moderngl.Context, out_size, render_size, screen_viewport=None):
        self.ctx = ctx
        self.out_size = out_size
        # On HiDPI desktops the drawable is larger than the window; fill all of it.
        self.screen_viewport = tuple(screen_viewport or (0, 0, *out_size))
        rw, rh = render_size
        self.scene_tex = ctx.texture((rw, rh), 4)
        self.scene_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.scene_fbo = ctx.framebuffer([self.scene_tex], ctx.depth_renderbuffer((rw, rh)))
        gw, gh = max(rw // 2, 1), max(rh // 2, 1)
        self.glow = []
        for _ in range(2):
            t = ctx.texture((gw, gh), 4)
            t.filter = (moderngl.LINEAR, moderngl.LINEAR)
            t.repeat_x = t.repeat_y = False
            self.glow.append((t, ctx.framebuffer([t])))
        self.glow_px = (1.0 / gw, 1.0 / gh)
        self.hud_tex = ctx.texture(out_size, 4)
        self.hud_tex.filter = (moderngl.NEAREST, moderngl.NEAREST)

        quad = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], np.float32).tobytes())
        self.blur = program(ctx, FULLSCREEN_VS, BLUR_FS)
        self.comp = program(ctx, FULLSCREEN_VS, COMPOSITE_FS)
        self.blur_vao = ctx.vertex_array(self.blur, [(quad, "2f", "in_pos")])
        self.comp_vao = ctx.vertex_array(self.comp, [(quad, "2f", "in_pos")])

    def begin_scene(self):
        self.scene_fbo.use()
        self.ctx.clear(0.0, 0.0, 0.0, 1.0, depth=1.0)

    def upload_hud(self, surface: pygame.Surface):
        self.hud_tex.write(pygame.image.tobytes(surface, "RGBA"))

    def finish(self, glow_gain: float = 1.2):
        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST | moderngl.BLEND)
        (ga, fa), (gb, fb) = self.glow
        fa.use()
        self.scene_tex.use(0)
        self.blur["tex"] = 0
        self.blur["dir"] = (self.glow_px[0], 0.0)
        self.blur_vao.render(moderngl.TRIANGLE_STRIP)
        fb.use()
        ga.use(0)
        self.blur["dir"] = (0.0, self.glow_px[1])
        self.blur_vao.render(moderngl.TRIANGLE_STRIP)

        ctx.screen.use()
        ctx.viewport = self.screen_viewport
        self.scene_tex.use(0)
        gb.use(1)
        self.hud_tex.use(2)
        self.comp["scene"], self.comp["glow"], self.comp["hud"] = 0, 1, 2
        self.comp["glow_gain"] = glow_gain
        self.comp_vao.render(moderngl.TRIANGLE_STRIP)

    def save_screen(self, path):
        """Save what was just composited to the screen (before flip) as PNG."""
        x, y, w, h = self.screen_viewport
        data = self.ctx.screen.read(viewport=(x, y, w, h), components=4)
        img = pygame.image.frombytes(data, (w, h), "RGBA", True)
        pygame.image.save(img, str(path))
