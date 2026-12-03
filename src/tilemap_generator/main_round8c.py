"""Round 8c: one Layer-1-only base mountain grown from Julius's stored 10x10 minimum.

Asked for 20x20. A mirror-symmetric diamond with his peak 1 2 3 4 and blunt base 49 73 74 60 exists at
10, 14, 18 and 22 (a 4-column / 4-row period); 20 does not (checked with his catalog pairings and with the
extra pairings from his fixed maps). The largest size <= 20 that only uses pairings from his catalog is 18x18.
The grid below was found by a constraint search (every horizontal, vertical and both diagonal neighbour pairs
must occur in his catalog L1 parts, which include the 10x10 assembly), then frozen here as stored ids.
Layer 1 only; no Layer 2 tilemap.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Dict, List, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import main_parts as mp
from .main_round8 import write_ase_l1

FINAL_18 = np.array([
    [  0,   0,   0,   0,   0,   0,   0,   1,   2,   3,   4,   0,   0,   0,   0,   0,   0,   0],
    [  0,   0,   0,   0,   0,   0,   5,   6,   7,  10,  11,  12,   0,   0,   0,   0,   0,   0],
    [  0,   0,   0,   0,   0,   1,  13,   7,  14,  17,  10,  18,   4,   0,   0,   0,   0,   0],
    [  0,   0,   0,   0,   1,   6,   7,  20,   0,   0,  21,  10,  11,   4,   0,   0,   0,   0],
    [  0,   0,   0,   1,  13,  19,  20,   0,   0,   0,   0,  21,  22,  18,   4,   0,   0,   0],
    [  0,   0,   5,   6,   7,   0,   0,   0,   0,   0,   0,   0,   0,  10,  11,  12,   0,   0],
    [  0,   1,  13,   7,  14,   0,   0,   0,   0,   0,   0,   0,   0,  17,  10,  18,   4,   0],
    [  1,  13,  19,  20,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,  21,  22,  18,   4],
    [ 23,  35,  36,  37,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,  38,  39,  40,  28],
    [ 29,  41,  42,  43,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,  46,  47,  48,  34],
    [ 49,  50,  51,  52,  36,  37,   0,   0,   0,   0,   0,   0,  38,  39,  57,  58,  59,  60],
    [  0,  49,  61,  62,  42,  43,   0,   0,   0,   0,   0,   0,  46,  47,  67,  68,  60,   0],
    [  0,   0,  49,  50,  51,  52,  36,  37,   0,   0,  38,  39,  57,  58,  59,  60,   0,   0],
    [  0,   0,   0,  49,  61,  62,  42,  43,  44,  45,  46,  47,  67,  68,  60,   0,   0,   0],
    [  0,   0,   0,   0,  49,  50,  51,  52,  53,  54,  57,  58,  59,  60,   0,   0,   0,   0],
    [  0,   0,   0,   0,   0,  49,  61,  62,  63,  64,  67,  68,  60,   0,   0,   0,   0,   0],
    [  0,   0,   0,   0,   0,   0,  49,  50,  69,  70,  59,  60,   0,   0,   0,   0,   0,   0],
    [  0,   0,   0,   0,   0,   0,   0,  49,  73,  74,  60,   0,   0,   0,   0,   0,   0,   0],
], dtype=np.int64)

CANVAS = 20      # tiles; the 18x18 mountain sits at (1, 1) inside a one-tile empty border
OFFSET = 1
KINDS = {"H": (0, 1), "V": (1, 0), "D": (1, 1), "A": (1, -1)}


def pairs_of(ids: np.ndarray) -> Set[Tuple[str, int, int]]:
    g = np.pad(ids, 1)
    H, W = g.shape
    out = set()
    for k, (dy, dx) in KINDS.items():
        for y in range(H):
            for x in range(W):
                y2, x2 = y + dy, x + dx
                if 0 <= y2 < H and 0 <= x2 < W:
                    a, b = int(g[y, x]), int(g[y2, x2])
                    if a or b:
                        out.add((k, a, b))
    return out


def catalog_pairs(cat) -> Dict[str, Set[Tuple[str, int, int]]]:
    """Neighbour pairs from his catalog L1 parts, split into the 10x10 assembly and the rest."""
    ten = pairs_of(cat.l1[4].ids)
    rest: Set = set()
    for i, p in enumerate(cat.l1):
        if p.role == "walkable swatch" or i == 4:
            continue
        rest |= pairs_of(p.ids)
    return {"ten": ten, "rest": rest}


def adjacency_report(grid: np.ndarray, cat) -> Dict:
    cp = catalog_pairs(cat)
    allowed = cp["ten"] | cp["rest"]
    mine = pairs_of(grid)
    g = np.pad(grid, 1)
    H, W = g.shape
    occ = {k: 0 for k in KINDS}
    new_occ: List = []
    for k, (dy, dx) in KINDS.items():
        for y in range(H):
            for x in range(W):
                y2, x2 = y + dy, x + dx
                if 0 <= y2 < H and 0 <= x2 < W:
                    a, b = int(g[y, x]), int(g[y2, x2])
                    if a or b:
                        occ[k] += 1
                        if (k, a, b) not in allowed:
                            new_occ.append((k, a, b, y - 1, x - 1))
    return dict(
        occurrences=occ, occurrences_total=sum(occ.values()),
        distinct_pairs=len(mine), in_10x10=len(mine & cp["ten"]),
        only_other_catalog_parts=len((mine - cp["ten"]) & cp["rest"]),
        new_pairs=sorted({t[:3] for t in new_occ}), new_occurrences=new_occ)


def _components(mask: np.ndarray, diag: bool) -> int:
    seen = np.zeros_like(mask)
    n = 0
    nb = [(1, 0), (-1, 0), (0, 1), (0, -1)] + ([(1, 1), (1, -1), (-1, 1), (-1, -1)] if diag else [])
    for y in range(mask.shape[0]):
        for x in range(mask.shape[1]):
            if mask[y, x] and not seen[y, x]:
                n += 1
                q = deque([(y, x)])
                seen[y, x] = True
                while q:
                    a, b = q.popleft()
                    for dy, dx in nb:
                        ny, nx = a + dy, b + dx
                        if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            q.append((ny, nx))
    return n


def _outside(m: np.ndarray) -> np.ndarray:
    pad = np.pad(~m, 1, constant_values=True)
    H, W = pad.shape
    seen = np.zeros_like(pad)
    q = deque([(0, 0)])
    seen[0, 0] = True
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < H and 0 <= nx < W and pad[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                q.append((ny, nx))
    return seen[1:-1, 1:-1]


def shape_report(grid: np.ndarray) -> Dict:
    ys, xs = np.nonzero(grid)
    m = grid != 0
    hole = (~m) & ~_outside(m)
    return dict(
        bbox_h=int(ys.max() - ys.min() + 1), bbox_w=int(xs.max() - xs.min() + 1), cells=int(m.sum()),
        components_4=_components(m, False), components_8=_components(m, True),
        hole_cells=int(hole.sum()), hole_regions=_components(hole, False),
        mirror_symmetric_outline=bool((m == m[:, ::-1]).all()))


def _font(n: int):
    for p in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        try:
            return ImageFont.truetype(p, n)
        except Exception:
            pass
    return ImageFont.load_default()


def render_labeled(ase, ids: np.ndarray, tile_px: int = 64, title: str = "") -> Image.Image:
    """Preview like his reference: checkerboard where empty, blue grid, white id on navy."""
    ts = ase.tilesets[0].tiles
    H, W = ids.shape
    head = 36 if title else 0
    img = Image.new("RGB", (W * tile_px, H * tile_px + head), (24, 24, 28))
    d = ImageDraw.Draw(img)
    if title:
        d.text((8, 8), title, fill=(255, 230, 80), font=_font(18))
    f = _font(max(11, tile_px // 4))
    for y in range(H):
        for x in range(W):
            px, py = x * tile_px, y * tile_px + head
            d.rectangle([px, py, px + tile_px - 1, py + tile_px - 1],
                        fill=(192, 192, 192) if (x + y) % 2 == 0 else (128, 128, 128))
            t = int(ids[y, x])
            if t:
                im = Image.fromarray(ts[t]).convert("RGBA").resize((tile_px, tile_px), Image.NEAREST)
                img.paste(im.convert("RGB"), (px, py), im.split()[-1])
    for y in range(H):
        for x in range(W):
            px, py = x * tile_px, y * tile_px + head
            d.rectangle([px, py, px + tile_px - 1, py + tile_px - 1], outline=(70, 70, 210), width=1)
            t = int(ids[y, x])
            if t:
                s = str(t)
                w = d.textlength(s, font=f)
                bx, by = px + (tile_px - w) / 2 - 3, py + tile_px / 2 - f.size / 2 - 2
                d.rectangle([bx, by, bx + w + 6, by + f.size + 4], fill=(30, 30, 150))
                d.text((bx + 3, by + 2), s, fill=(255, 255, 255), font=f)
    return img


def build(out_dir: Path) -> Dict:
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(out_dir)
    cat = mp.build_catalog()
    rep = dict(adjacency=adjacency_report(FINAL_18, cat), shape=shape_report(FINAL_18))
    assert not rep["adjacency"]["new_pairs"], rep["adjacency"]["new_pairs"]
    assert (rep["shape"]["bbox_h"], rep["shape"]["bbox_w"]) == (18, 18)
    assert rep["shape"]["components_4"] == 1
    canvas = np.zeros((CANVAS, CANVAS), dtype=np.int64)
    canvas[OFFSET:OFFSET + 18, OFFSET:OFFSET + 18] = FINAL_18
    out_dir.mkdir(parents=True, exist_ok=True)
    write_ase_l1(out_dir / "mountain_L1_18x18.aseprite", cat.ase, canvas)
    prev = render_labeled(cat.ase, canvas, 64, "round8c: L1 base mountain 18x18 (canvas 20x20, 1-tile border), stored ids")
    prev.save(out_dir / "mountain_L1_18x18_preview.png")
    left = render_labeled(cat.ase, cat.l1[4].ids, 64, "his L1 minimum 10x10 (catalog #04)")
    right = render_labeled(cat.ase, FINAL_18, 64, "round8c 18x18 (mountain only)")
    sbs = Image.new("RGB", (left.width + right.width + 40, max(left.height, right.height)), (16, 16, 18))
    sbs.paste(left, (0, 0))
    sbs.paste(right, (left.width + 40, 0))
    sbs.save(out_dir / "mountain_L1_18x18_vs_min_ref.png")
    (out_dir / "report.json").write_text(json.dumps(rep, indent=1, default=lambda o: int(o)))
    return rep


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    r = build(a.out)
    print(json.dumps(r["shape"], indent=1))
    ad = r["adjacency"]
    print({k: ad[k] for k in ("occurrences", "occurrences_total", "distinct_pairs", "in_10x10", "only_other_catalog_parts", "new_pairs")})
