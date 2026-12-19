"""WATCH LOG screen: the last 24 hours of Frigate detections across all cameras.

A camera x hour activity matrix, a tally by object label, a scrolling log of
the latest events and a tinted snapshot of the most recent event. For
privacy, snapshots are only fetched for cameras listed in
``snapshot_cameras`` (default: the camera module's ``camera_name``); the
other cameras only contribute counts. Events are not cached on disk.
"""

from __future__ import annotations

import io
import threading
import time
from collections import Counter
from datetime import datetime
from typing import Dict, List, Optional

import numpy as np
import pygame
import requests

from sentinel.core import ScreenModule
from sentinel.ui import kit


def _tint(img: pygame.Surface, color, size) -> pygame.Surface:
    """Duotone like the camera screen: luminance mapped onto the theme colour."""
    img = pygame.transform.smoothscale(img.convert(24) if img.get_bitsize() != 24 else img, size)
    a = pygame.surfarray.array3d(img).astype(np.float32) / 255.0
    l = (a[..., 0] * 0.3 + a[..., 1] * 0.59 + a[..., 2] * 0.11)
    l = np.clip((l - 0.04) / 0.96, 0, 1) ** 1.35
    out = np.empty_like(a)
    for i in range(3):
        out[..., i] = l * color[i] * 0.85
    surf = pygame.Surface(size)
    pygame.surfarray.blit_array(surf, out.astype(np.uint8))
    return surf


class WatchModule(ScreenModule):
    slug = "watch"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.events: List[dict] = []
        self.updated = 0.0
        self.error: Optional[str] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.snap: Optional[pygame.Surface] = None
        self.snap_event: Optional[dict] = None
        self._snap_raw: Optional[bytes] = None
        self._snap_color = None

    # ------------------------------------------------------------ data
    def _host(self) -> str:
        cfg = self.config or {}
        host = cfg.get("frigate_host") or (self.app.core_settings.get("frigate_host") if self.app else "")
        return str(host or "")

    def _snapshot_cameras(self) -> List[str]:
        cfg = self.config or {}
        cams = cfg.get("snapshot_cameras")
        if cams is None:
            name = self.app.core_settings.get("camera_name") if self.app else None
            cams = [name] if name else []
        return list(cams)

    KEEP = ("id", "camera", "label", "start_time", "end_time", "zones", "has_snapshot")

    def _slim(self, e: dict) -> dict:
        out = {k: e.get(k) for k in self.KEEP}
        out["score"] = (e.get("data") or {}).get("top_score") or e.get("top_score") or 0
        return out

    def _get(self, host: str, **params) -> List[dict]:
        r = requests.get(f"http://{host}:5000/api/events", params={"limit": 500, **params}, timeout=10)
        r.raise_for_status()
        return [self._slim(e) for e in r.json() if e.get("label") and e.get("start_time")]

    def _poll(self):
        """First load pages back through 24 h; afterwards only the last 10 minutes are re-read."""
        by_id: Dict[str, dict] = {}
        backfilled = False
        while not self._stop.is_set():
            host = self._host()
            if host:
                try:
                    now = time.time()
                    if not backfilled:
                        before = now + 60
                        for _ in range(12):
                            page = self._get(host, after=int(now - 86400), before=before)
                            for e in page:
                                by_id[e["id"]] = e
                            if len(page) < 500:
                                break
                            before = min(e["start_time"] for e in page)
                        backfilled = True
                    else:
                        for e in self._get(host, after=int(now - 600)):
                            by_id[e["id"]] = e
                    for k in [k for k, e in by_id.items() if e["start_time"] < now - 86400]:
                        del by_id[k]
                    evs = list(by_id.values())
                    with self._lock:
                        self.events = evs
                        self.updated = now
                        self.error = None
                    self._fetch_snapshot(host, evs)
                except Exception as exc:  # pragma: no cover - network
                    self.error = str(exc)[:60]
            self._stop.wait(float((self.config or {}).get("refresh_seconds", 60)))

    def _fetch_snapshot(self, host: str, evs: List[dict]):
        allowed = set(self._snapshot_cameras())
        latest = next((e for e in sorted(evs, key=lambda e: -e["start_time"])
                       if e.get("camera") in allowed and e.get("has_snapshot")), None)
        if not latest or (self.snap_event and self.snap_event.get("id") == latest.get("id")):
            return
        try:
            r = requests.get(f"http://{host}:5000/api/events/{latest['id']}/snapshot.jpg",
                             params={"crop": 1, "h": 240}, timeout=8)
            r.raise_for_status()
            with self._lock:
                self._snap_raw = r.content
                self.snap_event = latest
                self.snap = None
        except Exception:  # pragma: no cover - network
            pass

    def on_load(self) -> None:
        threading.Thread(target=self._poll, daemon=True, name="watch-log").start()

    def on_unload(self) -> None:
        self._stop.set()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // WATCH LOG"

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        cr = app.content_rect
        with self._lock:
            evs = list(self.events)
            raw = self._snap_raw
            snap_ev = self.snap_event
        if not evs:
            msg = "NO FRIGATE HOST CONFIGURED" if not self._host() else (self.error or "QUERYING FRIGATE...")
            kit.text(surface, kit.typed(msg.upper(), t, 0.3), cr.center, color, "m", "center")
            return
        now = time.time()

        # ---- activity matrix (cameras x last 24 hours), aggregated only when data or the minute changes
        key = (self.updated, int(now // 60))
        if getattr(self, "_agg_key", None) != key:
            counts: Dict[str, np.ndarray] = {}
            for e in evs:
                h = int((now - e["start_time"]) // 3600)
                if 0 <= h < 24:
                    counts.setdefault(e["camera"], np.zeros(24, int))[23 - h] += 1
            self._agg = (counts, Counter(e["label"] for e in evs),
                         sorted(evs, key=lambda e: -e["start_time"])[:24])
            self._agg_key = key
        counts, tally, recent = self._agg
        cams = sorted(counts, key=lambda c: -counts[c].sum())[:8]
        mx = pygame.Rect(cr.left, cr.top + 14, cr.width - 226, 20 + len(cams) * 18)
        kit.text(surface, "ACTIVITY // LAST 24 H", (mx.left, cr.top), kit.dim(color), "xs")
        label_w = 104
        cell = (mx.width - label_w) / 24
        for row, cam in enumerate(cams):
            y = mx.top + row * 18
            if kit.ease(t, 0.1 + row * 0.06, 0.2) <= 0:
                break
            kit.text(surface, cam.upper().replace("_", " ")[:12], (mx.left, y + 1), color, "xs")
            peak = max(1, int(counts[cam].max()))
            for col in range(24):
                n = counts[cam][col]
                x = int(mx.left + label_w + col * cell)
                w = max(2, int(cell) - 2)
                if n == 0:
                    surface.fill(kit.faint(color), (x + w // 2, y + 7, 2, 2))
                else:
                    f = n / peak  # relative to this camera's busiest hour
                    shade = kit.INK if f > 0.7 else color if f > 0.3 else kit.dim(color)
                    hgt = 4 + int(10 * f ** 0.5)
                    surface.fill(shade, (x, y + 8 - hgt // 2, w, hgt))
            total = int(counts[cam].sum())
            kit.text(surface, str(total), (mx.right + 8, y + 1), kit.INK, "xs")
        # hour labels and the "now" cursor
        base = mx.top + len(cams) * 18 + 2
        for col in range(0, 24, 3):
            hr = datetime.fromtimestamp(now - (23 - col) * 3600).strftime("%H")
            kit.text(surface, hr, (mx.left + label_w + col * cell + cell / 2, base), kit.faint(color), "xs", "midtop")
        sweep = mx.left + label_w + 24 * cell + 2
        pygame.draw.line(surface, kit.AMBER, (sweep, mx.top - 4), (sweep, base), 1)

        # ---- label tally
        ty = base + 22
        kit.text(surface, "OBJECTS", (cr.left, ty), kit.dim(color), "xs")
        ty += 14
        top = tally.most_common(5)
        biggest = max((n for _, n in top), default=1)
        bar_x = cr.left + 96
        bar_w = mx.width - 140
        for i, (label, n) in enumerate(top):
            if kit.ease(t, 0.5 + i * 0.07, 0.2) <= 0:
                break
            kit.text(surface, label.upper().replace("_", " ")[:12], (cr.left, ty), color, "s")
            frac = n / biggest * kit.ease(t, 0.5 + i * 0.07, 0.6)
            kit.meter(surface, pygame.Rect(bar_x, ty + 3, bar_w, 10), frac, kit.AMBER if label == "person" else color, 24)
            kit.text(surface, str(n), (bar_x + bar_w + 8, ty), kit.INK, "s")
            ty += 18

        # ---- event log (newest first)
        log_top = ty + 8
        kit.rule(surface, cr.left, mx.right, log_top - 4, kit.faint(color))
        rows = max(0, (cr.bottom - log_top) // 14)
        for i, e in enumerate(recent[:rows]):
            if kit.ease(t, 0.8 + i * 0.05, 0.1) <= 0:
                break
            ts = datetime.fromtimestamp(e["start_time"]).strftime("%H:%M")
            cam = e["camera"].upper().replace("_", " ")[:12]
            label = e["label"].upper().replace("_", " ")[:10]
            zs = [z.upper().replace("_", " ") for z in (e.get("zones") or [])]
            zone = zs[0] + (f" +{len(zs) - 1}" if len(zs) > 1 else "") if zs else ""
            score = e.get("score") or 0
            live = e.get("end_time") is None
            line = f"{ts}  {cam:<12}  {label:<10} {score * 100:3.0f}%  {zone[:8 if live else 14]}"
            kit.text(surface, line, (cr.left, log_top + i * 14), kit.INK if live or i == 0 else kit.dim(color) if i > 2 else color, "xs")
            if live and kit.blink(t, 2):
                kit.text(surface, "ACTIVE", (mx.right, log_top + i * 14), kit.AMBER, "xs", "topright")

        # ---- latest snapshot (allowed cameras only)
        panel = pygame.Rect(cr.right - 186, cr.top, 186, cr.height)
        body = kit.panel(surface, panel, "LAST CONTACT", color, t, code="FRIGATE")
        if raw and (self.snap is None or self._snap_color != color):
            try:
                img = pygame.image.load(io.BytesIO(raw))
                w = body.width
                h = min(int(w * img.get_height() / img.get_width()), 150)
                self.snap = _tint(img, color, (w, h))
                self._snap_color = color
            except Exception:
                self.snap = None
                self._snap_raw = None
        y = body.top
        if self.snap is not None and snap_ev:
            surface.blit(self.snap, (body.left, y))
            r = pygame.Rect(body.left, y, *self.snap.get_size())
            kit.brackets(surface, r, kit.AMBER, 8, 2)
            y = r.bottom + 6
            kit.text(surface, snap_ev["label"].upper(), (body.left, y), kit.AMBER, "m")
            y += 22
            age = int(now - snap_ev["start_time"])
            ago = f"{age // 60} MIN AGO" if age < 3600 else f"{age // 3600} H AGO"
            y = kit.kv(surface, body.left, y, body.width, "CAMERA", snap_ev["camera"].upper()[:12], color, size="s")
            y = kit.kv(surface, body.left, y, body.width, "SEEN", ago, color, size="s")
        else:
            kit.text(surface, "NO SNAPSHOT", (body.centerx, body.top + 60), kit.faint(color), "s", "midtop")
            y = body.top + 150
        # totals
        y += 8
        people = tally.get("person", 0)
        y = kit.kv(surface, body.left, y, body.width, "EVENTS 24H", str(len(evs)), color, size="s")
        y = kit.kv(surface, body.left, y, body.width, "PEOPLE", str(people), color, kit.AMBER if people else kit.INK, "s")
        y = kit.kv(surface, body.left, y, body.width, "CAMERAS", str(len(counts)), color, size="s")

        busiest = max(counts, key=lambda c: counts[c].sum()).upper() if counts else "--"
        app.status_line = f"{len(evs)} DETECTIONS 24H // BUSIEST {busiest[:10]}"
