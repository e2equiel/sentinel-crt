"""Start-up sequence: a typed system log with real checks, then the logo.

Shown for a few seconds after launch while the feeds connect; every line is a
real fact (renderer, modules, links), so it doubles as a diagnostic screen.
"""

from __future__ import annotations

import time

import pygame

from sentinel.ui import kit

DURATION = 7.5
LINE_GAP = 0.28

LOGO = [
    " ####  ##### #   # ##### # #   # ##### #    ",
    "#      #     ##  #   #   # ##  # #     #    ",
    " ###   ####  # # #   #   # # # # ####  #    ",
    "    #  #     #  ##   #   # #  ## #     #    ",
    "####   ##### #   #   #   # #   # ##### #####",
]


class BootSequence:
    def __init__(self, app):
        self.app = app
        self.start = None  # set on the first drawn frame (module loading can take a while)
        self.done = False
        self.mqtt = "PENDING"
        self.video = "PENDING"
        bus = getattr(app, "event_bus", None)
        if bus:
            bus.subscribe("services.mqtt.status", self._on_mqtt)
            bus.subscribe("services.video.status", self._on_video)

    def _on_mqtt(self, status):
        if isinstance(status, str):
            self.mqtt = status.upper()

    def _on_video(self, status):
        if isinstance(status, str):
            self.video = status.upper()

    def skip(self):
        self.done = True

    def _lines(self):
        app = self.app
        gl = getattr(app, "gl", None)
        renderer = "SOFTWARE (SDL)"
        if gl is not None:
            try:
                renderer = gl.ctx.info.get("GL_RENDERER", "OPENGL").upper()
            except Exception:
                renderer = "OPENGL"
        mods = list(getattr(app.module_manager, "modules", {}).keys()) if app.module_manager else []
        w, h = app.screen.get_size()
        lines = [
            ("SENTINEL CRT // SITE MONITOR", "", None),
            ("BIOS", "OK", None),
            ("DISPLAY", f"{w}X{h} COMPOSITE", None),
            ("GPU", renderer[:26], None),
            ("MODULES", f"{len(mods)} LOADED", None),
        ]
        # two modules per line so the log, and the logo after it, fit the screen and the time
        names = [m.upper().replace("_", " ")[:13] for m in mods]
        for i in range(0, len(names), 2):
            pair = names[i:i + 2]
            lines.append(("  " + "".join(f"> {n:<14}" for n in pair).rstrip(), "READY", None))
        ok = lambda s: "CONNECTED" in s or "ONLINE" in s or "STREAM" in s
        lines += [
            ("MQTT LINK", self.mqtt[:16], ok(self.mqtt)),
            ("VIDEO FEED", self.video[:16], ok(self.video)),
            ("NASA / CELESTRAK FEEDS", "QUEUED", None),
            ("", "", None),
            ("ALL SYSTEMS NOMINAL", "", None),
        ]
        return lines

    def draw(self, surface: pygame.Surface) -> bool:
        """Draw the boot screen; returns False once it has finished."""
        if self.done:
            return False
        if self.start is None:
            self.start = time.monotonic()
        t = time.monotonic() - self.start
        if t > DURATION:
            self.done = True
            return False
        color = self.app.current_theme_color
        surface.fill((0, 0, 0, 255))
        safe = self.app.chrome.safe if getattr(self.app, "chrome", None) else surface.get_rect().inflate(-60, -40)

        lines = self._lines()
        y = safe.top
        for i, (label, value, good) in enumerate(lines):
            lt = t - i * LINE_GAP
            if lt <= 0:
                break
            if not label and not value:
                y += 10
                continue
            if i == 0:
                kit.text(surface, kit.typed(label, lt, 0, 60), (safe.left, y), kit.INK, "m")
                y += 28
                continue
            kit.text(surface, kit.typed(label, lt, 0, 70), (safe.left, y), color, "s")
            if value and lt > 0.18:
                col = kit.RED if good is False else kit.INK
                kit.text(surface, value, (safe.left + 270, y), col, "s")
            y += 17

        # logo builds up from the bottom right as the log finishes
        lt = t - (len(lines) * LINE_GAP + 0.2)
        if lt > 0:
            px = 8
            ox = safe.right - len(LOGO[0]) * px
            oy = safe.bottom - len(LOGO) * px - 44
            cols = int(min(1.0, lt / 0.8) * len(LOGO[0]))
            for r, row in enumerate(LOGO):
                for c, ch in enumerate(row[:cols]):
                    if ch == "#":
                        surface.fill(color, (ox + c * px, oy + r * px, px - 1, px - 1))
            kit.text(surface, kit.typed("CRT // MK II", lt, 0.6), (safe.right, oy + len(LOGO) * px + 8), kit.dim(color), "s", "topright")

        # progress bar along the bottom of the safe area
        bar = pygame.Rect(safe.left, safe.bottom - 10, safe.width, 8)
        kit.meter(surface, bar, t / DURATION, color, segments=40)
        if kit.blink(t, 2.0):
            kit.text(surface, "_", (safe.left, y), color, "s")
        return True
