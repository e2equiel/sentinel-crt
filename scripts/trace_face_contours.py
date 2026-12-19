"""Trace the contour lines of the face concept image into polylines for the face module.

The concept image (Gemini, proposal 3 "contour lines", synthetic) is not kept in
the repository. Run once with its path to rebuild ``sentinel/assets/face/contours.npz``::

    python scripts/trace_face_contours.py .cache-gl/face-proposals/3-contour-lines.jpeg

The lines are mapped to the face template (``u`` right, ``v`` down) by the two pupils
and the centre of the mouth, so the animated eyes and mouth land on the drawn ones.
Lines inside the eye openings and along the mouth slit are dropped: the module draws
its own lids, irises and mouth on top.
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

# where the features sit in the 2304x1728 concept image (pixels)
PUPIL_L = (914.0, 765.0)
PUPIL_R = (1390.0, 765.0)
MOUTH_Y = 1235.0                 # centre of the mouth slit
FACE_BOX = (630, 170, 1690, 1630)  # x0, y0, x1, y1
# where they sit in the template (see render.py)
EYE_U = (0.33, 0.67)
EYE_V = 0.419
MOUTH_V = 0.735

OUT = Path(__file__).resolve().parents[1] / "sentinel" / "assets" / "face" / "contours.npz"


def thin(img: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning of a 0/1 image."""
    img = img.copy().astype(np.uint8)
    while True:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            n = [p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:], p[2:, 2:],
                 p[2:, 1:-1], p[2:, :-2], p[1:-1, :-2], p[:-2, :-2]]  # P2..P9
            b = sum(x.astype(np.int32) for x in n)
            a = sum(((n[i] == 0) & (n[(i + 1) % 8] == 1)).astype(np.int32) for i in range(8))
            if step == 0:
                c1 = n[0] * n[2] * n[4]
                c2 = n[2] * n[4] * n[6]
            else:
                c1 = n[0] * n[2] * n[6]
                c2 = n[0] * n[4] * n[6]
            kill = (img == 1) & (b >= 2) & (b <= 6) & (a == 1) & (c1 == 0) & (c2 == 0)
            if kill.any():
                img[kill] = 0
                changed = True
        if not changed:
            return img


def trace(skel: np.ndarray):
    """Split a one-pixel skeleton into ordered pixel paths (junction pixels are dropped)."""
    def degree(img):
        p = np.pad(img.astype(np.int32), 1)
        h, w = img.shape
        return sum(p[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]
                   for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx) * img

    simple = skel.copy()
    simple[degree(skel) > 2] = 0
    n, labels = cv2.connectedComponents(simple, connectivity=8)
    deg = degree(simple)
    paths = []
    for lab in range(1, n):
        ys, xs = np.nonzero(labels == lab)
        pts = set(zip(ys.tolist(), xs.tolist()))
        ends = [pt for pt in pts if deg[pt] == 1]
        cur = ends[0] if ends else next(iter(pts))
        path = [cur]
        seen = {cur}
        while True:
            y, x = cur
            nxt = None
            for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                c = (y + dy, x + dx)
                if c in pts and c not in seen:
                    nxt = c
                    break
            if nxt is None:
                break
            path.append(nxt)
            seen.add(nxt)
            cur = nxt
        paths.append(np.array(path, np.float32)[:, ::-1])  # (x, y)
    return paths


def link(paths, reach: float = 18.0, max_cost: float = 0.6):
    """Join path ends that continue each other across small gaps (junctions, dashes)."""
    paths = [p for p in paths if len(p) >= 2]
    ends = []                          # (path, is_tail, position, outward direction)
    for i, p in enumerate(paths):
        for tail in (False, True):
            a, b = (p[-1], p[max(0, len(p) - 6)]) if tail else (p[0], p[min(len(p) - 1, 5)])
            d = a - b
            ends.append((i, tail, a, d / (np.linalg.norm(d) + 1e-6)))
    pos = np.array([e[2] for e in ends])
    cand = []
    for a, (i, ta, pa, da) in enumerate(ends):
        dist = np.linalg.norm(pos - pa, axis=1)
        for b in np.nonzero((dist < reach) & (dist > 0))[0]:
            if b <= a or ends[b][0] == i:
                continue
            gap = (pos[b] - pa) / dist[b]
            db = ends[b][3]
            # both ends point at each other, roughly along the gap
            cost = (1 - da @ gap) + (1 + db @ gap) + (1 + da @ db)
            if cost < max_cost:
                cand.append((cost + 0.2 * dist[b] / reach, a, b))
    partner = {}
    root = list(range(len(paths)))     # keeps chains from closing on themselves

    def find(x):
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x

    for _, a, b in sorted(cand):
        if a in partner or b in partner:
            continue
        ra, rb = find(ends[a][0]), find(ends[b][0])
        if ra == rb:
            continue
        partner[a], partner[b] = b, a
        root[ra] = rb
    # walk each chain from a free end
    used = set()
    out = []
    for start in range(len(ends)):
        i = ends[start][0]
        if i in used or start in partner:
            continue
        chain, e = [], start
        while True:
            j, tail = ends[e][0], ends[e][1]
            used.add(j)
            chain.append(paths[j][::-1] if tail else paths[j])
            other = e ^ 1                  # the opposite end of the same path
            if other not in partner:
                break
            e = partner[other]
        out.append(np.concatenate(chain))
    out += [p for i, p in enumerate(paths) if i not in used]   # closed loops of fragments
    return out


def to_template(xy: np.ndarray) -> np.ndarray:
    su = (EYE_U[1] - EYE_U[0]) / (PUPIL_R[0] - PUPIL_L[0])
    sv = (MOUTH_V - EYE_V) / (MOUTH_Y - PUPIL_L[1])
    xc = (PUPIL_L[0] + PUPIL_R[0]) / 2
    return np.stack([0.5 + (xy[:, 0] - xc) * su, EYE_V + (xy[:, 1] - PUPIL_L[1]) * sv], 1)


def keep(uv: np.ndarray) -> np.ndarray:
    """False where the module draws its own eyes or mouth slit."""
    ok = np.ones(len(uv), bool)
    for eu in EYE_U:
        t = (uv[:, 0] - eu) / 0.088
        rel = uv[:, 1] - EYE_V
        ok &= ~((np.abs(t) < 1.0) & (rel > -0.040 * np.sqrt(np.clip(1 - t * t, 0, 1)) - 0.004)
                & (rel < 0.030 * np.sqrt(np.clip(1 - t * t, 0, 1)) + 0.004))
    t = (uv[:, 0] - 0.5) / 0.152
    slit = MOUTH_V - 0.014 * t * t
    ok &= ~((np.abs(t) < 1.06) & (np.abs(uv[:, 1] - slit) < 0.007))
    return ok


def main(path: str) -> None:
    img = cv2.imread(path)
    if img is None:
        raise SystemExit(f"cannot read {path}")
    x0, y0, x1, y1 = FACE_BOX
    g = img[:, :, 1].astype(np.float32)
    top = g - cv2.morphologyEx(g, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    mask = np.zeros(g.shape, np.uint8)
    soft = cv2.GaussianBlur(top, (0, 0), 1.6)    # fills the dashes of the drawn lines
    mask[y0:y1, x0:x1] = (soft[y0:y1, x0:x1] > 32).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    skel = thin(mask)

    # the dots are round blobs wider than any line
    blobs = cv2.morphologyEx(top, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    bmask = np.zeros(g.shape, np.uint8)
    bmask[y0:y1, x0:x1] = (blobs[y0:y1, x0:x1] > 60).astype(np.uint8)
    n, _, stats, cent = cv2.connectedComponentsWithStats(bmask)
    dots = [cent[i] for i in range(1, n) if 6 <= stats[i, cv2.CC_STAT_AREA] <= 600]

    lines = []
    for p in link(trace(skel)):
        if np.ptp(p, axis=0).max() < 14:
            continue
        if len(p) > 9:                     # take the pixel stairs out before simplifying
            k = np.ones(7, np.float32) / 7
            pad = np.pad(p, ((3, 3), (0, 0)), mode="edge")
            p = np.stack([np.convolve(pad[:, 0], k, "valid"), np.convolve(pad[:, 1], k, "valid")], 1)
        p = cv2.approxPolyDP(p.astype(np.float32).reshape(-1, 1, 2), 0.8, False).reshape(-1, 2)
        uv = to_template(p.astype(np.float32))
        ok = keep(uv)
        run = []
        for pt, good in zip(uv, ok):
            if good:
                run.append(pt)
            else:
                if len(run) > 1:
                    lines.append(np.array(run, np.float32))
                run = []
        if len(run) > 1:
            lines.append(np.array(run, np.float32))
    dots_uv = to_template(np.array(dots, np.float32)) if dots else np.zeros((0, 2), np.float32)
    dots_uv = dots_uv[keep(dots_uv)]

    verts = np.concatenate(lines).astype(np.float32)
    starts = np.cumsum([0] + [len(l) for l in lines[:-1]])
    seg = np.concatenate([np.stack([np.arange(s, s + len(l) - 1), np.arange(s + 1, s + len(l))], 1)
                          for s, l in zip(starts, lines)]).astype(np.int32)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT, verts=verts.astype(np.float16), segments=seg, dots=dots_uv.astype(np.float16))
    print(f"{len(lines)} lines, {len(verts)} vertices, {len(seg)} segments, {len(dots_uv)} dots -> {OUT}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
