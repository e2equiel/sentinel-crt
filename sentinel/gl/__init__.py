"""OpenGL rendering layer for Sentinel CRT.

The app works in two modes:

* ``gl``  – pygame opens an OpenGL window; modules may draw a 3D layer through
  :meth:`ScreenModule.render_gl` and every frame gets bloom and transitions.
* ``sdl`` – the original software path; ``render_gl`` is never called.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

import moderngl

from .compositor import Compositor
from .gfx import open_window, program


@dataclass
class GLContext:
    ctx: moderngl.Context
    compositor: Compositor
    time: float = 0.0
    cache: Dict[str, Any] = field(default_factory=dict)  # per-module GPU resources

    @property
    def render_size(self):
        return self.compositor.render_size

    @property
    def aspect(self) -> float:
        w, h = self.compositor.render_size
        return w / h

    def begin_scene(self, hi: bool = False, line_width: float = 1.0, clip=None):
        self.compositor.begin_scene(hi=hi, line_width=line_width, clip=clip)

    def program(self, vs: str, fs: str) -> moderngl.Program:
        return program(self.ctx, vs, fs)


def create(out_size, render_size, fullscreen: bool) -> GLContext:
    ctx = open_window((0, 0) if fullscreen else out_size, fullscreen)
    comp = Compositor(ctx, out_size, render_size, screen_viewport=ctx.screen.viewport)
    return GLContext(ctx, comp)


__all__ = ["GLContext", "create"]
