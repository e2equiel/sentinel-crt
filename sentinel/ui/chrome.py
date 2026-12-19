"""App chrome: the header and footer shared by every screen.

Header:  SENTINEL  [03] AIRSPACE  ...............  ▪MQTT ▪CAM ▪NET  01:14:22
Footer:  > status line typed by the active module      ● ○ ○ ○  ▮▮▮▯▯ next
"""

from __future__ import annotations

import time
from typing import Optional

import pygame

from . import kit

SECTION_CODES = {
    "camera": "01", "radar": "02", "neo_tracker": "03", "eonet_globe": "04", "orbital": "05", "space_weather": "06", "meteo": "07", "sky": "08", "launch": "09", "watch": "10", "pulse": "11", "home": "12", "dsn": "13", "orrery": "14", "world": "15", "face": "16",
}


class Chrome:
    HEADER_H = 30
    FOOTER_H = 20

    def __init__(self, app):
        self.app = app
        self.status = {"MQTT": False, "CAM": False, "NET": True}
        self.section_start = time.monotonic()
        self._section: Optional[str] = None
        bus = app.event_bus
        bus.subscribe("services.mqtt.status", self._on_mqtt)
        bus.subscribe("services.video.status", self._on_video)

    # ---------------------------------------------------------------- state
    def _on_mqtt(self, value):
        self.status["MQTT"] = str(value).upper() == "CONNECTED"

    def _on_video(self, value):
        self.status["CAM"] = str(value).upper() in ("ONLINE", "CONNECTED", "STREAMING")

    @property
    def safe(self) -> pygame.Rect:
        cfg = self.app.core_settings
        w, h = self.app.screen.get_size()
        # Defaults measured on the living-room CRT through the HDMI/AV converter.
        mx = int(cfg.get("safe_margin_x", 36))
        top = int(cfg.get("safe_margin_y", 20))
        bottom = int(cfg.get("safe_margin_bottom", 34))
        return pygame.Rect(mx, top, w - 2 * mx, h - top - bottom)

    @property
    def content_rect(self) -> pygame.Rect:
        s = self.safe
        return pygame.Rect(s.left, s.top + self.HEADER_H + 6, s.width,
                           s.height - self.HEADER_H - self.FOOTER_H - 12)

    def section_time(self) -> float:
        """Seconds since the current screen appeared (drives intro animations)."""
        return time.monotonic() - self.section_start

    def _section_name(self) -> str:
        title = getattr(self.app, "header_title_text", "") or ""
        return (title.split("//")[-1] if "//" in title else title).strip().upper()

    # ---------------------------------------------------------------- draw
    def draw(self, surface: pygame.Surface):
        app = self.app
        current = app.module_manager.current_screen if app.module_manager else None
        if current != self._section:
            self._section = current
            self.section_start = time.monotonic()
        t = self.section_time()
        color = app.current_theme_color
        s = self.safe
        now = time.localtime()

        # ---- header
        y = s.top
        r = kit.text(surface, "SENTINEL", (s.left, y), kit.INK, "l")
        code = SECTION_CODES.get(current or "", "00")
        x = r.right + 14
        box = pygame.Rect(x, y + 5, 30, 20)
        surface.fill(color, box)
        kit.text(surface, code, box.center, (0, 0, 0), "m", "center")
        kit.text(surface, kit.typed(self._section_name(), t, 0.15, 40), (box.right + 8, y + 3), color, "l")

        clock = time.strftime("%H:%M:%S", now)
        cr = kit.text(surface, clock, (s.right, y), kit.INK, "l", "topright")
        sx = cr.left - 16
        for name in reversed(list(self.status)):
            on = self.status[name]
            lr = kit.text(surface, name, (sx, y + 8), color if on else kit.faint(color), "xs", "topright")
            dot = pygame.Rect(lr.left - 10, y + 12, 6, 6)
            if on:
                surface.fill(color, dot)
            else:
                pygame.draw.rect(surface, kit.dim(color), dot, 1)
            sx = dot.left - 10

        line_y = y + self.HEADER_H
        kit.rule(surface, s.left, s.right, line_y, kit.faint(color), 1.0, 2)
        # a short bright segment sweeping along the rule: the "alive" indicator
        span = s.width - 60
        px = s.left + int((time.monotonic() * 60) % span)
        surface.fill(color, (px, line_y - 1, 60, 2))

        # ---- footer
        fy = s.bottom - self.FOOTER_H + 4
        kit.rule(surface, s.left, s.right, fy - 6, kit.faint(color), 1.0, 2)

        mm = app.module_manager
        cycle = list(getattr(mm, "_idle_cycle", []) or []) if mm else []
        rx = s.right
        if cycle and current in cycle:
            dwell = float(getattr(mm, "_idle_dwell", 0) or 0)
            timer = float(getattr(mm, "_idle_timer", 0) or 0)
            if dwell > 0:
                bar = pygame.Rect(rx - 60, fy + 5, 60, 6)
                kit.meter(surface, bar, 1 - timer / dwell, kit.dim(color), segments=10)
                rx = bar.left - 10
            for name in reversed(cycle):
                d = pygame.Rect(rx - 8, fy + 4, 8, 8)
                if name == current:
                    surface.fill(color, d)
                else:
                    pygame.draw.rect(surface, kit.dim(color), d, 1)
                rx = d.left - 6
        date = time.strftime("%d %b %Y", now).upper()
        msg = "> " + (getattr(app, "status_line", "") or "ALL SYSTEMS NOMINAL").upper()
        room = rx - 10 - s.left
        if kit.text_width(msg, "s") + kit.text_width(date, "s") + 16 <= room:
            kit.text(surface, date, (rx - 10, fy), kit.faint(color), "s", "topright")
        else:
            while len(msg) > 4 and kit.text_width(msg, "s") > room:  # no room for the date: header has the clock
                msg = msg[:-1]
        kit.text(surface, kit.typed(msg, t, 0.3, 50), (s.left, fy), kit.dim(color), "s")
