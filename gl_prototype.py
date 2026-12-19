#!/usr/bin/env python3
"""GL airspace prototype: contour terrain + demo aircraft + HUD at CRT resolution.

Mac:  .venv-gl/bin/python gl_prototype.py --zoom 2
Pi:   SENTINEL_GL_ES=1 SDL_VIDEODRIVER=kmsdrm python gl_prototype.py --fullscreen

Keys: Space = select next aircraft, R = toggle auto-rotate, Esc = quit.
"""

from __future__ import annotations

import argparse
import math
import random
import time
from pathlib import Path

import numpy as np
import pygame
import yaml

from sentinel.gl.airspace import FT, Aircraft, AirspaceScene
from sentinel.gl.gfx import PostChain, look_at, open_window, perspective
from sentinel.gl.terrain import load_dem

ROOT = Path(__file__).resolve().parent
FONT = ROOT / "sentinel/assets/fonts/VT323-Regular.ttf"


def load_settings():
    radar = yaml.safe_load((ROOT / "settings/modules/radar.yaml").read_text())["config"]
    theme_path = ROOT / "settings/theme.yaml"
    theme = yaml.safe_load(theme_path.read_text()) if theme_path.exists() else {}
    return radar, {k: tuple(v) for k, v in theme.items() if isinstance(v, list)}


def demo_traffic(half_m: float) -> list[Aircraft]:
    rnd = random.Random(7)
    specs = [("ARG1452", 3500, 250, -600), ("LAN4021", 9800, 290, 900), ("AEP777", 1800, 140, 0),
             ("FLB203", 6200, 230, -400), ("LV-KRA", 1200, 95, 0), ("ARG1300", 14500, 320, 1200)]
    out = []
    for cs, alt, gs, vs in specs:
        a = rnd.uniform(0, 2 * math.pi)
        r = rnd.uniform(0.25, 0.8) * half_m
        track = (math.degrees(a) + 180 + rnd.uniform(-50, 50)) % 360
        out.append(Aircraft(cs, math.sin(a) * r, math.cos(a) * r, alt, track, gs, vs))
    return out


def project(mvp, p, size):
    v = mvp @ np.array([p[0], p[1], p[2], 1.0], np.float32)
    if v[3] <= 0:
        return None
    x, y = v[0] / v[3], v[1] / v[3]
    if abs(x) > 1.2 or abs(y) > 1.2:
        return None
    return int((x * 0.5 + 0.5) * size[0]), int((0.5 - y * 0.5) * size[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="640x480")
    ap.add_argument("--render", default="320x240", help="internal 3D resolution")
    ap.add_argument("--zoom", type=int, default=1, help="window scale on desktop")
    ap.add_argument("--fullscreen", action="store_true")
    ap.add_argument("--radius-km", type=float, default=20)
    ap.add_argument("--grid-m", type=float, default=100)
    ap.add_argument("--margin", type=float, default=0.06, help="HUD safe margin (overscan)")
    ap.add_argument("--frames", type=int, default=0, help="quit after N frames")
    ap.add_argument("--shot", default="", help="save the last frame to this PNG")
    ap.add_argument("--shot-every", type=int, default=0, help="save a frame every N frames (shot_%%04d)")
    args = ap.parse_args()

    out = tuple(int(v) for v in args.out.split("x"))
    rsize = tuple(int(v) for v in args.render.split("x"))
    radar, theme = load_settings()
    lat, lon = radar["map_latitude"], radar["map_longitude"]

    t0 = time.time()
    dem = load_dem(lat, lon, args.radius_km * 1000, args.grid_m, ROOT / ".cache-gl")
    print(f"DEM {dem.n}x{dem.n} in {time.time() - t0:.2f}s")

    pygame.init()
    win = (out[0] * args.zoom, out[1] * args.zoom)
    ctx = open_window(win, args.fullscreen)
    print("GL:", ctx.info["GL_RENDERER"], ctx.info["GL_VERSION"])
    post = PostChain(ctx, out, rsize, screen_viewport=ctx.screen.viewport)
    scene = AirspaceScene(ctx, dem, theme)
    print(f"exag x{scene.exag}  contour {scene.contour_interval} m  static verts {scene.static_count}")

    hud = pygame.Surface(out, pygame.SRCALPHA)
    font = pygame.font.Font(str(FONT), 18)
    small = pygame.font.Font(str(FONT), 15)
    green = theme.get("default", (0, 255, 65))
    amber = theme.get("warning", (255, 165, 0))
    m = int(args.margin * out[0]), int(args.margin * out[1])

    traffic = demo_traffic(dem.half_m)
    sel_i = 0
    rotate = True
    yaw = math.radians(200)
    clock = pygame.time.Clock()
    frame, fps_avg, trail_t = 0, 0.0, 0.0
    proj = perspective(42, out[0] / out[1], 200, 200000)
    running = True
    while running:
        dt = clock.tick(60) / 1000.0
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE):
                running = False
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_SPACE:
                sel_i = (sel_i + 1) % len(traffic)
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_r:
                rotate = not rotate

        sim_dt = dt if not args.frames else 1 / 30
        trail_t += sim_dt
        for ac in traffic:
            ac.step(sim_dt * 4)  # demo time runs 4x
            if abs(ac.east) > dem.half_m or abs(ac.north) > dem.half_m:
                ac.track_deg = (ac.track_deg + 180) % 360
            if trail_t > 0.5:
                ac.trail.append(tuple(scene.aircraft_world(ac)))
        if trail_t > 0.5:
            trail_t = 0.0
        selected = traffic[sel_i].callsign

        if rotate:
            yaw += sim_dt * 0.06
        dist = dem.half_m * 1.7
        home_y = scene.y_of(scene.home_elev)
        eye = np.array([math.sin(yaw) * dist, home_y + dist * 0.62, -math.cos(yaw) * dist], np.float32)
        target = np.array([0, home_y + 600, 0], np.float32)
        mvp = proj @ look_at(eye, target)

        scene.update_aircraft(traffic, selected)
        post.begin_scene()
        scene.render(mvp, eye, (dist * 0.7, dist * 1.6))

        # ---- HUD ----
        hud.fill((0, 0, 0, 0))
        hud.blit(font.render("AIRSPACE // LOCAL", False, green), m)
        info = f"{len(traffic)} AIRCRAFT  VERT x{scene.exag:g}  CI {scene.contour_interval:g} M  {fps_avg:4.1f} FPS"
        hud.blit(small.render(info, False, green), (m[0], m[1] + 20))
        for ac in traffic:
            sp = project(mvp, scene.aircraft_world(ac), out)
            if not sp:
                continue
            col = (255, 255, 255) if ac.callsign == selected else amber
            arrow = "^" if ac.vs_fpm > 200 else ("v" if ac.vs_fpm < -200 else " ")
            hud.blit(small.render(ac.callsign, False, col), (sp[0] + 8, sp[1] - 16))
            hud.blit(small.render(f"{int(ac.alt_ft / 100):03d}{arrow} {int(ac.gs_kt)}", False, col), (sp[0] + 8, sp[1] - 3))
        hp = project(mvp, (0, home_y, 0), out)
        if hp:
            hud.blit(small.render("HOME", False, (230, 255, 235)), (hp[0] - 14, hp[1] + 6))
        # bottom ticker: nearest aircraft
        near = sorted(traffic, key=lambda a: math.hypot(a.east, a.north))[:3]
        x = m[0]
        y = out[1] - m[1] - 18
        for ac in near:
            d = math.hypot(ac.east, ac.north) / 1000
            brg = (math.degrees(math.atan2(ac.east, ac.north)) + 360) % 360
            txt = f"{ac.callsign} {d:4.1f}KM {int(brg):03d}  "
            surf = small.render(txt, False, (255, 255, 255) if ac.callsign == selected else amber)
            hud.blit(surf, (x, y))
            x += surf.get_width() + 6
        # selected aircraft panel
        s = traffic[sel_i]
        px, py = out[0] - m[0] - 170, m[1]
        pygame.draw.rect(hud, (*green, 255), (px, py, 170, 92), 1)
        ground_ft = dem.height_at(s.east, s.north) / FT
        lines = [s.callsign, f"ALT {int(s.alt_ft):>6} FT", f"AGL {int(s.alt_ft - ground_ft):>6} FT",
                 f"GS  {int(s.gs_kt):>6} KT", f"TRK {int(s.track_deg):>6}"]
        for i, t in enumerate(lines):
            hud.blit((font if i == 0 else small).render(t, False, green), (px + 6, py + 4 + i * 17))
        post.upload_hud(hud)
        post.finish(glow_gain=0.9)
        frame += 1
        if args.shot_every and frame % args.shot_every == 0:
            post.save_screen(Path(args.shot or "shot.png").with_name(f"shot_{frame:04d}.png"))
        if args.frames and frame >= args.frames:
            if args.shot:
                post.save_screen(Path(args.shot))
            running = False
        pygame.display.flip()
        fps_avg = fps_avg * 0.95 + (1.0 / max(dt, 1e-3)) * 0.05
    pygame.quit()


if __name__ == "__main__":
    main()
