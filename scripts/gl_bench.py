#!/usr/bin/env python3
"""Time each GPU stage on the target (forces glFinish between stages)."""
import math, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np, pygame, yaml
import sentinel.gl as sgl
from sentinel.gl.airspace import Aircraft, AirspaceScene
from sentinel.gl.gfx import look_at, perspective
from sentinel.gl.terrain import load_dem

pygame.init()
render = tuple(int(v) for v in (sys.argv[1] if len(sys.argv) > 1 else "320x240").split("x"))
gl = sgl.create((640, 480), render, fullscreen=False)
ctx, comp = gl.ctx, gl.compositor
radar = yaml.safe_load((ROOT / "settings/modules/radar.yaml").read_text())["config"]
dem = load_dem(radar["map_latitude"], radar["map_longitude"], 20000, 100, ROOT / ".cache-gl")
scene = AirspaceScene(ctx, dem, {})
hud = pygame.Surface((640, 480), pygame.SRCALPHA)
pygame.draw.rect(hud, (0, 255, 65, 255), (10, 10, 300, 200), 2)
acs = [Aircraft(f"T{i}", i * 2000.0, -i * 1500.0, 3000 + i * 800, i * 50, 250) for i in range(6)]
T = {k: 0.0 for k in ("hud_tobytes", "scene", "present", "flip", "total")}
N = 120
for f in range(N):
    t0 = time.perf_counter()
    a = time.perf_counter(); data = pygame.image.tobytes(hud, "RGBA"); T["hud_tobytes"] += time.perf_counter() - a
    a = time.perf_counter()
    yaw = f * 0.01
    eye = np.array([math.sin(yaw) * 34000, 21000, -math.cos(yaw) * 34000], np.float32)
    mvp = perspective(40, 4 / 3, 300, 300000) @ look_at(eye, (0, 1500, 0))
    scene.update_aircraft(acs, "T1")
    comp.begin_scene(); scene.render(mvp, eye, (24000, 58000)); ctx.finish()
    T["scene"] += time.perf_counter() - a
    a = time.perf_counter(); comp.present(hud, time=f / 30); ctx.finish(); T["present"] += time.perf_counter() - a
    a = time.perf_counter(); pygame.display.flip(); T["flip"] += time.perf_counter() - a
    T["total"] += time.perf_counter() - t0
print(f"render {render}: " + "  ".join(f"{k} {1000 * v / N:.1f}ms" for k, v in T.items()))
pygame.quit()
