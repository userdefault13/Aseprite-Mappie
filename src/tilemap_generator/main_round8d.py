"""Round 8d: one Layer-1-only SQUARE base mountain, 20x20 tiles.

Julius: "can you make it into a square" (after the 18x18 diamond). A symmetric diamond cannot be 20x20 with his
catalog pairings, but his rectangle parts can: NW/NE outer corners (#01/#03), N edge, W/E edge pairs (#07/#08),
SW/SE outer corners (#09/#10) with the 2-pitch S face (#11) repeated, and the 15/16 plateau fill (#06/#22) inside.
The four corner parts are pinned verbatim. The edge/join cells were found by a constraint search (mirror-symmetric,
every H/V/both-diagonal neighbour pair must occur in his catalog L1 parts or his fixed maps), then frozen here as
stored ids. Layer 1 only; no Layer 2 tilemap.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Set, Tuple

import numpy as np
from PIL import Image

from . import main_parts as mp
from .ase_tilemap import read
from .main_round8 import write_ase_l1
from .main_round8c import FINAL_18, KINDS, _components, _outside, pairs_of, render_labeled

SQUARE_20 = np.array([
    [  0,   0,   0,   1,   2,   2,   3,   2,   3,   2,   3,   2,   3,   2,   3,   3,   4,   0,   0,   0],
    [  0,   0,   5,   6,   7,   9,   8,   9,   8,   9,   8,   9,   8,   9,   8,  10,  11,  12,   0,   0],
    [  0,   1,  13,   7,  14,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  17,  10,  18,   4,   0],
    [  1,  13,  19,  20,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  21,  22,  18,   4],
    [ 23,  24,  25,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  26,  27,  28],
    [ 29,  30,  31,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  32,  33,  34],
    [ 23,  24,  25,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  26,  27,  28],
    [ 29,  30,  31,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  32,  33,  34],
    [ 23,  24,  25,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  26,  27,  28],
    [ 29,  30,  31,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  32,  33,  34],
    [ 23,  24,  25,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  26,  27,  28],
    [ 29,  30,  31,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  32,  33,  34],
    [ 23,  24,  25,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  26,  27,  28],
    [ 29,  30,  31,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  32,  33,  34],
    [ 23,  35,  36,  37,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  38,  39,  40,  28],
    [ 29,  41,  42,  43,  44,  45,  44,  45,  44,  45,  44,  45,  44,  45,  44,  45,  46,  47,  48,  34],
    [ 49,  50,  51,  52,  53,  54,  55,  56,  53,  54,  55,  56,  53,  54,  55,  56,  57,  58,  59,  60],
    [  0,  49,  61,  62,  63,  64,  65,  66,  63,  64,  65,  66,  63,  64,  65,  66,  67,  68,  60,   0],
    [  0,   0,  49,  50,  69,  70,  71,  72,  69,  70,  71,  72,  69,  70,  71,  72,  59,  60,   0,   0],
    [  0,   0,   0,  49,  73,  74,  75,  76,  73,  74,  75,  76,  73,  74,  75,  76,  60,   0,   0,   0],
], dtype=np.int64)

CANVAS = 22
OFFSET = 1
TRAINING = Path.home() / "Desktop" / "mappie-eval-main" / "training"


def catalog_pairs(cat) -> Set[Tuple[str, int, int]]:
    s: Set = set()
    for p in cat.l1:
        if p.role != "walkable swatch":
            s |= pairs_of(p.ids)
    return s


def fixed_map_pairs(cat) -> Tuple[Set, Set, int]:
    """(pairs in his hand-fixed seed-4006 file, pairs in his other fixed training maps, number of maps)."""
    f4006: Set = set()
    fix = mp._fix_path()
    if fix:
        f4006 = pairs_of(read(fix).cels[0].ids)
    other: Set = set()
    n = 0
    for d in sorted(TRAINING.glob("gdc8_round*_fixed")):
        for f in sorted(d.glob("seed*.npz")):
            z = np.load(f)
            if "l1_fixed" in z.files:
                other |= pairs_of(z["l1_fixed"])
                n += 1
    return f4006, other, n


def adjacency_report(grid: np.ndarray, cat) -> Dict:
    A = catalog_pairs(cat)
    F, O, n_maps = fixed_map_pairs(cat)
    mine = pairs_of(grid)
    g = np.pad(grid, 1)
    H, W = g.shape
    occ = {k: 0 for k in KINDS}
    for k, (dy, dx) in KINDS.items():
        for y in range(H):
            for x in range(W):
                y2, x2 = y + dy, x + dx
                if 0 <= y2 < H and 0 <= x2 < W and (g[y, x] or g[y2, x2]):
                    occ[k] += 1
    b_only = mine - A
    return dict(
        occurrences=occ, occurrences_total=sum(occ.values()), distinct_pairs=len(mine),
        in_catalog_parts=len(mine & A), not_in_catalog=len(b_only),
        not_in_catalog_but_in_4006_hand_fix=len(b_only & F),
        not_in_catalog_only_in_other_fixed_maps=len((b_only - F) & O),
        new_pairs=sorted(p for p in mine if p not in A and p not in F and p not in O),
        fixed_maps_scanned=n_maps)


def shape_report(grid: np.ndarray) -> Dict:
    ys, xs = np.nonzero(grid)
    m = grid != 0
    hole = (~m) & ~_outside(m)
    ids = set(int(v) for v in grid.flat if v)
    return dict(
        bbox_h=int(ys.max() - ys.min() + 1), bbox_w=int(xs.max() - xs.min() + 1), cells=int(m.sum()),
        components_4=_components(m, False), components_8=_components(m, True),
        enclosed_empty_cells=int(hole.sum()), mirror_symmetric=bool((m == m[:, ::-1]).all()),
        fill_cells=int(np.isin(grid, (15, 16)).sum()), uses_101=bool((grid == 101).any()), ids_used=len(ids))


def build(out_dir: Path) -> Dict:
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(out_dir)
    cat = mp.build_catalog()
    rep = dict(adjacency=adjacency_report(SQUARE_20, cat), shape=shape_report(SQUARE_20))
    assert not rep["adjacency"]["new_pairs"], rep["adjacency"]["new_pairs"]
    assert (rep["shape"]["bbox_h"], rep["shape"]["bbox_w"]) == (20, 20) and rep["shape"]["components_4"] == 1
    canvas = np.zeros((CANVAS, CANVAS), dtype=np.int64)
    canvas[OFFSET:OFFSET + 20, OFFSET:OFFSET + 20] = SQUARE_20
    out_dir.mkdir(parents=True, exist_ok=True)
    write_ase_l1(out_dir / "mountain_L1_square20.aseprite", cat.ase, canvas)
    render_labeled(cat.ase, canvas, 56, "round8d: L1 base mountain, square 20x20 (canvas 22x22, 1-tile border), stored ids").save(
        out_dir / "mountain_L1_square20_preview.png")
    px = 40
    panels = [render_labeled(cat.ase, cat.l1[4].ids, px, "his L1 minimum 10x10 (catalog #04)"),
              render_labeled(cat.ase, FINAL_18, px, "round8c 18x18 diamond"),
              render_labeled(cat.ase, SQUARE_20, px, "round8d 20x20 square")]
    gap = 30
    cmp_ = Image.new("RGB", (sum(p.width for p in panels) + gap * 2, max(p.height for p in panels)), (16, 16, 18))
    x = 0
    for p in panels:
        cmp_.paste(p, (x, 0))
        x += p.width + gap
    cmp_.save(out_dir / "mountain_L1_square20_compare.png")
    (out_dir / "report.json").write_text(json.dumps(rep, indent=1, default=lambda o: int(o)))
    return rep


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    r = build(ap.parse_args().out)
    print(json.dumps(r, indent=1, default=lambda o: int(o)))
