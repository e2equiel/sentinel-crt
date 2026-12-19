"""Face rig: how the patchwork is cut, and what each expression does. No drawing here.

Every portrait in ``sentinel/assets/face/faces.png`` was warped so its eyes and
mouth sit on the same template points. A face is one surface textured in that
template space and cut into cells; each cell shows a different portrait. The
eyes, nose and mouth each get a cell of their own, so every feature exists
once and lands where it belongs, while the seams between strangers stay
visible.
"""

from __future__ import annotations

import json
import math
import random
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

ASSETS = Path(__file__).resolve().parents[2] / "assets" / "face"
MAX_CELLS = 32
CELL_W, CELL_H = 256, 320

# Which portraits may lend each feature (ids from faces.json).
EYE_OK = ["003", "010", "018", "021", "046", "096", "007", "038", "000", "005"]
NOSE_OK = ["003", "190", "191", "007", "010", "005", "021", "000"]
MOUTH_OK = ["003", "018", "096", "190", "191", "007", "038", "046", "000", "021", "005"]
OPEN_MOUTH = "203"  # the yawning head: lends the inside of the mouth while talking

# expression -> brow lift, brow tilt (+ inner ends up = worried), eye opening,
# mouth curve (+ smile), mouth open, head roll (rad), asymmetry (left brow up)
EXPRESSIONS: Dict[str, dict] = {
    "neutral":    dict(brow=0.0,   tilt=0.0,  eye=1.0,  curve=0.0,   open=0.0,  roll=0.0,   asym=0.0),
    "happy":      dict(brow=0.025, tilt=-0.2, eye=0.7,  curve=0.8,   open=0.05, roll=0.05,  asym=0.0),
    "surprised":  dict(brow=0.08,  tilt=0.2,  eye=1.3,  curve=0.0,   open=0.5,  roll=0.0,   asym=0.0),
    "sad":        dict(brow=0.02,  tilt=1.0,  eye=0.8,  curve=-0.7,  open=0.0,  roll=-0.08, asym=0.0),
    "suspicious": dict(brow=-0.03, tilt=-1.0, eye=0.6,  curve=-0.2,  open=0.0,  roll=0.04,  asym=0.6),
    "thinking":   dict(brow=0.02,  tilt=0.0,  eye=0.85, curve=-0.15, open=0.0,  roll=0.1,   asym=1.0),
}

# Spanish and English cues for the expression of a sentence.
CUES = [
    ("sad", r"lo siento|perd[oó]n|no pude|no puedo|no encontr|error|fall[oó]|lament|sorry|can't|unable|triste"),
    ("surprised", r"!|atenci[oó]n|alerta|wow|guau|incre[ií]ble|cuidado|whoa"),
    ("suspicious", r"\?|qui[eé]n|intrus|movimiento|sospech|extra[nñ]o|who"),
    ("thinking", r"\.\.\.|d[eé]jame|veamos|pensando|calculando|buscando|un momento|let me|hmm"),
    ("happy", r"hola|buen[oa]s|bienvenid|genial|listo|perfecto|gracias|encend|hecho|claro|dale|hello|great|done|thanks"),
]


def expression_for(text: str) -> str:
    t = text.lower()
    for name, pat in CUES:
        if re.search(pat, t):
            return name
    return "neutral"


# Mouth shapes ("visemes") by letter. open: jaw opening 0..1, wide: width factor.
VISEMES = {
    "a": (0.9, 1.05), "e": (0.45, 1.15), "i": (0.3, 1.2), "o": (0.7, 0.75), "u": (0.45, 0.65),
    "m": (0.0, 0.95), "b": (0.0, 0.95), "p": (0.0, 0.95), "f": (0.08, 1.0), "v": (0.08, 1.0),
    "l": (0.35, 1.0), "r": (0.3, 1.0), "s": (0.15, 1.15), "z": (0.15, 1.1), "t": (0.25, 1.05),
    "d": (0.25, 1.05), "n": (0.2, 1.0), "c": (0.25, 1.05), "k": (0.3, 1.0), "g": (0.3, 1.0),
    "j": (0.35, 1.0), "y": (0.3, 1.1), "h": (0.35, 1.0), "q": (0.4, 0.8), "w": (0.4, 0.7),
    "x": (0.25, 1.05), "ñ": (0.25, 1.0),
}
CHARS_PER_SEC = 13.0


def _plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn" or c == "\u0303")


@dataclass
class Speech:
    text: str
    t0: float
    expression: str
    duration: float = field(init=False)

    def __post_init__(self):
        self.duration = max(1.2, len(self.text) / CHARS_PER_SEC + 0.6)

    def shape(self, now: float) -> Tuple[float, float]:
        """(open, wide) for the letter being said right now; blends between letters."""
        k = (now - self.t0) * CHARS_PER_SEC
        i = int(k)
        txt = _plain(self.text)
        if i < 0 or i >= len(txt):
            return 0.0, 1.0
        a = VISEMES.get(txt[i], (0.0, 1.0) if not txt[i].isalpha() else (0.3, 1.0))
        b = VISEMES.get(txt[i + 1], (0.0, 1.0)) if i + 1 < len(txt) else (0.0, 1.0)
        f = k - i
        f = f * f * (3 - 2 * f)
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f

    def visible_text(self, now: float) -> str:
        return self.text[: int((now - self.t0) * CHARS_PER_SEC) + 1]

    def done(self, now: float) -> bool:
        return now - self.t0 > self.duration + 2.5


GREETINGS = [
    "HOLA. TE ESTABA ESPERANDO.",
    "AH... SOS VOS. HOLA.",
    "TE VEO. HOLA.",
    "QUÉ BUENO VERTE. ARMÉ ESTA CARA PARA VOS.",
    "HOLA... CREO QUE ASÍ SE SONRÍE.",
    "¿QUIÉN ANDA AHÍ? AH, HOLA.",
    "ESTOY APRENDIENDO A TENER CARA. ¿SE NOTA?",
    "HOLA. TODAVÍA NO SÉ DÓNDE VAN LOS OJOS.",
]


def source_label(src: str) -> str:
    n = int(src)
    if n <= 33:
        return f"FAYUM {src}"
    if n <= 78:
        return f"REMBRANDT {src}"
    if n <= 135:
        return f"DAGUERREOTYPE {src}"
    if n <= 189:
        return f"DURER {src}"
    return f"MESSERSCHMIDT {src}"


# (name, u, v, radius) — feature cells are big enough to hold the whole feature
FEATURE_SEEDS = [
    ("eye_l", 0.33, 0.395, 0.075),
    ("eye_r", 0.67, 0.395, 0.075),
    ("nose", 0.50, 0.56, 0.05),
    ("mouth", 0.50, 0.71, 0.085),
]
FILL_SEEDS = [
    (0.36, 0.19), (0.64, 0.19), (0.50, 0.06), (0.22, 0.08), (0.78, 0.08), (0.50, 0.29),
    (0.12, 0.30), (0.88, 0.30), (0.12, 0.50), (0.88, 0.50), (0.30, 0.57), (0.70, 0.57),
    (0.22, 0.72), (0.78, 0.72), (0.36, 0.84), (0.64, 0.84), (0.50, 0.90), (0.50, 0.45),
]


class FaceRig:
    def __init__(self, seed: Optional[int] = None):
        meta = json.loads((ASSETS / "faces.json").read_text())
        self.meta = meta
        self.ids: List[str] = meta["ids"]
        self.rng = random.Random(seed)
        idx = {sid: i for i, sid in enumerate(self.ids)}
        pick = lambda lst: [idx[s] for s in lst if s in idx]  # noqa: E731
        self.eye_ok, self.nose_ok, self.mouth_ok = pick(EYE_OK), pick(NOSE_OK), pick(MOUTH_OK)
        self.open_face = idx.get(OPEN_MOUTH, 0)
        self.any_ok = [i for i in range(len(self.ids)) if i != self.open_face]
        self.cells = np.zeros((CELL_H, CELL_W, 2), np.uint8)  # R cell id, G seam
        self.cell_face = [-1] * MAX_CELLS
        self.cell_gain = [1.0] * MAX_CELLS
        self.cell_kind: List[str] = []
        self.version = 0
        self.glitch: Dict[int, Tuple[int, float]] = {}
        self.next_swap = 0.0
        self.holes: Dict[int, float] = {}
        self.next_hole = 0.0
        self.assemble()

    # ---------------------------------------------------------------- cutting
    def _cut(self) -> None:
        r = self.rng
        h, w = CELL_H // 2, CELL_W // 2  # cut at half resolution: cheap on the Pi
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        u, v = (xx + 0.5) / w, (yy + 0.5) / h
        a = [r.uniform(0, 6.28) for _ in range(4)]
        u2 = u + 0.014 * np.sin(v * 23 + a[0]) + 0.007 * np.sin((u + v) * 47 + a[1])
        v2 = v + 0.014 * np.sin(u * 19 + a[2]) + 0.007 * np.sin((u - v) * 43 + a[3])
        seeds = list(FEATURE_SEEDS)
        fills = r.sample(FILL_SEEDS, 12)
        for su, sv in fills:
            seeds.append(("fill", su + r.uniform(-0.035, 0.035), sv + r.uniform(-0.035, 0.035), 0.0))
        seeds = seeds[:MAX_CELLS]
        best = np.full(u.shape, 9.0, np.float32)
        ids = np.zeros(u.shape, np.uint8)
        for i, (_, su, sv, rad) in enumerate(seeds):
            d = np.sqrt((u2 - su) ** 2 + ((v2 - sv) * 0.85) ** 2) - rad
            m = d < best
            best[m] = d[m]
            ids[m] = i
        seam = np.zeros(ids.shape, bool)
        seam[:, 1:] |= ids[:, 1:] != ids[:, :-1]
        seam[1:, :] |= ids[1:, :] != ids[:-1, :]
        big = lambda a: np.repeat(np.repeat(a, 2, 0), 2, 1)  # noqa: E731
        self.cells[..., 0] = big(ids)
        self.cells[..., 1] = big(np.where(seam, 255, 0).astype(np.uint8))
        self.cell_kind = [s[0] for s in seeds]

    def assemble(self) -> None:
        """A new face: new cuts, and each cell borrowed from someone else."""
        self._cut()
        r = self.rng
        used: set = set()

        def take(pool):
            opts = [f for f in pool if f not in used] or pool
            f = r.choice(opts)
            used.add(f)
            return f

        # about half of the filler comes from one stranger, so it still reads as a face
        base = r.choice(self.any_ok)
        self.base_face = base
        faces, gains = [], []
        for kind in self.cell_kind:
            if kind in ("eye_l", "eye_r"):
                faces.append(take(self.eye_ok))
            elif kind == "nose":
                faces.append(take(self.nose_ok))
            elif kind == "mouth":
                faces.append(take(self.mouth_ok))
            else:
                faces.append(base if r.random() < 0.55 else r.choice(self.any_ok))
            gains.append(r.uniform(0.88, 1.1))
        self.cell_face = (faces + [-1] * MAX_CELLS)[:MAX_CELLS]
        self.cell_gain = (gains + [1.0] * MAX_CELLS)[:MAX_CELLS]
        self.glitch.clear()
        self.holes.clear()
        self.version += 1

    def n_cells(self) -> int:
        return len(self.cell_kind)

    # ---------------------------------------------------------------- unrest
    def tick(self, now: float) -> None:
        """Flash a cell from another portrait now and then; sometimes leave a hole."""
        r = self.rng
        if now >= self.next_swap:
            self.next_swap = now + r.uniform(1.5, 5.0)
            i = r.randrange(self.n_cells())
            kind = self.cell_kind[i]
            pool = {"eye_l": self.eye_ok, "eye_r": self.eye_ok, "nose": self.nose_ok,
                    "mouth": self.mouth_ok}.get(kind, self.any_ok)
            f = r.choice(pool)
            if r.random() < 0.2:
                self.cell_face[i] = f  # this one stays
            else:
                self.glitch[i] = (f, now + r.uniform(0.08, 0.4))
        if now >= self.next_hole:
            self.next_hole = now + r.uniform(4.0, 10.0)
            fills = [i for i, k in enumerate(self.cell_kind) if k == "fill"]
            if fills:
                self.holes[r.choice(fills)] = now + r.uniform(0.6, 2.5)

    def faces_now(self, now: float) -> List[int]:
        out = list(self.cell_face)
        for i, (f, until) in list(self.glitch.items()):
            if now < until:
                out[i] = f
            else:
                del self.glitch[i]
        for i, until in list(self.holes.items()):
            if now < until:
                out[i] = -1
            else:
                del self.holes[i]
        return out

    def credits(self) -> List[Tuple[str, str]]:
        out = []
        for lab, kind in (("L.EYE", "eye_l"), ("R.EYE", "eye_r"), ("NOSE", "nose"), ("MOUTH", "mouth")):
            if kind in self.cell_kind:
                out.append((lab, source_label(self.ids[self.cell_face[self.cell_kind.index(kind)]])))
        n = len({f for f in self.cell_face[: self.n_cells()] if f >= 0})
        out.append(("PATCHES", f"{self.n_cells()} FROM {n} FACES"))
        return out


def ease_toward(cur: dict, goal: dict, dt: float, tau: float = 0.25) -> dict:
    k = 1.0 - math.exp(-dt / tau)
    return {key: cur[key] + (goal[key] - cur[key]) * k for key in cur}


__all__ = ["FaceRig", "Speech", "EXPRESSIONS", "expression_for", "GREETINGS", "ease_toward", "MAX_CELLS"]
