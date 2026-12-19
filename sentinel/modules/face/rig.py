"""Face rig: which pieces make up the face, and how they move. No drawing here.

The head is a stack of flat pieces cut from different public-domain portraits
(see ``sentinel/assets/face``). Expressions bend and move the pieces; speech
picks a mouth shape per letter. Imperfection is the point: the pieces come
from strangers, tremble a little, and now and then one gets swapped.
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

ATLAS = Path(__file__).resolve().parents[2] / "assets" / "face"

# expression -> brow lift, brow tilt (+ inner ends up = worried), eye opening,
# mouth curve (+ smile), mouth open, head roll (rad), mouth kind for the rest pose
EXPRESSIONS: Dict[str, dict] = {
    "neutral":    dict(brow=0.0,   tilt=0.0,  eye=1.0,  curve=0.0,   open=0.0,  roll=0.0,   asym=0.0),
    "happy":      dict(brow=0.025, tilt=-0.2, eye=0.55, curve=0.55,  open=0.05, roll=0.05,  asym=0.0),
    "surprised":  dict(brow=0.08,  tilt=0.2,  eye=1.35, curve=0.0,   open=0.55, roll=0.0,   asym=0.0),
    "sad":        dict(brow=0.02,  tilt=1.0,  eye=0.75, curve=-0.5,  open=0.0,  roll=-0.08, asym=0.0),
    "suspicious": dict(brow=-0.03, tilt=-1.0, eye=0.6,  curve=-0.15, open=0.0,  roll=0.04,  asym=0.6),
    "thinking":   dict(brow=0.02,  tilt=0.0,  eye=0.85, curve=-0.12, open=0.0,  roll=0.1,   asym=1.0),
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
class Piece:
    kind: str
    tag: str
    src: str
    uv: Tuple[float, float, float, float]  # u0, v0, u1, v1 in the atlas
    aspect: float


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


class FaceRig:
    def __init__(self, seed: Optional[int] = None):
        meta = json.loads((ATLAS / "face_atlas.json").read_text())
        W, H = meta["size"]
        self.pieces: Dict[str, List[Piece]] = {}
        for p in meta["pieces"]:
            x, y, w, h = p["rect"]
            pc = Piece(p["kind"], p["tag"], p["src"], (x / W, y / H, (x + w) / W, (y + h) / H), w / h)
            key = p["kind"] if p["kind"] not in ("eye", "brow", "mouth") else f'{p["kind"]}_{p["tag"]}'
            self.pieces.setdefault(key, []).append(pc)
        self.rng = random.Random(seed)
        self.parts: Dict[str, Piece] = {}
        self.glitch: Dict[str, Tuple[Piece, float]] = {}  # temporary swaps: part -> (piece, until)
        self.next_swap = 0.0
        self.assemble()

    # ---------------------------------------------------------------- pieces
    def _pick(self, key: str, avoid: Optional[str] = None) -> Piece:
        opts = self.pieces.get(key) or []
        alt = [p for p in opts if p.src != avoid] or opts
        return self.rng.choice(alt)

    def assemble(self) -> None:
        """A fresh face: every feature from a different stranger where possible."""
        base = self._pick("base")
        used = {base.src}

        def fresh(key):
            opts = [p for p in self.pieces.get(key, []) if p.src not in used] or self.pieces.get(key, [])
            p = self.rng.choice(opts)
            used.add(p.src)
            return p

        self.parts = {
            "base": base,
            "eye_l": fresh("eye_open_l"),
            "eye_r": fresh("eye_open_r"),
            "brow_l": self._pick("brow_l"),
            "brow_r": self._pick("brow_r"),
            "nose": fresh("nose"),
            "mouth": fresh("mouth_neutral"),
            "mouth_open": self._pick("mouth_open"),
        }

    def part(self, name: str, now: float) -> Piece:
        g = self.glitch.get(name)
        if g and now < g[1]:
            return g[0]
        return self.parts[name]

    def tick_glitches(self, now: float) -> None:
        """Now and then flash a feature from someone else, or keep the swap."""
        if now < self.next_swap:
            return
        self.next_swap = now + self.rng.uniform(2.5, 7.0)
        name = self.rng.choice(["eye_l", "eye_r", "mouth", "nose", "brow_l", "brow_r", "base"])
        key = {"eye_l": "eye_open_l", "eye_r": "eye_open_r", "mouth": "mouth_neutral",
               "brow_l": "brow_l", "brow_r": "brow_r"}.get(name, name)
        piece = self._pick(key, avoid=self.parts[name].src)
        if self.rng.random() < 0.25 and name != "base":
            self.parts[name] = piece  # this one stays
        else:
            self.glitch[name] = (piece, now + self.rng.uniform(0.08, 0.35))

    def credits(self) -> List[Tuple[str, str]]:
        names = [("BASE", "base"), ("L.EYE", "eye_l"), ("R.EYE", "eye_r"), ("NOSE", "nose"), ("MOUTH", "mouth")]
        return [(lab, source_label(self.parts[k].src)) for lab, k in names]


def blend_expression(a: dict, b: dict, k: float) -> dict:
    return {key: a[key] + (b[key] - a[key]) * k for key in a}


def ease_toward(cur: dict, goal: dict, dt: float, tau: float = 0.25) -> dict:
    k = 1.0 - math.exp(-dt / tau)
    return {key: cur[key] + (goal[key] - cur[key]) * k for key in cur}


__all__ = ["FaceRig", "Speech", "EXPRESSIONS", "expression_for", "GREETINGS", "blend_expression", "ease_toward"]
