"""Camera screen, OpenGL edition.

The video is drawn by the GPU and graded to a monochrome duotone in the theme
colour (black -> phosphor -> near-white highlights), so detections and the HUD
read clearly on the CRT. Layout:

  video (16:9, full content width) with lock-on brackets, camera tag, clock,
  zoom inset and the last event snapshot
  one-line telemetry strip underneath: link, feed, last event, activity
"""

from __future__ import annotations

import random
import time
from collections import deque
from typing import Optional

import moderngl
import numpy as np
import pygame

from sentinel.ui import kit

VIDEO_VS = """
in vec2 in_pos;
in vec2 in_uv;
out vec2 uv;
void main() { uv = in_uv; gl_Position = vec4(in_pos, 0.0, 1.0); }
"""

VIDEO_FS = """
uniform sampler2D tex;
uniform vec3 tint;
uniform float grade;     // 1 = duotone, 0 = original colours
in vec2 uv;
out vec4 frag;
void main() {
    vec3 c = texture(tex, uv).rgb;
    float l = dot(c, vec3(0.299, 0.587, 0.114));
    // A real CRT blooms on large bright areas: keep the image dim and let
    // only true highlights reach full phosphor brightness.
    l = smoothstep(0.04, 1.0, l);
    l = pow(l, 1.35);
    vec3 duo = tint * l * 0.78;
    vec2 d = uv - 0.5;
    float vig = 1.0 - dot(d, d) * 0.9;
    frag = vec4(mix(c, duo, grade) * vig, 1.0);
}
"""


class CameraView:
    def __init__(self, frame_size=(1920, 1080), grade: bool = True):
        self.frame_size = frame_size
        self.grade = grade
        self.prog = None
        self.tex = None
        self._tex_size = None
        self._last_surface_id = None
        self.vao = None
        self.vbo = None
        self.activity = deque([0.0] * 120, maxlen=120)
        self._events_seen = 0.0
        self.last_capture_t = 0.0
        self._grid = None          # cached grid layer (pygame surface)
        self._grid_key = None
        self._grid_next = 0.0
        self._grid_since = None    # when the current zoom started, for the fade-in

    @staticmethod
    def layout(cr: pygame.Rect) -> pygame.Rect:
        h = int(cr.width * 9 / 16)
        h = min(h, cr.height - 46)
        w = int(h * 16 / 9)
        return pygame.Rect(cr.left + (cr.width - w) // 2, cr.top, w, h)

    def note_event(self):
        self._events_seen += 1.0
        self.last_capture_t = time.monotonic()

    def update(self, dt: float, mqtt_activity: float):
        self.activity.append(float(mqtt_activity))

    # ---------------------------------------------------------------- GPU
    def render_gl(self, gl, surface: Optional[pygame.Surface], rect: pygame.Rect, out_size, tint) -> bool:
        if surface is None:
            return False
        ctx = gl.ctx
        if self.prog is None:
            self.prog = gl.program(VIDEO_VS, VIDEO_FS)
            self.vbo = ctx.buffer(reserve=4 * 4 * 4)
            self.vao = ctx.vertex_array(self.prog, [(self.vbo, "2f 2f", "in_pos", "in_uv")])
        size = surface.get_size()
        if self.tex is None or self._tex_size != size:
            self.tex = ctx.texture(size, 3, alignment=1)
            self.tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
            self._tex_size = size
        if id(surface) != self._last_surface_id:
            self.tex.write(pygame.image.tobytes(surface, "RGB"))
            self._last_surface_id = id(surface)
        W, H = out_size
        x0, x1 = rect.left / W * 2 - 1, rect.right / W * 2 - 1
        y0, y1 = 1 - rect.bottom / H * 2, 1 - rect.top / H * 2
        self.vbo.write(np.array([x0, y0, 0, 1, x1, y0, 1, 1, x0, y1, 0, 0, x1, y1, 1, 0], np.float32).tobytes())
        gl.begin_scene(hi=True, clip=rect)
        ctx.disable(moderngl.DEPTH_TEST)
        self.tex.use(0)
        self.prog["tex"] = 0
        self.prog["tint"].value = tuple(c / 255 for c in tint)
        self.prog["grade"].value = 1.0 if self.grade else 0.0
        self.vao.render(moderngl.TRIANGLE_STRIP)
        return True

    # ---------------------------------------------------------------- analysis grid
    CELL = 32

    def _grid_layer(self, video: pygame.Rect, focus, color, target) -> pygame.Surface:
        """Analysis grid over the zoomed video, rebuilt twice a second.

        Cells near the subject stay clear; further out they fill with a dot
        screen, then a diagonal hatch, with a ragged random edge that shifts on
        every rebuild so the overlay looks like it is still working the image.
        A few cells around the subject flash as "sampled". Column letters and
        row numbers run along the edges.
        """
        now = time.monotonic()
        key = (video.size, tuple(color))
        if self._grid is not None and key == self._grid_key and now < self._grid_next:
            return self._grid
        self._grid_key, self._grid_next = key, now + 0.5
        cell = self.CELL
        layer = pygame.Surface(video.size, pygame.SRCALPHA, 32)
        line_c = (*color, 120)
        dot_c = (*color, 150)
        hatch_c = (*color, 110)
        fx, fy = focus
        cols, rows = video.width // cell + 1, video.height // cell + 1
        reach = max(video.width, video.height) * 0.75
        rng = random.Random(int(now * 2))
        for r in range(rows):
            for c in range(cols):
                x0, y0 = c * cell, r * cell
                d = ((x0 + cell / 2 - fx) ** 2 + (y0 + cell / 2 - fy) ** 2) ** 0.5 / reach
                jitter = rng.random() * 0.25
                if d > 0.78 + jitter:
                    for k in range(-cell, cell, 6):  # diagonal hatch
                        pygame.draw.line(layer, hatch_c, (x0 + k, y0 + cell), (x0 + k + cell, y0), 1)
                elif d > 0.46 + jitter:
                    for yy in range(y0 + 3, y0 + cell, 6):  # dot screen
                        for xx in range(x0 + 3 + (yy // 6 % 2) * 3, x0 + cell, 6):
                            layer.fill(dot_c, (xx, yy, 2, 2))
                elif d < 0.3 and rng.random() < 0.14:  # sampled cell near the subject
                    pygame.draw.rect(layer, (*color, 170), (x0 + 2, y0 + 2, cell - 3, cell - 3), 2)
        # clip the patterns to whole cells only, then the grid lines (2 px horizontals for interlace)
        for c in range(1, cols):
            layer.fill(line_c, (c * cell, 0, 1, video.height))
        for r in range(1, rows):
            layer.fill(line_c, (0, r * cell, video.width, 2))
        lab = kit.dim(color)
        for c in range(cols - 1):
            kit.text(layer, chr(65 + c % 26), (c * cell + cell // 2, video.height - 15), lab, "xs", "midtop")
        for r in range(1, rows - 1):
            kit.text(layer, f"{r:02d}", (4, r * cell + 4), lab, "xs")
        self._grid = layer
        return layer

    def _draw_grid(self, surface, controller, video: pygame.Rect, color, t):
        zr = controller.current_zoom_rect
        if not controller.show_zoom_grid or not zr.w or not zr.h:
            self._grid_since = None
            return
        now = time.monotonic()
        if self._grid_since is None:
            self._grid_since = now
        target = controller.zoom_target
        focus = (video.width / 2, video.height / 2)
        if target and target.get("box"):
            b = target["box"]
            focus = (((b[0] + b[2]) / 2 - zr.x) * video.width / zr.w, ((b[1] + b[3]) / 2 - zr.y) * video.height / zr.h)
        layer = self._grid_layer(video, focus, color, target)
        # fade in with the zoom, row by row from the top
        p = kit.ease(now - self._grid_since, 0, 0.6)
        h = int(video.height * p)
        if h > 0:
            surface.blit(layer, video.topleft, pygame.Rect(0, 0, video.width, h))
            if p < 1:
                surface.fill((*color, 255), (video.left, video.top + h - 2, video.width, 2))

    # ---------------------------------------------------------------- HUD
    def render_hud(self, surface, app, controller, video: pygame.Rect, camera_name: str,
                   mqtt_status: str, video_status: str):
        color = app.current_theme_color
        t = app.section_time
        alert = controller.alert_level
        accent = kit.RED if alert == "danger" else kit.AMBER if alert == "warning" else color
        has_video = controller.current_surface is not None

        if not has_video:
            surface.fill((0, 0, 0, 255), video)
            kit.text(surface, kit.typed("NO VIDEO SIGNAL", t, 0.3), video.center, color, "l", "center")
            kit.text(surface, f"FEED {video_status.upper()}", (video.centerx, video.centery + 26), kit.dim(color), "s", "center")
        kit.brackets(surface, video.inflate(8, 8), color, arm=16, progress=kit.ease(t, 0, 0.4))
        if has_video:
            self._draw_grid(surface, controller, video, accent, t)

        # dark plate behind the top line keeps the tag readable on bright video
        # (and hides the NVR's own burned-in timestamp)
        surface.fill((0, 0, 0, 190), (video.left, video.top, video.width, 30))
        # camera tag + live indicator
        tag = f"CAM-01 // {camera_name.upper()}"
        tr = kit.text(surface, tag, (video.left + 10, video.top + 8), kit.INK, "m")
        if kit.blink(t, 1.0):
            pygame.draw.circle(surface, kit.RED, (tr.right + 14, tr.centery + 1), 5)
        kit.text(surface, "LIVE", (tr.right + 24, tr.top + 3), kit.RED, "s")
        kit.text(surface, time.strftime("%Y-%m-%d  %H:%M:%S"), (video.right - 10, video.top + 8), kit.INK, "m", "topright")

        # alert banner
        if alert in ("warning", "danger"):
            msg = "INTRUSION // DANGER ZONE" if alert == "danger" else "MOTION // WATCH ZONE"
            w = kit.text_width(msg, "l") + 36
            banner = pygame.Rect(video.centerx - w // 2, video.top + 40, w, 30)
            if kit.blink(t, 1.6):
                surface.fill(accent, banner)
                kit.text(surface, msg, banner.center, (0, 0, 0), "l", "center")
            else:
                surface.fill((0, 0, 0, 200), banner)
                pygame.draw.rect(surface, accent, banner, 2)
                kit.text(surface, msg, banner.center, accent, "l", "center")

        # centre reticle
        kit.crosshair(surface, video.center, kit.dim(color), r=12, gap=5)

        # detections
        zr = controller.current_zoom_rect
        if zr.w and zr.h:
            sx, sy = video.width / zr.w, video.height / zr.h
            for det in controller.active_detections.values():
                box = det.get("box")
                if not box:
                    continue
                r = pygame.Rect(video.left + (box[0] - zr.x) * sx, video.top + (box[1] - zr.y) * sy,
                                (box[2] - box[0]) * sx, (box[3] - box[1]) * sy).clip(video)
                if r.width <= 2 or r.height <= 2:
                    continue
                label = f"{det.get('label', '')} {det.get('score', 0):.0%}"
                box_col = kit.INK if alert != "none" else (kit.AMBER if det.get("label") == "person" else color)
                kit.target_box(surface, r, box_col, t, label)

            # zoom inset: where the current view sits inside the full frame
            fw, fh = self.frame_size
            zoom = fw / max(zr.w, 1)
            if zoom > 1.05:
                inset = pygame.Rect(video.right - 98, video.bottom - 62, 88, 50)
                surface.fill((0, 0, 0, 200), inset)
                pygame.draw.rect(surface, kit.dim(color), inset, 1)
                ir = pygame.Rect(inset.left + zr.x / fw * inset.width, inset.top + zr.y / fh * inset.height,
                                 max(3, zr.w / fw * inset.width), max(3, zr.h / fh * inset.height))
                pygame.draw.rect(surface, accent, ir, 2)
                kit.text(surface, f"ZOOM x{zoom:.1f}", (inset.left, inset.top - 16), accent, "s")

        # last event snapshot, top-right corner of the video, for 30 s after an event
        snap = controller.snapshot_surface
        age = time.monotonic() - self.last_capture_t
        if snap is not None and self.last_capture_t and age < 30:
            sr = pygame.Rect(video.right - 138, video.top + 34, 128, 72)
            p = kit.ease(age, 0, 0.3)
            surface.blit(pygame.transform.smoothscale(snap, sr.size), sr)
            kit.brackets(surface, sr.inflate(6, 6), accent, arm=8, progress=p)
            kit.text(surface, "CAPTURE " + controller.last_event_time, (sr.left, sr.bottom + 4), accent, "xs")

        # telemetry strip
        y = video.bottom + 12
        x = video.left
        for label, ok, value in (("MQTT", mqtt_status.upper() == "CONNECTED", mqtt_status),
                                 ("FEED", has_video, video_status)):
            dot = pygame.Rect(x, y + 6, 8, 8)
            surface.fill(color if ok else kit.RED, dot) if ok or kit.blink(t, 2) else pygame.draw.rect(surface, kit.RED, dot, 1)
            r = kit.text(surface, label, (x + 14, y + 2), kit.dim(color), "s")
            r = kit.text(surface, str(value).upper()[:10], (r.right + 6, y), kit.INK, "m")
            x = r.right + 18
        r = kit.text(surface, "LAST", (x, y + 2), kit.dim(color), "s")
        last = f"{controller.last_event_time} {controller.target_label}".upper()
        r = kit.text(surface, last.strip() or "--", (r.right + 6, y), accent if alert != "none" else kit.INK, "m")
        spark = pygame.Rect(max(r.right + 18, video.right - 150), y + 2, video.right - max(r.right + 18, video.right - 150), 18)
        if spark.width > 30:
            kit.sparkline(surface, spark, list(self.activity), kit.dim(color), lo=0, hi=max(max(self.activity), 20))
        status = {"danger": "INTRUSION ALERT", "warning": "MOTION IN WATCH ZONE"}.get(alert, "PERIMETER SECURE")
        app.status_line = f"{status} // SOURCE FRIGATE NVR"
