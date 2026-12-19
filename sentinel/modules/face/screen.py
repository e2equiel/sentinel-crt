"""Face: the house assistant, a head assembled from pieces of public-domain portraits.

It appears when Frigate sees a person on ``track_camera`` (the camera on top
of the TV), turns its head and eyes toward them and greets them. Anything
published as text on the MQTT ``say_topic`` (``sentinel/face/say`` by default)
is "spoken": the mouth follows the letters, the expression follows what the
sentence says, and the words are typed out as subtitles.
"""

from __future__ import annotations

import math
import random
import time
from typing import Optional

import pygame

from sentinel.core import ScreenModule
from sentinel.ui import kit

from .rig import EXPRESSIONS, GREETINGS, MAX_CELLS, FaceRig, Speech, ease_toward, expression_for

try:  # OpenGL stack
    from .render import FaceRenderer
except Exception:  # pragma: no cover - SDL-only installs
    FaceRenderer = None

PANEL_W = 196


class FaceModule(ScreenModule):
    slug = "face"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.rig = FaceRig()
        self.renderer = None
        self.rng = random.Random()
        self.speech: Optional[Speech] = None
        self.expr = dict(EXPRESSIONS["neutral"])
        self.expr_name = "neutral"
        self.gaze = [0.0, 0.0]          # eyes, fast
        self.head = [0.0, 0.0]          # yaw/pitch drivers, slow
        self.target = (0.0, 0.0)
        self.person_box = None
        self.person_seen = 0.0
        self.person_ids: set = set()
        self.present = False
        self.wander_next = 0.0
        self.blink_at = time.monotonic() + 2.0
        self.blink_lag = 0.07
        self.reveal_t0 = time.monotonic()
        self.reveal_delay = [0.0] * MAX_CELLS
        self.tear_until = 0.0
        self.tear_next = time.monotonic() + 5.0
        self._subs = []

    # ------------------------------------------------------------------ config
    def _cfg(self, key, default):
        return (self.config or {}).get(key, default)

    # ------------------------------------------------------------------ lifecycle
    def on_load(self) -> None:
        bus = getattr(self.app, "event_bus", None)
        if bus:
            self._subs = [("services.mqtt.detection", bus.subscribe("services.mqtt.detection", self._on_detection)),
                          ("services.mqtt.say", bus.subscribe("services.mqtt.say", self._on_say))]
        self._new_face()

    def on_unload(self) -> None:
        bus = getattr(self.app, "event_bus", None)
        if bus:
            for ev, h in self._subs:
                bus.unsubscribe(ev, h)
        self._subs = []

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // ASSISTANT"

    def _new_face(self):
        """Cut a new patchwork and stitch it in cell by cell, features last."""
        self.rig.assemble()
        self.reveal_t0 = time.monotonic()
        order = list(range(self.rig.n_cells()))
        self.rng.shuffle(order)
        order.sort(key=lambda i: self.rig.cell_kind[i] != "fill")
        self.reveal_delay = [0.0] * MAX_CELLS
        for rank, i in enumerate(order):
            self.reveal_delay[i] = 0.25 + rank * 0.07 + self.rng.uniform(0, 0.05)

    # ------------------------------------------------------------------ inputs
    def _on_detection(self, payload) -> None:
        if not isinstance(payload, dict):
            return
        after = payload.get("after") or {}
        if after.get("camera") != self._cfg("track_camera", "ingreso") or after.get("label") != "person":
            return
        oid = after.get("id")
        if payload.get("type") == "end":
            self.person_ids.discard(oid)
            return
        box = after.get("box")
        if box and len(box) == 4:
            self.person_ids.add(oid)
            self.person_box = tuple(float(v) for v in box)
            self.person_seen = time.monotonic()

    def _on_say(self, payload) -> None:
        if isinstance(payload, dict):
            text, expr = str(payload.get("text") or ""), payload.get("expression")
        else:
            text, expr = str(payload or ""), None
        self.say(text, expr)

    def say(self, text: str, expression: Optional[str] = None) -> None:
        text = " ".join(text.split()).upper()[:220]
        if not text:
            return
        name = expression if expression in EXPRESSIONS else expression_for(text)
        self.speech = Speech(text, time.monotonic(), name)

    # ------------------------------------------------------------------ update
    def update(self, dt: float) -> None:
        now = time.monotonic()
        timeout = float(self._cfg("present_timeout", 12))
        was = self.present
        self.present = self.person_box is not None and now - self.person_seen < timeout
        if self.present:
            self.report_state("present", metadata={"camera": self._cfg("track_camera", "ingreso")}, expires_in=timeout)
            if not was:
                self._new_face()
                self.say(self.rng.choice(GREETINGS))
        elif was:
            self.report_state(None)
        if self.speech and self.speech.done(now):
            self.speech = None

        # where to look
        if self.present and self.person_box:
            fw, fh = self._cfg("track_resolution", [1920, 1088])
            x0, y0, x1, y1 = self.person_box
            cx, hy = (x0 + x1) / 2 / fw, (y0 + (y1 - y0) * 0.12) / fh
            gx = 2 * cx - 1
            if self._cfg("mirror", True):
                gx = -gx  # the camera sits on the TV looking out: image-left is the face's left
            self.target = (max(-1, min(1, gx * 1.2)), max(-1, min(1, (1 - 2 * hy) * 0.8 + 0.1)))
        elif now > self.wander_next:
            self.wander_next = now + self.rng.uniform(1.2, 3.5)
            self.target = (self.rng.uniform(-0.8, 0.8), self.rng.uniform(-0.4, 0.5))
        k_eye, k_head = 1 - math.exp(-dt / 0.09), 1 - math.exp(-dt / 0.7)
        for i in (0, 1):
            self.gaze[i] += (self.target[i] - self.gaze[i]) * k_eye
            self.head[i] += (self.target[i] - self.head[i]) * k_head

        # expression
        if self.speech:
            name = self.speech.expression
        elif not self.present and int(now / 9) % 3 == 2:
            name = "thinking"
        else:
            name = "neutral"
        self.expr_name = name
        self.expr = ease_toward(self.expr, EXPRESSIONS[name], dt, 0.22)

        # blinks: the right eye lags a little behind the left one
        if now > self.blink_at + 0.4:
            self.blink_at = now + self.rng.uniform(2.0, 6.0)
            self.blink_lag = self.rng.uniform(0.03, 0.14)

        # borrowed patches flicker, holes open, and now and then the frame tears
        self.rig.tick(now)
        if now > self.tear_next:
            self.tear_until = now + self.rng.uniform(0.06, 0.2)
            self.tear_next = now + self.rng.uniform(3.0, 9.0)

    def _blink(self, now, lag=0.0) -> float:
        x = (now - self.blink_at - lag) / 0.16
        return max(0.0, 1.0 - abs(x * 2 - 1)) if 0 <= x <= 1 else 0.0

    # ------------------------------------------------------------------ draw
    def _face_rect(self) -> pygame.Rect:
        cr = self.app.content_rect
        return pygame.Rect(cr.left, cr.top, cr.width - PANEL_W - 8, cr.height - 52)

    def render_gl(self, gl) -> bool:  # pragma: no cover - OpenGL rendering
        if FaceRenderer is None or self.app is None:
            return False
        if self.renderer is None:
            self.renderer = FaceRenderer(gl)
        now = time.monotonic()
        mouth = self.speech.shape(now) if self.speech else (0.0, 1.0)
        e = self.expr
        pose = {
            "yaw": self.head[0] * 0.42,
            "pitch": -self.head[1] * 0.22,
            "roll": e["roll"] + math.sin(now * 0.6) * 0.015,
            # the shader's v axis points down
            "gaze": (self.gaze[0] - self.head[0] * 0.5, -(self.gaze[1] - self.head[1] * 0.5)),
            "blink_l": self._blink(now),
            "blink_r": self._blink(now, self.blink_lag),
            "expr": e,
            "mouth": mouth,
        }
        since = now - self.reveal_t0
        cell_on = [min(1.0, max(0.0, (since - d) / 0.45)) for d in self.reveal_delay]
        tear = 1.0 if now < self.tear_until else 0.0
        self.renderer.draw(gl, self._face_rect(), self.app.screen.get_size(), self.app.current_theme_color, pose,
                           self.rig, self.rig.faces_now(now), cell_on, tear, float(int(now * 20) % 97))
        return True

    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if app is None:
            return
        color, t, cr = app.current_theme_color, app.section_time, app.content_rect
        now = time.monotonic()
        face = self._face_rect()
        kit.brackets(surface, face, kit.dim(color), arm=14, progress=kit.ease(t, 0, 0.4))
        if self.renderer is None:
            kit.text(surface, "NO 3D RENDERER", face.center, color, "m", "center")

        # subtitles under the face
        sub = pygame.Rect(cr.left, face.bottom + 6, face.width, cr.bottom - face.bottom - 6)
        if self.speech:
            words = self.speech.visible_text(now)
            lines, line = [], ""
            for w in words.split(" "):
                if kit.text_width((line + " " + w).strip(), "m") > sub.width - 8:
                    lines.append(line)
                    line = w
                else:
                    line = (line + " " + w).strip()
            lines.append(line)
            for i, ln in enumerate(lines[-2:]):
                kit.text(surface, ln, (sub.centerx, sub.top + i * 22), kit.INK, "m", "midtop")

        # panel: how this face was put together
        panel = pygame.Rect(cr.right - PANEL_W, cr.top, PANEL_W, cr.height)
        body = kit.panel(surface, panel, "ASSISTANT", color, t, code="FACE BUILD 0.4")
        y = body.top
        state = "LOCKED ON" if self.present else "SEARCHING"
        kit.text(surface, state, (body.left, y), kit.AMBER if self.present else color, "l")
        y += 32
        y = kit.kv(surface, body.left, y, body.width, "EXPRESSION", self.expr_name.upper(), color, size="s")
        y = kit.kv(surface, body.left, y, body.width, "GAZE",
                   f"{self.gaze[0]:+.2f} {self.gaze[1]:+.2f}", color, size="s")
        y += 10
        kit.text(surface, "RECONSTRUCTED FROM", (body.left, y), kit.dim(color), "xs")
        y += 16
        for i, (lab, src) in enumerate(self.rig.credits()):
            if kit.ease(t, 0.3 + i * 0.12, 0.2) <= 0:
                break
            kit.text(surface, lab, (body.left, y), kit.dim(color), "xs")
            kit.text(surface, src, (body.right, y), color, "xs", "topright")
            y += 15
        y += 8
        kit.text(surface, "SOURCES: PUBLIC DOMAIN", (body.left, y), kit.faint(color), "xs")
        kit.text(surface, "COMMONS.WIKIMEDIA.ORG", (body.left, y + 14), kit.faint(color), "xs")

        if self.present:
            app.status_line = f"PERSON IN FRONT OF THE SCREEN // EXPRESSION {self.expr_name.upper()}"
        else:
            app.status_line = "WAITING FOR SOMEONE // FACE ASSEMBLED FROM PUBLIC-DOMAIN PORTRAITS"
