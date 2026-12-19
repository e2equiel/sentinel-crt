"""Cut facial features out of public-domain portraits into one RGBA atlas + JSON.

Usage: build_atlas.py RAW_DIR CANDIDATES_JSON OUT_DIR
Coordinates below are hand-marked, normalised to each image (x, y in 0..1).
"""
import json, math, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

A = {  # id: left eye, right eye (viewer's), mouth centre, mouth width, mouth kind
    "000": ((.40, .33), (.64, .33), (.52, .505), .12, "neutral"),
    "003": ((.42, .33), (.63, .33), (.53, .49), .08, "neutral"),
    "005": ((.42, .375), (.58, .375), (.495, .49), .07, "neutral"),
    "010": ((.43, .30), (.63, .30), (.53, .44), .07, "neutral"),
    "016": ((.38, .255), (.60, .255), (.50, .42), .10, "neutral"),
    "018": ((.42, .30), (.60, .30), (.53, .415), .08, "neutral"),
    "021": ((.39, .335), (.62, .335), (.51, .49), .08, "neutral"),
    "040": ((.42, .31), (.55, .31), (.50, .45), .09, "neutral"),
    "046": ((.43, .215), (.61, .22), (.53, .34), .08, "neutral"),
    "050": ((.38, .36), (.58, .34), (.52, .445), .16, "laugh"),
    "068": ((.47, .29), (.58, .29), (.53, .37), .10, "smile"),
    "096": ((.42, .36), (.58, .36), (.50, .48), .08, "neutral"),
    "100": ((.43, .325), (.57, .325), (.50, .42), .06, "neutral"),
    "190": ((.40, .395), (.64, .395), (.52, .64), .14, "neutral"),
    "191": ((.43, .33), (.62, .33), (.53, .50), .10, "neutral"),
    "192": ((.40, .33), (.63, .34), (.52, .475), .25, "smile"),
    "195": (None, None, (.60, .46), .20, "open"),
    "203": ((.38, .34), (.63, .33), (.55, .53), .22, "open"),
    "204": ((.38, .34), (.62, .34), (.52, .53), .26, "open"),
    "007": ((.38, .35), (.60, .35), (.50, .57), .13, "neutral"),
    "199": ((.38, .33), (.62, .33), (.51, .49), .20, "smile"),
    "038": ((.45, .38), (.58, .38), (.53, .50), .08, "neutral"),
}
# Curated after inspecting every cut: only pieces that landed cleanly are kept.
OPEN_EYES = ["003", "010", "018", "021", "046", "096", "007", "038"]
SQUINT_EYES = []
BROWS = ["003", "010", "018", "021", "190", "007", "046"]
NOSES = ["003", "190", "191", "007", "010"]
MOUTHS = ["003", "018", "096", "100", "190", "191", "007", "038", "046", "000", "021", "195", "203", "204", "192"]
BASES = ["007", "000", "190", "021", "003", "096"]
CELL = {"eye": (128, 72), "brow": (128, 56), "nose": (112, 144), "mouth": (192, 112), "base": (320, 400)}

rng = np.random.default_rng(7)


def torn_mask(w, h, feather, rough=0.08, kind="ellipse"):
    """Ellipse with a ragged, low-frequency edge and a soft falloff."""
    yy, xx = np.mgrid[0:h, 0:w]
    nx, ny = (xx + 0.5) / w * 2 - 1, (yy + 0.5) / h * 2 - 1
    ang = np.arctan2(ny, nx)
    r = np.hypot(nx, ny)
    edge = 0.9 + sum(rng.uniform(-rough, rough) / (1 + k / 6) * np.sin(k * ang + rng.uniform(0, 6.28)) for k in (2, 3, 5, 7))
    a = np.clip((edge - r) / feather, 0, 1)
    return (a * 255).astype(np.uint8)


def refine_eye(gray, p, d):
    """Snap a rough eye mark to the darkest blob (the iris/pupil) nearby."""
    r = int(d * 0.28)
    x0, y0 = int(p[0] - r), int(p[1] - r * 0.7)
    win = gray[max(y0, 0):int(p[1] + r * 0.7), max(x0, 0):int(p[0] + r)]
    if win.size == 0:
        return p
    import cv2
    k = int(max(d * 0.08, 3)) | 1
    sm = cv2.GaussianBlur(win.astype(np.float32), (k, k), 0)
    yy, xx = np.unravel_index(np.argmin(sm), sm.shape)
    return (max(x0, 0) + xx, max(y0, 0) + yy)


def refine_mouth(gray, p, w):
    """Snap the mouth mark to the darkest row (the line between the lips)."""
    hw, hh = int(w * 0.35), int(w * 0.3)
    x0, y0 = int(p[0] - hw), int(p[1] - hh)
    win = gray[max(y0, 0):int(p[1] + hh), max(x0, 0):int(p[0] + hw)]
    if win.size == 0:
        return p
    rows = win.astype(np.float32).mean(1)
    rows = np.convolve(rows, np.ones(3) / 3, "same")
    return (p[0], max(y0, 0) + int(np.argmin(rows)))


def aligned(img, le, re, piv):
    """Rotate the image so the eye line is level (around pivot)."""
    if le is None:
        return img
    ang = math.degrees(math.atan2(re[1] - le[1], re[0] - le[0]))
    return img.rotate(ang, resample=Image.BICUBIC, center=piv)


def cut(img, cx, cy, w, h, out_size, feather, rough=0.08):
    box = (int(cx - w / 2), int(cy - h / 2), int(cx + w / 2), int(cy + h / 2))
    piece = img.crop(box).resize(out_size, Image.LANCZOS).convert("RGB")
    rgba = piece.convert("RGBA")
    rgba.putalpha(Image.fromarray(torn_mask(*out_size, feather, rough)))
    return rgba


def main(raw, cands_path, out):
    out.mkdir(parents=True, exist_ok=True)
    cands = json.load(open(cands_path))
    pieces = []  # (kind, tag, src_id, image)
    for sid, (le, re, m, mw, mkind) in A.items():
        img = Image.open(raw / f"{sid}.jpg").convert("RGB")
        W, H = img.size
        px = lambda p: (p[0] * W, p[1] * H)
        gray = np.asarray(img.convert("L"))
        mx, my = px(m)
        if mkind == "neutral":
            mx, my = refine_mouth(gray, (mx, my), mw * W)
        if le is not None:
            L, R = px(le), px(re)
            d = math.hypot(R[0] - L[0], R[1] - L[1])
            if sid in OPEN_EYES:
                L, R = refine_eye(gray, L, d), refine_eye(gray, R, d)
                d = math.hypot(R[0] - L[0], R[1] - L[1])
            mid = ((L[0] + R[0]) / 2, (L[1] + R[1]) / 2)
            img = aligned(img, L, R, mid)
            # after levelling, both eyes sit on y = mid[1], d apart
            L, R = (mid[0] - d / 2, mid[1]), (mid[0] + d / 2, mid[1])
            if sid in OPEN_EYES or sid in SQUINT_EYES:
                tag = "squint" if sid in SQUINT_EYES else "open"
                for side, e in (("l", L), ("r", R)):
                    pieces.append(("eye", f"{tag}_{side}", sid, cut(img, e[0], e[1], d * 0.66, d * 0.37, CELL["eye"], 0.22)))
            if sid in BROWS:
                for side, e in (("l", L), ("r", R)):
                    pieces.append(("brow", side, sid, cut(img, e[0], e[1] - d * 0.36, d * 0.78, d * 0.32, CELL["brow"], 0.3)))
            if sid in NOSES:
                pieces.append(("nose", "n", sid, cut(img, mid[0], mid[1] + d * 0.5, d * 0.55, d * 0.72, CELL["nose"], 0.35, 0.05)))
            if sid in BASES:
                pieces.append(("base", "b", sid, cut(img, mid[0], mid[1] + d * 0.45, d * 2.7, d * 3.4, CELL["base"], 0.12, 0.05)))
        if sid not in MOUTHS:
            continue
        w = mw * W * 1.7
        h = w * (0.75 if mkind in ("open", "laugh") else 0.55)
        pieces.append(("mouth", mkind, sid, cut(img, mx, my, w, h, CELL["mouth"], 0.28)))

    # pack: rows per kind into a 2048-wide atlas
    W_AT = 2048
    x = y = row_h = 0
    placed = []
    for kind in ("base", "mouth", "nose", "eye", "brow"):
        for k, tag, sid, im in [p for p in pieces if p[0] == kind]:
            w, h = im.size
            if x + w > W_AT:
                x, y, row_h = 0, y + row_h, 0
            placed.append((k, tag, sid, im, x, y))
            x += w; row_h = max(row_h, h)
        x, y, row_h = 0, y + row_h, 0
    H_AT = y
    atlas = Image.new("RGBA", (W_AT, H_AT), (0, 0, 0, 0))
    meta = {"size": [W_AT, H_AT], "pieces": []}
    for k, tag, sid, im, px_, py_ in placed:
        atlas.paste(im, (px_, py_))
        meta["pieces"].append({"kind": k, "tag": tag, "src": sid, "rect": [px_, py_, *im.size]})
    atlas.convert("LA").save(out / "face_atlas.png", optimize=True)  # drawn as a duotone: luminance + alpha
    srcs = {}
    for sid in A:
        c = cands[int(sid)]
        srcs[sid] = {"title": c["title"], "page": c["page"], "license": c["license"]}
    meta["sources"] = srcs
    json.dump(meta, open(out / "face_atlas.json", "w"), indent=1)
    from collections import Counter
    print(atlas.size, Counter((p[0], p[1]) for p in placed))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
