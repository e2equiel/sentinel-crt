"""HOME screen: the house as a blueprint, live from Home Assistant.

Rooms are drawn as a schematic floor plan from ``rooms`` in the module
settings (grid ``rect: [x, y, w, h]``), each with temperature, humidity,
lights, motion and climate. One ``/api/states`` request every
``refresh_seconds`` feeds everything. The room map and the token live in
``settings/modules/home.yaml`` (gitignored), never in the repository.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from typing import Dict, List, Optional

import pygame
import requests

from sentinel.core import ScreenModule
from sentinel.ui import kit

GRID_W, GRID_H = 10, 10


def _num(state: Optional[dict]) -> Optional[float]:
    try:
        return float(state["state"])
    except (TypeError, KeyError, ValueError):
        return None


def _on(state: Optional[dict]) -> bool:
    return bool(state) and state.get("state") in ("on", "open", "detected", "home")


def _since(state: Optional[dict]) -> Optional[float]:
    try:
        return datetime.fromisoformat(state["last_changed"]).timestamp()
    except (TypeError, KeyError, ValueError):
        return None


def _bulb(surface, c, on, color, r=5):
    x, y = c
    if on:
        pygame.draw.circle(surface, kit.AMBER, c, r)
        for k in range(8):
            import math
            a = k * math.pi / 4
            pygame.draw.line(surface, kit.AMBER, (x + math.cos(a) * (r + 2), y + math.sin(a) * (r + 2)),
                             (x + math.cos(a) * (r + 4), y + math.sin(a) * (r + 4)), 1)
    else:
        pygame.draw.circle(surface, kit.dim(color), c, r, 1)


class HomeModule(ScreenModule):
    slug = "home"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.states: Dict[str, dict] = {}
        self.updated = 0.0
        self.error: Optional[str] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ data
    def _wanted(self) -> set:
        cfg = self.config or {}
        ids = set(v for v in (cfg.get("summary") or {}).values() if v)
        for room in cfg.get("rooms") or []:
            for k in ("temperature", "humidity", "climate"):
                if room.get(k):
                    ids.add(room[k])
            for k in ("lights", "motion", "doors"):
                ids.update(room.get(k) or [])
        return ids

    def _fetch(self) -> List[dict]:
        cfg = self.config or {}
        if cfg.get("states_file"):  # development fixture
            with open(cfg["states_file"]) as fh:
                return json.load(fh)
        r = requests.get(f"{cfg['ha_url'].rstrip('/')}/api/states",
                         headers={"Authorization": f"Bearer {cfg['ha_token']}"}, timeout=8)
        r.raise_for_status()
        return r.json()

    def _poll(self):
        while not self._stop.is_set():
            try:
                wanted = self._wanted()
                states = {s["entity_id"]: s for s in self._fetch() if s.get("entity_id") in wanted}
                with self._lock:
                    self.states = states
                    self.updated = time.time()
                    self.error = None
            except Exception as exc:  # pragma: no cover - network
                # never echo the token: report only the exception type and status
                self.error = type(exc).__name__.upper()
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    self.error = f"HTTP {exc.response.status_code}"
            self._stop.wait(float((self.config or {}).get("refresh_seconds", 10)))

    def _configured(self) -> bool:
        cfg = self.config or {}
        return bool(cfg.get("states_file") or (cfg.get("ha_url") and cfg.get("ha_token")))

    def on_load(self) -> None:
        if self._configured():
            threading.Thread(target=self._poll, daemon=True, name="home-states").start()

    def on_unload(self) -> None:
        self._stop.set()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // HOME"

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        cr = app.content_rect
        cfg = self.config or {}
        if not self._configured():
            kit.text(surface, kit.typed("HOME ASSISTANT NOT CONFIGURED", t, 0.2), (cr.centerx, cr.centery - 14), color, "m", "center")
            kit.text(surface, "SET HA_URL AND HA_TOKEN IN SETTINGS/MODULES/HOME.YAML", (cr.centerx, cr.centery + 10), kit.dim(color), "xs", "center")
            return
        with self._lock:
            st = dict(self.states)
            err = self.error
        if not st:
            kit.text(surface, kit.typed(f"LINKING HOME ASSISTANT... {err or ''}", t, 0.2), cr.center, color, "m", "center")
            return
        now = time.time()

        # ---- blueprint
        plan = pygame.Rect(cr.left, cr.top + 4, cr.width - 200, cr.height - 8)
        gx, gy = plan.width / GRID_W, plan.height / GRID_H
        # faint construction grid
        for i in range(GRID_W + 1):
            x = int(plan.left + i * gx)
            for y in range(plan.top, plan.bottom, 4):
                surface.fill(kit.faint(color), (x, y, 1, 1))
        rooms = cfg.get("rooms") or []
        lights_on: List[str] = []
        moving: List[str] = []
        for i, room in enumerate(rooms):
            x, y, w, h = room.get("rect", [0, 0, 2, 2])
            r = pygame.Rect(int(plan.left + x * gx) + 2, int(plan.top + y * gy) + 2, int(w * gx) - 4, int(h * gy) - 4)
            p = kit.ease(t, 0.1 + i * 0.08, 0.35)
            if p <= 0:
                continue
            outdoor = room.get("outdoor", False)
            motion = any(_on(st.get(e)) for e in room.get("motion") or [])
            lit = [e for e in room.get("lights") or [] if _on(st.get(e))]
            if lit:
                lights_on.append(room["name"])
                surface.fill(kit.scale(kit.AMBER, 0.12), r)
            if motion:
                moving.append(room["name"])
            wall = kit.AMBER if motion and kit.blink(t, 2) else (kit.dim(color) if outdoor else color)
            if outdoor:
                for xx in range(r.left, r.right, 8):
                    surface.fill(wall, (xx, r.top, 4, 2))
                    surface.fill(wall, (xx, r.bottom - 2, 4, 2))
            else:
                # walls drawn as they "construct" during the intro
                pts = [r.topleft, r.topright, r.bottomright, r.bottomleft, r.topleft]
                per = 2 * (r.width + r.height) * p
                for a, b in zip(pts, pts[1:]):
                    seg = abs(b[0] - a[0]) + abs(b[1] - a[1])
                    if per <= 0:
                        break
                    f = min(1.0, per / seg)
                    pygame.draw.line(surface, wall, a, (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), 2)
                    per -= seg
            kit.text(surface, room["name"], (r.left + 6, r.top + 4), kit.dim(color) if outdoor else color, "xs")
            temp = _num(st.get(room.get("temperature")))
            hum = _num(st.get(room.get("humidity")))
            if temp is not None and p >= 1:
                big = "l" if r.height > 70 and r.width > 90 else "m"
                tcol = kit.AMBER if temp >= 27 else kit.INK
                tr = kit.text(surface, f"{temp:.1f}", (r.left + 6, r.top + 16), tcol, big)
                kit.text(surface, "C", (tr.right + 2, tr.top + 2), kit.dim(color), "xs")
                if hum is not None:
                    kit.text(surface, f"{hum:.0f}% RH", (r.left + 6, tr.bottom - 2), kit.dim(color), "xs")
            # icons along the bottom of the room
            ix = r.left + 10
            iy = r.bottom - 10
            for e in room.get("lights") or []:
                _bulb(surface, (ix, iy), _on(st.get(e)), color)
                ix += 16
            if motion:
                pygame.draw.circle(surface, kit.AMBER, (r.right - 10, r.top + 10), 4)
                rr = 4 + int((t * 12) % 10)
                pygame.draw.circle(surface, kit.AMBER, (r.right - 10, r.top + 10), rr, 1)
            clim = st.get(room.get("climate")) if room.get("climate") else None
            if clim and clim.get("state") not in (None, "off", "unavailable") and r.height > 50:
                target = (clim.get("attributes") or {}).get("temperature")
                mode = clim["state"].upper()
                txt = f"{mode} {float(target):.0f}" if target not in (None, "") else mode
                kit.text(surface, f"AC {txt}", (r.right - 6, r.bottom - 16), kit.INK, "xs", "topright")

        # ---- side panel
        panel = pygame.Rect(cr.right - 190, cr.top, 190, cr.height)
        body = kit.panel(surface, panel, "HABITAT", color, t, code="HASS")
        summ = cfg.get("summary") or {}
        y = body.top
        tin = _num(st.get(summ.get("temperature")))
        hin = _num(st.get(summ.get("humidity")))
        tout = _num(st.get(summ.get("outside_temperature")))
        if tin is not None:
            kit.text(surface, "INSIDE AVERAGE", (body.left, y), kit.dim(color), "xs")
            r = kit.text(surface, f"{tin:.1f}", (body.left, y + 10), kit.INK, "xl")
            kit.text(surface, "C", (r.right + 2, r.top + 6), color, "s")
            if hin is not None:
                kit.text(surface, f"{hin:.0f}% RH", (body.right, y + 16), color, "s", "topright")
            y += 50
        if tout is not None and tin is not None:
            d = tout - tin
            y = kit.kv(surface, body.left, y, body.width, "OUTSIDE", f"{tout:.1f} C", color, size="s")
            y = kit.kv(surface, body.left, y, body.width, "DELTA", f"{d:+.1f} C", color, kit.AMBER if abs(d) > 6 else kit.INK, "s")
        kit.rule(surface, body.left, body.right, y + 2, kit.faint(color))
        y += 8
        y = kit.kv(surface, body.left, y, body.width, "LIGHTS ON", str(len(lights_on)), color, kit.AMBER if lights_on else kit.INK, "s")
        for name in lights_on[:3]:
            kit.text(surface, f"> {name}", (body.left + 6, y), kit.AMBER, "xs")
            y += 12
        y = kit.kv(surface, body.left, y + 2, body.width, "MOTION", str(len(moving)), color, kit.AMBER if moving else kit.INK, "s")
        for name in moving[:3]:
            kit.text(surface, f"> {name}", (body.left + 6, y), kit.AMBER, "xs")
            y += 12
        # climate units
        clims = [(room["name"], st.get(room["climate"])) for room in rooms if room.get("climate") and st.get(room["climate"])]
        if clims:
            y += 4
            kit.text(surface, "CLIMATE", (body.left, y), kit.dim(color), "xs")
            y += 12
            for name, c in clims:
                a = c.get("attributes") or {}
                val = c["state"].upper()
                if a.get("temperature") not in (None, ""):
                    val += f" > {float(a['temperature']):.0f}"
                y = kit.kv(surface, body.left, y, body.width, name[:10], val, color, kit.INK if c["state"] != "off" else kit.faint(color), "xs")
        age = int(now - self.updated) if self.updated else 0
        kit.text(surface, f"SYNC {age}S AGO" if not err else f"LINK {err}", (body.left, body.bottom - 12),
                 kit.faint(color) if not err else kit.RED, "xs")

        parts = [f"INSIDE {tin:.1f}C" if tin is not None else "", f"OUTSIDE {tout:.1f}C" if tout is not None else ""]
        app.status_line = " // ".join(p for p in parts if p) or "HOME ASSISTANT"
