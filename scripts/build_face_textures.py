"""Align public-domain portraits to one template so they can be stitched into a single face.

Usage: build_face_textures.py RAW_DIR CANDIDATES_JSON OUT_DIR [ids...]

Each portrait is warped with the affine transform that puts its eyes and mouth
on the template points below, converted to grey, equalised so patches from
different paintings sit together, and packed into ``faces.png`` (grey in R)
with ``faces.json`` describing the grid. Eye and mouth marks come from
``build_face_atlas.py``.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from build_face_atlas import A, refine_eye, refine_mouth  # noqa: E402

W, H = 256, 320
EYE_L, EYE_R, MOUTH = (84.5, 134.0), (171.5, 134.0), (128.0, 225.0)
COLS = 6


def align(path, marks):
    img = cv2.imread(str(path))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    le, re, m, mw, kind = marks
    px = lambda p: (p[0] * w, p[1] * h)  # noqa: E731
    L, R, M = px(le), px(re), px(m)
    d = float(np.hypot(R[0] - L[0], R[1] - L[1]))
    L, R = refine_eye(gray, L, d), refine_eye(gray, R, d)
    if kind == "neutral":
        M = refine_mouth(gray, M, mw * w)
    T = cv2.getAffineTransform(np.float32([L, R, M]), np.float32([EYE_L, EYE_R, MOUTH]))
    out = cv2.warpAffine(gray, T, (W, H), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)
    out = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(out)
    yy, xx = np.mgrid[0:H, 0:W]
    face = ((xx - 128) / 100) ** 2 + ((yy - 180) / 130) ** 2 < 1
    f = out.astype(np.float32)
    f = (f - f[face].mean()) / (f[face].std() + 1e-3) * 46 + 128
    return np.clip(f, 0, 255).astype(np.uint8)


def main(raw, cands, out, ids):
    raw, out = Path(raw), Path(out)
    cands = json.loads(Path(cands).read_text())
    out.mkdir(parents=True, exist_ok=True)
    ids = ids or [k for k, v in A.items() if v[0] is not None]
    rows = (len(ids) + COLS - 1) // COLS
    sheet = np.zeros((rows * H, COLS * W, 3), np.uint8)
    for i, sid in enumerate(ids):
        g = align(raw / f"{sid}.jpg", A[sid])
        r, c = divmod(i, COLS)
        sheet[r * H:(r + 1) * H, c * W:(c + 1) * W] = g[:, :, None]
    cv2.imwrite(str(out / "faces.png"), sheet[:, :, 0], [cv2.IMWRITE_PNG_COMPRESSION, 9])
    meta = {"cell": [W, H], "cols": COLS, "rows": rows, "ids": ids,
            "eye_l": [EYE_L[0] / W, EYE_L[1] / H], "eye_r": [EYE_R[0] / W, EYE_R[1] / H],
            "mouth": [MOUTH[0] / W, MOUTH[1] / H],
            "sources": {sid: {k: cands[int(sid)][k] for k in ("title", "page", "license")} for sid in ids}}
    (out / "faces.json").write_text(json.dumps(meta, indent=1))
    print(len(ids), "faces", sheet.shape)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
