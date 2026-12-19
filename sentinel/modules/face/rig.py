"""Face rig: what each expression does, how speech moves the mouth, greetings. No drawing here."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, Tuple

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


def ease_toward(cur: dict, goal: dict, dt: float, tau: float = 0.25) -> dict:
    k = 1.0 - math.exp(-dt / tau)
    return {key: cur[key] + (goal[key] - cur[key]) * k for key in cur}


__all__ = ["Speech", "EXPRESSIONS", "expression_for", "GREETINGS", "ease_toward"]
