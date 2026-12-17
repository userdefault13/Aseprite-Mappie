"""Round 8e: one Layer-1-only L-shaped base mountain, 18x18 tiles, in the approved round-8d square style.

Julius: "make a 18x18 with an L shape near the nw corner" (after approving the 20x20 square).
Elbow in the NW; one arm runs east along the north edge, the other south along the west edge; SE of the box is empty.
Both arms are 10 tiles wide: his NE outer (4 rows) + SE outer (6 rows) corner parts already need 10 rows, and
10 + one W/E edge pair (2) + the 6-row SW/SE outer = 18, so 10 is the only width that fits 18 rows with his parts.
The concave inner corner is his 45-degree jog (catalog #38/#19: 38 / 38 39 / 38 90 91 / 26 94 96 / 32 95 68 60)
meeting the west arm's E edge. Corner parts are pinned verbatim; the rest was found by a constraint search (every
H/V/both-diagonal neighbour pair must be in his catalog L1 parts or his fixed maps) and frozen here as stored ids.
Interior: 15/16 plateau checker, no hole. Layer 1 only.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import numpy as np
from PIL import Image

from . import main_parts as mp
from .main_round8 import write_ase_l1
from .main_round8c import _components, _outside, render_labeled
from .main_round8d import SQUARE_20, adjacency_report

L_18 = np.array([
    [  0,   0,   0,   1,   2,   3,   2,   3,   2,   3,   2,   3,   2,   3,   4,   0,   0,   0],
    [  0,   0,   5,   6,   7,   8,   9,   8,   9,   8,   9,   8,   9,  10,  11,  12,   0,   0],
    [  0,   1,  13,   7,  14,  15,  16,  15,  16,  15,  16,  15,  16,  17,  10,  18,   4,   0],
    [  1,  13,  19,  20,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  21,  22,  18,   4],
    [ 23,  24,  25,  15,  16,  15,  16,  15,  16,  15,  16,  15,  16,  15,  38,  39,  40,  28],
    [ 29,  30,  31,  16,  15,  16,  15,  16,  15,  38,  46,  43,  44,  45,  46,  47,  48,  34],
    [ 23,  24,  25,  15,  16,  15,  16,  15,  38,  39,  57,  52,  53,  54,  57,  58,  59,  60],
    [ 29,  30,  31,  16,  15,  16,  15,  38,  90,  91,  67,  62,  63,  64,  67,  68,  60,   0],
    [ 23,  24,  25,  15,  16,  15,  16,  26,  94,  96,  59,  50,  69,  70,  59,  60,   0,   0],
    [ 29,  30,  31,  16,  15,  16,  15,  32,  95,  68,  60,  49,  73,  74,  60,   0,   0,   0],
    [ 23,  24,  25,  15,  16,  15,  16,  26,  27,  28,   0,   0,   0,   0,   0,   0,   0,   0],
    [ 29,  30,  31,  16,  15,  16,  15,  32,  33,  34,   0,   0,   0,   0,   0,   0,   0,   0],
    [ 23,  35,  36,  37,  16,  15,  38,  39,  40,  28,   0,   0,   0,   0,   0,   0,   0,   0],
    [ 29,  41,  42,  43,  44,  45,  46,  47,  48,  34,   0,   0,   0,   0,   0,   0,   0,   0],
    [ 49,  50,  51,  52,  53,  54,  57,  58,  59,  60,   0,   0,   0,   0,   0,   0,   0,   0],
    [  0,  49,  61,  62,  63,  64,  67,  68,  60,   0,   0,   0,   0,   0,   0,   0,   0,   0],
    [  0,   0,  49,  50,  69,  70,  59,  60,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0],
    [  0,   0,   0,  49,  73,  74,  60,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0],
], dtype=np.int64)

CANVAS = 20
OFFSET = 1
ARM_W = 10


def shape_report(grid: np.ndarray) -> Dict:
    ys, xs = np.nonzero(grid)
    m = grid != 0
    hole = (~m) & ~_outside(m)
    north_arm_rows = [y for y in range(grid.shape[0]) if m[y, grid.shape[1] - 1] or m[y, grid.shape[1] - 4]]
    west_arm_cols = [x for x in range(grid.shape[1]) if m[grid.shape[0] - 1, x] or m[grid.shape[0] - 4, x]]
    return dict(
        bbox_h=int(ys.max() - ys.min() + 1), bbox_w=int(xs.max() - xs.min() + 1), cells=int(m.sum()),
        components_4=_components(m, False), components_8=_components(m, True),
        enclosed_empty_cells=int(hole.sum()),
        north_arm_rows=[int(min(north_arm_rows)), int(max(north_arm_rows))],
        west_arm_cols=[int(min(west_arm_cols)), int(max(west_arm_cols))],
        southeast_quadrant_empty=bool(not m[ARM_W:, ARM_W:].any()),
        fill_cells=int(np.isin(grid, (15, 16)).sum()), uses_101=bool((grid == 101).any()))


PIECES = {
    "NW corner": "NW outer #01, rows 0-3, cols 0-4, verbatim",
    "north arm NE end": "NE outer #03, rows 0-3, cols 13-17, verbatim",
    "north rim": "N edge tiles 2 3 over 9 8 (his N edge #02/#14 stitching, as in round 8d)",
    "north arm south end": "SE outer #10, rows 4-9, cols 14-17, verbatim; its 45-degree cut closes the arm",
    "west edge": "W edge pair #07 (23 24 25 over 29 30 31) repeated 4 times, rows 4-11",
    "west arm south end": "SW outer #09 rows 12-17 cols 0-3 and SE outer #10 rows 12-17 cols 6-9, with 2-pitch S face #11 (44 45 / 53 54 / 63 64 / 69 70 / 73 74) between, ending 49 73 74 60",
    "inner corner": "45-degree jog from his catalog #38 / #19: 38 / 38 39 / 38 90 91 / 26 94 96 / 32 95 68 60 at rows 5-9, cols 7-10, then the W/E edge pair (26 27 28 over 32 33 34) rows 10-11, cols 7-9, into the SE outer at row 12",
    "north arm south face": "the S-face taper of his 10x10 (rows 5-9: 46 43 44 45 46 47 48 34 / 57 52 53 54 57 58 59 60 / ... / 49 73 74 60) between the jog and the SE outer",
    "interior": "15/16 checker (his fill strip #22 / plateau sample #06), no hole, no 101",
}


def build(out_dir: Path) -> Dict:
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(out_dir)
    cat = mp.build_catalog()
    rep = dict(adjacency=adjacency_report(L_18, cat), shape=shape_report(L_18), arm_width=ARM_W, pieces=PIECES)
    assert not rep["adjacency"]["new_pairs"], rep["adjacency"]["new_pairs"]
    assert (rep["shape"]["bbox_h"], rep["shape"]["bbox_w"]) == (18, 18) and rep["shape"]["components_4"] == 1
    canvas = np.zeros((CANVAS, CANVAS), dtype=np.int64)
    canvas[OFFSET:OFFSET + 18, OFFSET:OFFSET + 18] = L_18
    out_dir.mkdir(parents=True, exist_ok=True)
    write_ase_l1(out_dir / "mountain_L1_L18.aseprite", cat.ase, canvas)
    render_labeled(cat.ase, canvas, 56, "round8e: L-shaped L1 base, 18x18 (canvas 20x20, 1-tile border), stored ids").save(
        out_dir / "mountain_L1_L18_preview.png")
    px = 44
    panels = [render_labeled(cat.ase, SQUARE_20, px, "approved round8d square 20x20"),
              render_labeled(cat.ase, L_18, px, "round8e L 18x18")]
    gap = 30
    cmp_ = Image.new("RGB", (sum(p.width for p in panels) + gap, max(p.height for p in panels)), (16, 16, 18))
    x = 0
    for p in panels:
        cmp_.paste(p, (x, 0))
        x += p.width + gap
    cmp_.save(out_dir / "mountain_L1_L18_compare.png")
    (out_dir / "report.json").write_text(json.dumps(rep, indent=1, default=lambda o: int(o)))
    return rep


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    print(json.dumps(build(ap.parse_args().out), indent=1, default=lambda o: int(o)))
