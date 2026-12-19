#!/usr/bin/env python3
"""Run the app windowed, show each module for a few seconds and save a PNG.

Usage: python scripts/capture_screens.py [--out DIR] [--seconds N] [module ...]
Radar gets a few demo flights injected so it has something to draw.
"""

from __future__ import annotations

import argparse
import math
import sys
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

from sentinel_crt import SentinelApp  # noqa: E402


def demo_flights(lat: float, lon: float, t: float):
    """One or two aircraft crossing near home, as the FR24 feed would report them at time t."""
    out = []
    for i, (cs, reg, d_km, brg, alt, spd, trk) in enumerate([
        ("AR1452", "LV-KFW", 9.0, 200, 4200, 250, 35), ("LA4021", "CC-BAW", 14.0, 120, 9800, 300, 300),
    ]):
        dlat = d_km * math.cos(math.radians(brg)) / 111.32
        dlon = d_km * math.sin(math.radians(brg)) / (111.32 * math.cos(math.radians(lat)))
        run = spd * 0.514444 * t
        dlat += run * math.cos(math.radians(trk)) / 111320
        dlon += run * math.sin(math.radians(trk)) / (111320 * math.cos(math.radians(lat)))
        out.append({"id": f"demo{i}", "callsign": cs, "registration": reg, "latitude": lat + dlat,
                    "longitude": lon + dlon, "altitude": alt, "speed": spd, "track": trk,
                    "model": "BOEING 737-800", "airport_origin_code": "AEP", "airport_destination_code": "COR",
                    "timestamp": time.time()})
    return out


FACE_LINES = ["HOLA. TE ESTABA ESPERANDO.", "¿QUIÉN ANDA AHÍ?", "LO SIENTO, NO PUDE ENCONTRAR ESO.",
              "¡ATENCIÓN! HAY MOVIMIENTO EN LA PUERTA.", "DÉJAME PENSAR... UN MOMENTO.", "LISTO, LUZ DE LA SALA ENCENDIDA."]


def demo_face(app, t, t0):
    """A person drifting left and right in front of the TV, and a line of speech every few seconds."""
    face = app.module_manager.modules.get("face")
    cam = (face.config or {}).get("track_camera", "ingreso") if face else "ingreso"
    x = 960 + 600 * math.sin((t - t0) * 0.5)
    app.event_bus.publish("services.mqtt.detection", {"type": "update", "after": {
        "id": "demo-visitor", "camera": cam, "label": "person", "score": 0.9,
        "box": [x - 180, 160, x + 180, 1000], "entered_zones": []}})
    k = int((t - t0) / 6)
    if face is not None and getattr(face, "_demo_k", -1) != k and t - t0 > 4:
        face._demo_k = k
        app.event_bus.publish("services.mqtt.say", FACE_LINES[k % len(FACE_LINES)])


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


def demo_detection(app, t, in_zone=True):
    """A fake Frigate 'person' walking across the frame (inside a warning zone, or just passing by)."""
    cfg = app.core_settings
    zones = ((cfg.get("alert_zones") or {}).get("warning") or ["demo"]) if in_zone else []
    x = 600 + int((t * 80) % 500)
    return {"type": "update", "after": {
        "id": "demo-person", "camera": cfg.get("camera_name"), "label": "person", "score": 0.87,
        # in the watch zone: close and large; passing by: smaller, out on the sidewalk
        "box": [x, 380, x + 170, 820] if in_zone else [x, 470, x + 105, 760],
        "entered_zones": list(zones)[:1]}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / ".cache-gl" / "screens"))
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--planes", type=int, default=1, help="demo aircraft on the radar (1-2)")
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
            end = time.time() + float(os.environ.get("BOOT_AT", "5.2"))
            while time.time() < end and app.running:
                app.clock.tick(30)
                app.handle_events()
                app.update(0.033)
                app.draw()
            save_frame(app, out / "boot.png")
            print("saved", out / "boot.png")
        app.boot = None
        for name in names:
            alert = name if name in ("camera_alert", "camera_walk") else None
            if alert:
                name = "camera"
            app.module_manager.set_active(name)
            end = time.time() + args.seconds
            frames, busy = 0, 0.0
            t_start, last_report = time.time(), 0.0
            while time.time() < end and app.running:
                t_frame = time.perf_counter()
                if name == "radar":
                    radar = app.module_manager.modules.get("radar")
                    if getattr(radar, "_feed", None) is not None:
                        radar._feed.stop()  # demo traffic only
                        radar._feed = None
                    now = time.time()
                    if now - last_report >= 8.0:  # like the FR24 poll
                        last_report = now
                        demo = demo_flights(radar_cfg.get("map_latitude", 0), radar_cfg.get("map_longitude", 0),
                                            now - t_start + 30.0)
                        radar._handle_flights(demo[:args.planes])
                if name == "face":
                    demo_face(app, time.time(), t_start)
                if alert:
                    app.event_bus.publish("services.mqtt.detection",
                                          demo_detection(app, time.time(), alert == "camera_alert"))
                dt = app.clock.tick(30) / 1000.0
                app.handle_events()
                app.update(dt)
                if app.module_manager.current_screen != name:
                    app.module_manager.set_active(name)  # keep priorities from switching away
                app.draw()
                busy += time.perf_counter() - t_frame
                frames += 1
            print(f"{name}: {frames} frames, {1000 * busy / max(frames, 1):.1f} ms/frame of work")
            path = out / f"{alert or name}.png"
            save_frame(app, path)
            print("saved", path)
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()
