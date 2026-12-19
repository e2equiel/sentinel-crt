#!/usr/bin/env python3
"""Run the app windowed, show each module for a few seconds and save a PNG.

Usage: python scripts/capture_screens.py [--out DIR] [--seconds N] [module ...]
Radar gets a few demo flights injected so it has something to draw.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from sentinel_crt import SentinelApp  # noqa: E402


def demo_flights(lat: float, lon: float):
    out = []
    for i, (cs, d_km, brg, alt, spd, trk) in enumerate([
        ("ARG1452", 4.5, 40, 3500, 250, 220), ("LAN4021", 9.0, 150, 9800, 290, 10),
        ("AEP777", 12.0, 260, 1800, 140, 95),
    ]):
        dlat = d_km * math.cos(math.radians(brg)) / 111.32
        dlon = d_km * math.sin(math.radians(brg)) / (111.32 * math.cos(math.radians(lat)))
        out.append({"id": f"demo{i}", "callsign": cs, "latitude": lat + dlat, "longitude": lon + dlon,
                    "altitude": alt, "speed": spd, "track": trk, "model": "A320"})
    return out


def save_frame(app, path: Path) -> None:
    """Draw one more frame and save what reaches the display (GL output or SDL surface)."""
    if app.gl is None:
        app.draw()
        pygame.image.save(app.screen, str(path))
        return
    real_flip = pygame.display.flip

    def flip_and_save():
        app.gl.compositor.save_screen(path)
        real_flip()

    pygame.display.flip = flip_and_save
    try:
        app.draw()
    finally:
        pygame.display.flip = real_flip


def demo_detection(app, t):
    """A fake Frigate 'person' walking across the frame, inside a warning zone."""
    cfg = app.core_settings
    zones = (cfg.get("alert_zones") or {}).get("warning") or ["demo"]
    x = 600 + int((t * 80) % 500)
    return {"type": "update", "after": {
        "id": "demo-person", "camera": cfg.get("camera_name"), "label": "person", "score": 0.87,
        "box": [x, 380, x + 170, 820], "entered_zones": list(zones)[:1]}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / ".cache-gl" / "screens"))
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--renderer", choices=("gl", "sdl"), default="gl")
    ap.add_argument("modules", nargs="*")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    app = SentinelApp(fullscreen=False, renderer=args.renderer)
    names = args.modules or list(app.module_manager.modules.keys())
    radar_cfg = getattr(app.module_manager.modules.get("radar"), "config", {}) or {}
    try:
        if "boot" in names:
            names.remove("boot")
            end = time.time() + 5.2
            while time.time() < end and app.running:
                app.clock.tick(30)
                app.handle_events()
                app.update(0.033)
                app.draw()
            save_frame(app, out / "boot.png")
            print("saved", out / "boot.png")
        app.boot = None
        for name in names:
            alert = name == "camera_alert"
            if alert:
                name = "camera"
            app.module_manager.set_active(name)
            end = time.time() + args.seconds
            frames, busy = 0, 0.0
            while time.time() < end and app.running:
                t_frame = time.perf_counter()
                if name == "radar":
                    app.event_bus.publish("services.mqtt.flights",
                                          demo_flights(radar_cfg.get("map_latitude", 0), radar_cfg.get("map_longitude", 0)))
                if alert:
                    app.event_bus.publish("services.mqtt.detection", demo_detection(app, time.time()))
                dt = app.clock.tick(30) / 1000.0
                app.handle_events()
                app.update(dt)
                if app.module_manager.current_screen != name:
                    app.module_manager.set_active(name)  # keep priorities from switching away
                app.draw()
                busy += time.perf_counter() - t_frame
                frames += 1
            print(f"{name}: {frames} frames, {1000 * busy / max(frames, 1):.1f} ms/frame of work")
            path = out / f"{'camera_alert' if alert else name}.png"
            save_frame(app, path)
            print("saved", path)
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()
