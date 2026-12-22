"""Stamp builder — grow formations from granular tree combos (not full stamps)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
from PIL import Image

import packer as tree_packer

Keep = Tuple[int, int]


def align_keep_rows(keeps: Sequence[Keep]) -> List[Keep]:
    """Put every south step on dy=5 so canopy seams meet.

    Map keeps mix a 5-row step and a 6-row step. A 6-row step sits one
    tile too low, so the south canopy misses the north seam. Same-row
    neighbors stay on the same painted row.
    """
    nodes = {(int(y), int(x)) for y, x in keeps}
    if not nodes:
        return []
    adj: Dict[Keep, List[Tuple[Keep, int, int]]] = {n: [] for n in nodes}
    for y, x in nodes:
        if (y, x + 6) in nodes:
            adj[(y, x)].append(((y, x + 6), 6, 0))
            adj[(y, x + 6)].append(((y, x), -6, 0))
        for dy in (5, 6):
            for dx in (-3, 3):
                if (y + dy, x + dx) in nodes:
                    adj[(y, x)].append(((y + dy, x + dx), dx, 5))
                    adj[(y + dy, x + dx)].append(((y, x), -dx, -5))
    seen: Set[Keep] = set()
    painted: Dict[Keep, Keep] = {}
    for n in nodes:
        if n in seen:
            continue
        stack = [n]
        seen.add(n)
        comp = []
        while stack:
            u = stack.pop()
            comp.append(u)
            for v, _, _ in adj[u]:
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        root = min(comp)
        painted[root] = root
        queue = [root]
        while queue:
            u = queue.pop(0)
            uy, ux = painted[u]
            for v, dx, dy in adj[u]:
                nxt = (uy + dy, ux + dx)
                if v not in painted:
                    painted[v] = nxt
                    queue.append(v)
    return sorted(set(painted.values()))

BORDER_DIRS: List[Tuple[str, int, int]] = [
    ("E", 0, 6),
    ("W", 0, -6),
    ("SE", 5, 3),
    ("SW", 5, -3),
    ("NE", -5, 3),
    ("NW", -5, -3),
]

# Full single anatomy (8×10), aligned to original stamp.
# Pieces: W/E top (1–3 / 4–6), W/E edge (7…38 / 14…45),
# W/E canopy base (ox 1–3 / 4–6, oy 1–5),
# W/E trunk edge (46/54 and 53/61), W/E trunk base, feet 68–69 / 70–71.
# Open eyes: left 48–49 (oy6 ox2–3), right 50–51 (oy6 ox4–5).
# S trees stay open. N trees use closed eyes when those tiles exist.
TREE_ROWS: List[List[int]] = [
    [0, 1, 2, 3, 4, 5, 6, 0],           # oy0 top
    [7, 8, 9, 10, 11, 12, 13, 14],      # oy1  mid 8–13
    [15, 16, 17, 18, 19, 20, 21, 22],   # oy2  mid 16–21
    [23, 24, 25, 26, 27, 28, 29, 30],   # oy3  mid 24–29
    [31, 32, 33, 34, 34, 35, 36, 37],   # oy4  mid 32–36
    [38, 39, 40, 41, 42, 43, 44, 45],   # oy5  mid 39–44
    [46, 47, 48, 49, 50, 51, 52, 53],   # oy6 trunk
    [54, 55, 56, 57, 58, 59, 60, 61],   # oy7 trunk
    [0, 62, 63, 64, 65, 66, 67, 0],     # oy8 trunk lower
    [0, 0, 68, 69, 70, 71, 0, 0],       # oy9 feet
]

# Side-by-side when a BL+BR pair sits in front of this connection.
BLBR_JOIN_CELLS: List[List[int]] = [
    [1, 6, 13], [1, 7, 8],
    [2, 6, 21], [2, 7, 16],
    [3, 6, 29], [3, 7, 24],
    [4, 6, 72], [4, 7, 73],
    [5, 6, 77], [5, 7, 78],
    [6, 6, 10], [6, 7, 11],
    [7, 6, 18], [7, 7, 19],
    [8, 6, 26], [8, 7, 27],
]
# Side-by-side when no BL+BR pair sits in front. Canopy, then the trunk.
SIDE_TRUNK_CELLS: List[List[int]] = [
    [1, 6, 13], [1, 7, 8],
    [2, 6, 21], [2, 7, 16],
    [3, 6, 29], [3, 7, 24],
    [4, 6, 36], [4, 7, 32],
    [5, 6, 44], [5, 7, 39],
    [6, 6, 52], [6, 7, 47],
    [7, 6, 60], [7, 7, 55],
    [8, 6, 67], [8, 7, 62],
]


def _south_link(y: int, x: int, placed_set: Set[Keep], side: str):
    """SW/SE neighbor at dy=5 (native) or dy=6 (front row already on the map)."""
    dx = -3 if side == "sw" else 3
    for dy in (5, 6):
        pos = (y + dy, x + dx)
        if pos in placed_set:
            return dy, pos
    return None


def _has_north_tree(y: int, x: int, placed_set: Set[Keep]) -> bool:
    for dy in (5, 6):
        if (y - dy, x - 3) in placed_set or (y - dy, x + 3) in placed_set:
            return True
    return False


def _blbr_in_front(y: int, x: int, placed_set: Set[Keep]) -> bool:
    """True when any south tree sits in front of this side-by-side join.

    A lone pair (nothing in front) keeps the trunk column. A tree under the
    join, or a BL+BR pair in front, uses the connector column instead.
    """
    for dy in (5, 6):
        if (y + dy, x + 3) in placed_set:
            return True
        if (y + dy, x - 3) in placed_set and (y + dy, x + 9) in placed_set:
            return True
    return False


def _side_join_cells(y: int, x: int, placed_set: Set[Keep]) -> List[List[int]]:
    if _blbr_in_front(y, x, placed_set):
        return BLBR_JOIN_CELLS
    return SIDE_TRUNK_CELLS


def _apply_default_blbr(
    grid: np.ndarray,
    placed: Sequence[Keep],
    placed_set: Set[Keep],
    local,
) -> None:
    """Paint the side-by-side column. Trunk column if nothing is in front."""
    H, W = grid.shape
    for y, x in placed:
        if (y, x + 6) not in placed_set:
            continue
        ly, lx = local(y, x)
        for oy, ox, tid in _side_join_cells(y, x, placed_set):
            yy, xx = ly + oy, lx + ox
            if 0 <= yy < H and 0 <= xx < W and tid > 0:
                grid[yy, xx] = tid


# Same-row join strip from authored double (ox 6–7): replaces BL east + BR west.
# Built from double stamp when available; fallback pattern:
DOUBLE_JOIN_COLS: List[List[int]] = [
    [6, 1],
    [13, 8],
    [21, 16],
    [29, 24],
    [36, 32],
    [44, 39],
    [52, 47],
    [60, 55],
    [67, 62],
    [71, 68],
]


def available_borders(keeps: Sequence[Keep]) -> List[Dict[str, Any]]:
    placed: Set[Keep] = {(int(y), int(x)) for y, x in keeps}
    slots: Dict[Keep, Dict[str, Any]] = {}
    for y, x in sorted(placed):
        for name, dy, dx in BORDER_DIRS:
            ny, nx = y + dy, x + dx
            if (ny, nx) in placed:
                continue
            key = (ny, nx)
            if key not in slots:
                slots[key] = {"y": ny, "x": nx, "dirs": [], "from": []}
            slots[key]["dirs"].append(name)
            slots[key]["from"].append([y, x])
    return [slots[k] for k in sorted(slots.keys())]


def _leading_blank_rows(ids: np.ndarray) -> int:
    """Stamps are cropped with a blank pad row above the canopy."""
    pad = 0
    for row in ids:
        if any(int(t) > 0 for t in row):
            break
        pad += 1
    return pad


def _load_double_join_cols(stamps: Dict[str, Dict[str, Any]]) -> List[List[int]]:
    """ox 6–7 of authored double stamp = BL-east | BR-west replacement.

    Skip the leading blank pad so oy 0 is the canopy top, not the pad.
    """
    dbl = stamps.get("double", {}).get("ids")
    if dbl is None or dbl.shape[1] < 8:
        return [row[:] for row in DOUBLE_JOIN_COLS]
    body = dbl[_leading_blank_rows(dbl):]
    out = []
    for oy in range(min(10, body.shape[0])):
        out.append([int(body[oy, 6]), int(body[oy, 7])])
    while len(out) < len(DOUBLE_JOIN_COLS):
        out.append(DOUBLE_JOIN_COLS[len(out)][:])
    return out


def _paint_tree(
    grid: np.ndarray,
    ky: int,
    kx: int,
    *,
    drop_west: bool = False,
    drop_east: bool = False,
) -> None:
    """Paint one tree from granular rows. Optionally drop west (ox0) or east (ox7) rim."""
    H, W = grid.shape
    for oy, row in enumerate(TREE_ROWS):
        for ox, tid in enumerate(row):
            if tid <= 0:
                continue
            if drop_west and ox == 0:
                continue
            if drop_east and ox == 7:
                continue
            y, x = ky + oy, kx + ox
            if 0 <= y < H and 0 <= x < W:
                grid[y, x] = tid


def _restore_canopy_base(
    grid: np.ndarray,
    placed: Sequence[Keep],
    placed_set: Set[Keep],
    local,
) -> None:
    """Every tree keeps the single-tree canopy (oy 0–5).

    Same-row join columns are left alone. South trees are written last,
    so their canopy covers the north tree where the footprints overlap.
    """
    H, W = grid.shape
    for y, x in sorted(placed):
        ly, lx = local(y, x)
        skip = set()
        if (y, x - 6) in placed_set:
            skip.update((0, 1))
        if (y, x + 6) in placed_set:
            skip.update((6, 7))
        for oy in range(6):
            for ox, tid in enumerate(TREE_ROWS[oy]):
                if ox in skip or tid <= 0:
                    continue
                yy, xx = ly + oy, lx + ox
                if 0 <= yy < H and 0 <= xx < W:
                    grid[yy, xx] = tid


def _south_covers(y: int, x: int, wy: int, wx: int, placed_set: Set[Keep], side: str) -> bool:
    """True when the BL (SW) or BR (SE) footprint contains world cell (wy, wx)."""
    link = _south_link(y, x, placed_set, side)
    if not link:
        return False
    _, (sy, sx) = link
    return sy <= wy < sy + 10 and sx <= wx < sx + 8


def _hide_trunks_behind_south(
    grid: np.ndarray,
    placed: Sequence[Keep],
    placed_set: Set[Keep],
    local,
) -> None:
    """South canopy hides the north trunk only on the side that has a south tree.

    One neighbor (BL or BR): the opposite side keeps the north trunk.
    Both: the south canopies cover the whole trunk.
    """
    H, W = grid.shape
    for y, x in placed:
        sw = _south_link(y, x, placed_set, "sw") is not None
        se = _south_link(y, x, placed_set, "se") is not None
        if not sw and not se:
            continue
        ly, lx = local(y, x)
        for oy in range(6, 10):
            for ox in range(8):
                wy, wx = y + oy, x + ox
                if _south_covers(y, x, wy, wx, placed_set, "sw") or _south_covers(
                    y, x, wy, wx, placed_set, "se"
                ):
                    continue
                yy, xx = ly + oy, lx + ox
                if 0 <= yy < H and 0 <= xx < W:
                    grid[yy, xx] = TREE_ROWS[oy][ox]


def _clip_to_footprints(
    grid: np.ndarray,
    placed: Sequence[Keep],
    local,
) -> None:
    """Clear any tile not inside a placed tree's 8×10 footprint."""
    H, W = grid.shape
    mask = np.zeros((H, W), dtype=bool)
    for y, x in placed:
        ly, lx = local(y, x)
        for oy in range(10):
            for ox in range(8):
                yy, xx = ly + oy, lx + ox
                if 0 <= yy < H and 0 <= xx < W:
                    mask[yy, xx] = True
    grid[~mask] = 0


def _paint_same_row_join(grid: np.ndarray, west: Keep, join_cols: List[List[int]]) -> None:
    """Paint the side-by-side column: canopy, seam, then 10|11, 18|19, 26|27."""
    del join_cols
    H, W = grid.shape
    wy, wx = west
    for oy, ox, tid in SIDE_TRUNK_CELLS:
        if tid <= 0:
            continue
        y, x = wy + oy, wx + ox
        if 0 <= y < H and 0 <= x < W:
            grid[y, x] = tid


def _blit_arr(dst: np.ndarray, src: np.ndarray, oy0: int, ox0: int) -> None:
    H, W = dst.shape
    for iy in range(src.shape[0]):
        for ix in range(src.shape[1]):
            tid = int(src[iy, ix])
            if tid <= 0:
                continue
            y, x = oy0 + iy, ox0 + ix
            if 0 <= y < H and 0 <= x < W:
                dst[y, x] = tid


def _paint_ns_connectors_clipped(
    grid: np.ndarray,
    n: Keep,
    stamps: Dict[str, Dict[str, Any]],
) -> None:
    """Paint only connector tiles (≥72) in N↔BL and N↔BR footprint overlaps.

    Does not rewrite BL/BR west/east body — that was the west-side breakage.
    """
    one = stamps["1n_2s"]["ids"]
    H, W = grid.shape
    # 1n_2s space: N at (0,3), BL at (5,0), BR at (5,6)
    # World origin of stamp = (n.y, n.x-3)
    oy0, ox0 = n[0], n[1] - 3

    # Clip regions in 1n_2s-local coords (8×10 intersections):
    # N∩BL: N(0,3)-(8,13) ∩ BL(5,0)-(13,8) → y5-10, x3-8
    # N∩BR: N(0,3)-(8,13) ∩ BR(5,6)-(13,14) → y5-10, x6-11
    regions = [
        (5, 3, 10, 8),   # N-BL
        (5, 6, 10, 11),  # N-BR
    ]
    for y0, x0, y1, x1 in regions:
        for oy in range(y0, min(y1, one.shape[0])):
            for ox in range(x0, min(x1, one.shape[1])):
                tid = int(one[oy, ox])
                if tid < 72:
                    continue
                y, x = oy0 + oy, ox0 + ox
                if 0 <= y < H and 0 <= x < W:
                    grid[y, x] = tid


def _diff_cells(stamp: np.ndarray, base: np.ndarray) -> List[Tuple[int, int, int]]:
    cells: List[Tuple[int, int, int]] = []
    for oy in range(stamp.shape[0]):
        for ox in range(stamp.shape[1]):
            authored, stacked = int(stamp[oy, ox]), int(base[oy, ox])
            if authored > 0 and authored != stacked:
                cells.append((oy, ox, authored))
    return cells


def _content_join_cells(stamp: np.ndarray, cells: List[Tuple[int, int, int]]) -> List[Tuple[int, int, int]]:
    """Stamp rows include a blank pad. Tree oy 0 is the canopy, not that pad."""
    pad = _leading_blank_rows(stamp)
    out = []
    for oy, ox, tid in cells:
        cy = oy - pad
        if cy >= 0:
            out.append((cy, ox, tid))
    return out


def _se_join_cells(stamps: Dict[str, Dict[str, Any]]) -> List[Tuple[int, int, int]]:
    """Cells the SE-join combo paints. Default for every TL→BR pair."""
    se = stamps["se_double"]["ids"]
    single = stamps["single"]["ids"]
    base = np.zeros_like(se)
    _blit_arr(base, single, 0, 0)
    _blit_arr(base, single, 5, 3)
    return _content_join_cells(se, _diff_cells(se, base))


def _sw_join_cells(stamps: Dict[str, Dict[str, Any]]) -> List[Tuple[int, int, int]]:
    sw = stamps["sw_double"]["ids"]
    single = stamps["single"]["ids"]
    base = np.zeros_like(sw)
    _blit_arr(base, single, 0, 3)
    _blit_arr(base, single, 5, 0)
    return _content_join_cells(sw, _diff_cells(sw, base))


def _apply_default_pair_joins(
    grid: np.ndarray,
    placed: Sequence[Keep],
    placed_set: Set[Keep],
    stamps: Dict[str, Dict[str, Any]],
    local,
) -> None:
    """Paint the default SE/SW join after canopy restore so it stays put."""
    n12 = {
        (y, x)
        for y, x in placed
        if _south_link(y, x, placed_set, "sw") and _south_link(y, x, placed_set, "se")
    }
    se_cells = _se_join_cells(stamps)
    sw_cells = _sw_join_cells(stamps)
    H, W = grid.shape
    for y, x in placed:
        if (y, x) in n12:
            continue
        se_link = _south_link(y, x, placed_set, "se")
        if se_link:
            shift = se_link[0] - 5
            ly, lx = local(y, x)
            for oy, ox, tid in se_cells:
                yy, xx = ly + oy + shift, lx + ox
                if 0 <= yy < H and 0 <= xx < W:
                    grid[yy, xx] = tid
        sw_link = _south_link(y, x, placed_set, "sw")
        if sw_link:
            shift = sw_link[0] - 5
            ly, lx = local(y, x - 3)
            for oy, ox, tid in sw_cells:
                yy, xx = ly + oy + shift, lx + ox
                if 0 <= yy < H and 0 <= xx < W:
                    grid[yy, xx] = tid


def _paint_se_join_cells(
    grid: np.ndarray,
    n: Keep,
    stamps: Dict[str, Dict[str, Any]],
) -> None:
    """SE join cells clipped to N∩S footprint intersection (ox3-7, oy5-9)."""
    se = stamps["se_double"]["ids"]
    single = stamps["single"]["ids"]
    base = np.zeros_like(se)
    _blit_arr(base, single, 0, 0)
    _blit_arr(base, single, 5, 3)
    H, W = grid.shape
    ny, nx = n
    for oy in range(5, min(10, se.shape[0])):
        for ox in range(3, min(8, se.shape[1])):
            o, c = int(se[oy, ox]), int(base[oy, ox])
            if o > 0 and o != c:
                y, x = ny + oy, nx + ox
                if 0 <= y < H and 0 <= x < W:
                    grid[y, x] = o


def _horizontal_seam_cells(
    y: int,
    x: int,
    placed_set: Set[Keep],
) -> List[Tuple[int, int, int]]:
    """N–S horizontal overlap on this tree.

    oy 5 is the wide connector row where the north canopy meets the south
    trees. A same-row neighbor changes the shared rim of that row to 77|78
    (authored 2×2 / 2N1S). oy 4 of that rim is 72|73.
    """
    sw_link = _south_link(y, x, placed_set, "sw")
    se_link = _south_link(y, x, placed_set, "se")
    sw = sw_link is not None
    se = se_link is not None
    if not sw and not se:
        return []
    # dy=6 front trees sit one row lower, so the seam moves down with them.
    shift = ((se_link or sw_link)[0]) - 5
    west = (y, x - 6) in placed_set
    east = (y, x + 6) in placed_set
    row = [0] * 8
    if sw and se:
        row[:] = [81, 82, 79, 80, 75, 76, 81, 82]
    elif sw:
        row[0:4] = [81, 82, 79, 80]
    else:
        row[4:8] = [75, 76, 81, 82]
    if east and se:
        row[6], row[7] = 77, 78
    if west and sw:
        row[0], row[1] = 77, 78
    cells = [(5, ox, tid) for ox, tid in enumerate(row) if tid]
    # Shoulder of the seam, one row below: outer connector 83.
    if sw and not se:
        cells.append((6, 5, 83))
    if se and not sw:
        cells.append((6, 2, 83))
    if east and se:
        cells.append((4, 6, 72))
        cells.append((4, 7, 73))
        # A pure north tree's trunk join is covered by the south canopy.
        # A south tree (it has a tree behind it) keeps the same-row trunk
        # join: 52|47, 60|55, 67|62.
        has_north = _has_north_tree(y, x, placed_set)
        if not has_north:
            cells.extend([
                (6, 6, 10), (6, 7, 11),
                (7, 6, 18), (7, 7, 19),
                (8, 6, 26), (8, 7, 27),
            ])
    elif sw and se and not east:
        # Outer east rim, one row above the seam (1N/2S and the east tree of 2×2 SE).
        cells.append((4, 7, 74))
    if sw and se and not west and not east:
        cells.append((4, 0, 89))
    return [(oy + shift, ox, tid) for oy, ox, tid in cells]


def _restore_south_join_trunks(
    grid: np.ndarray,
    placed: Sequence[Keep],
    placed_set: Set[Keep],
    join_cols: List[List[int]],
    local,
) -> None:
    """A south tree's same-row join keeps its trunk, not only the canopy connector.

    The next row's canopy would otherwise cover ox 6–7 at oy 6–8.
    """
    H, W = grid.shape
    for y, x in placed:
        if (y, x + 6) not in placed_set:
            continue
        has_north = any(
            _has_north_tree(y, nx, placed_set)
            for nx in (x, x + 6)
        )
        if not has_north:
            continue
        ly, lx = local(y, x)
        for oy in (6, 7, 8):
            if oy >= len(join_cols):
                continue
            for ox, tid in ((6, join_cols[oy][0]), (7, join_cols[oy][1])):
                if tid <= 0:
                    continue
                yy, xx = ly + oy, lx + ox
                if 0 <= yy < H and 0 <= xx < W:
                    grid[yy, xx] = tid


def _paint_horizontal_seams(
    grid: np.ndarray,
    placed: Sequence[Keep],
    placed_set: Set[Keep],
    local,
) -> None:
    H, W = grid.shape
    for y, x in sorted(placed):
        ly, lx = local(y, x)
        for oy, ox, tid in _horizontal_seam_cells(y, x, placed_set):
            yy, xx = ly + oy, lx + ox
            if 0 <= yy < H and 0 <= xx < W:
                grid[yy, xx] = tid


def _horizontal_overlap_zones(
    placed_set: Set[Keep],
    min_y: int,
    min_x: int,
) -> List[Dict[str, Any]]:
    """One yellow band per contiguous oy-5 seam (the horizontal overlap)."""
    by_row: Dict[int, Dict[int, int]] = {}
    for y, x in placed_set:
        for oy, ox, tid in _horizontal_seam_cells(y, x, placed_set):
            if oy != 5:
                continue
            by_row.setdefault(y + oy, {})[x + ox] = tid
    zones: List[Dict[str, Any]] = []
    for wy, cols in sorted(by_row.items()):
        xs = sorted(cols)
        runs: List[List[int]] = [[xs[0]]]
        for x1 in xs[1:]:
            if x1 == runs[-1][-1] + 1:
                runs[-1].append(x1)
            else:
                runs.append([x1])
        for run in runs:
            x0 = run[0]
            cells = [[0, i, cols[x0 + i]] for i in range(len(run))]
            zones.append({
                "id": f"H:{wy}:{x0}",
                "kind": "H",
                "keeps": [[wy - 5, x0]],
                "origin": [wy, x0],
                "bbox": {
                    "ly": wy - min_y,
                    "lx": x0 - min_x,
                    "lh": 1,
                    "lw": len(run),
                },
                "cells": cells,
                "combos": [{
                    "id": "h_seam",
                    "label": "Horizontal seam · oy 5 connectors",
                    "default": True,
                    "cells": cells,
                }],
                "label_note": "North canopy row meeting the south trees",
            })
    return zones


def _paint_sw_join_cells(
    grid: np.ndarray,
    n: Keep,
    stamps: Dict[str, Dict[str, Any]],
) -> None:
    """SW join cells clipped; stamp origin (n.y, n.x-3), N at local (0,3)."""
    sw = stamps["sw_double"]["ids"]
    single = stamps["single"]["ids"]
    base = np.zeros_like(sw)
    _blit_arr(base, single, 0, 3)
    _blit_arr(base, single, 5, 0)
    H, W = grid.shape
    oy0, ox0 = n[0], n[1] - 3
    # N∩S in sw_double space: N(0,3)-(8,13) ∩ S(5,0)-(13,8) → y5-10, x3-8
    for oy in range(5, min(10, sw.shape[0])):
        for ox in range(3, min(8, sw.shape[1])):
            o, c = int(sw[oy, ox]), int(base[oy, ox])
            if o > 0 and o != c:
                y, x = oy0 + oy, ox0 + ox
                if 0 <= y < H and 0 <= x < W:
                    grid[y, x] = o


def paint_keeps(
    grid: np.ndarray,
    keeps: Sequence[Keep],
    stamps: Dict[str, Dict[str, Any]],
    local=None,
    apply_joins: bool = True,
    join_cols: Optional[List[List[int]]] = None,
) -> None:
    """Paint keeps onto grid with the builder rules.

    `local(y, x)` maps a world KEEP to a cell in `grid`. The default is
    identity, for a world-sized map.
    """
    if local is None:
        def local(y: int, x: int) -> Keep:
            return (int(y), int(x))
    placed = align_keep_rows(keeps)
    placed_set = set(placed)
    if join_cols is None:
        join_cols = _load_double_join_cols(stamps)

    drop_east: Set[Keep] = set()
    drop_west: Set[Keep] = set()
    same_row_west: List[Keep] = []
    if apply_joins:
        for y, x in placed:
            if (y, x + 6) in placed_set:
                drop_east.add((y, x))
                drop_west.add((y, x + 6))
                same_row_west.append((y, x))

    for y, x in sorted(placed):
        ly, lx = local(y, x)
        _paint_tree(
            grid, ly, lx,
            drop_west=(y, x) in drop_west,
            drop_east=(y, x) in drop_east,
        )

    if not apply_joins:
        return

    for y, x in same_row_west:
        ly, lx = local(y, x)
        _paint_same_row_join(grid, (ly, lx), join_cols)

    n12_parents = {
        (y, x)
        for y, x in placed
        if _south_link(y, x, placed_set, "sw") and _south_link(y, x, placed_set, "se")
    }
    for y, x in sorted(n12_parents):
        _paint_ns_connectors_clipped(grid, local(y, x), stamps)
    for y, x in sorted(placed):
        if (y + 5, x + 3) not in placed_set or (y, x) in n12_parents:
            continue
        _paint_se_join_cells(grid, local(y, x), stamps)
    for y, x in sorted(placed):
        if (y + 5, x - 3) not in placed_set or (y, x) in n12_parents:
            continue
        _paint_sw_join_cells(grid, local(y, x), stamps)
    _paint_horizontal_seams(grid, placed, placed_set, local)
    _restore_canopy_base(grid, placed, placed_set, local)
    _hide_trunks_behind_south(grid, placed, placed_set, local)
    # Default overlap combos. Canopy restore would otherwise wipe them,
    # which forced a manual pick in the overlap dialog.
    _apply_default_pair_joins(grid, placed, placed_set, stamps, local)
    # Horizontal seam is the default H-overlap combo. Restore wipes oy 5,
    # so paint it again and let it stay.
    _paint_horizontal_seams(grid, placed, placed_set, local)
    _apply_default_blbr(grid, placed, placed_set, local)
    _clip_to_footprints(grid, placed, local)


def compose_keeps(
    keeps: Sequence[Keep],
    master_path: Optional[Path] = None,
    pad: int = 2,
    apply_joins: bool = True,
) -> Dict[str, Any]:
    """Build formation from granular tree rows + rim-drop / join overlays."""
    if not keeps:
        keeps = [(0, 0)]
    placed = align_keep_rows(keeps)
    stamps, bank, _ = tree_packer.load_stamp_ids(master_path or tree_packer.DEFAULT_MASTER)
    join_cols = _load_double_join_cols(stamps)

    ys = [y for y, _ in placed]
    xs = [x for _, x in placed]
    min_y = min(ys) - pad
    min_x = min(xs) - pad
    max_y = max(ys) + 10 + pad
    max_x = max(xs) + 8 + pad
    max_y = max(max_y, max(ys) + 15 + pad)
    max_x = max(max_x, max(xs) + 11 + pad)
    min_x = min(min_x, min(xs) - 3 - pad)

    H = max_y - min_y
    W = max_x - min_x
    grid = np.zeros((H, W), dtype=np.int64)

    def local(y: int, x: int) -> Keep:
        return (y - min_y, x - min_x)

    placed_set = set(placed)
    # local() is required: join painters write into this padded grid, not world keeps.
    paint_keeps(grid, placed, stamps, local, apply_joins=apply_joins, join_cols=join_cols)

    borders = available_borders(placed)
    for b in borders:
        b["ly"] = b["y"] - min_y
        b["lx"] = b["x"] - min_x

    overlaps = _build_overlaps(placed_set, min_y, min_x, join_cols, stamps)

    scale = 6
    im = Image.new("RGBA", (W * 8 * scale, H * 8 * scale), (24, 21, 70, 255))
    for y in range(H):
        for x in range(W):
            tid = int(grid[y, x])
            if tid <= 0 or tid >= len(bank):
                continue
            tile = Image.fromarray(bank[tid], "RGBA").resize((8 * scale, 8 * scale), Image.NEAREST)
            im.paste(tile, (x * 8 * scale, y * 8 * scale), tile)

    out_dir = Path(tree_packer.ROOT) / "out"
    out_dir.mkdir(exist_ok=True)
    preview_path = out_dir / "builder_preview.png"
    im.convert("RGB").save(preview_path)

    return {
        "ok": True,
        "keeps": [[y, x] for y, x in placed],
        "borders": borders,
        "overlaps": overlaps,
        "origin_world": [min_y, min_x],
        "rows": H,
        "cols": W,
        "grid": grid.tolist(),
        "preview_url": "/out/builder_preview.png",
        "preview_path": str(preview_path),
        "cell_px": 8 * scale,
        "dirs": [{"name": n, "dy": dy, "dx": dx} for n, dy, dx in BORDER_DIRS],
        "method": "granular combos",
    }


def _build_overlaps(
    placed_set: Set[Keep],
    min_y: int,
    min_x: int,
    join_cols: List[List[int]],
    stamps: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    overlaps: List[Dict[str, Any]] = []
    n12 = {
        (y, x)
        for y, x in placed_set
        if (y + 5, x - 3) in placed_set and (y + 5, x + 3) in placed_set
    }

    for y, x in sorted(placed_set):
        b = (y, x + 6)
        if b not in placed_set:
            continue
        under_n = any(
            (y, x) == (ny + 5, nx - 3) and b == (ny + 5, nx + 3)
            for ny, nx in n12
        )
        oy0, ox0 = y - min_y, x - min_x
        # No BL+BR in front of this connection: use the trunk column.
        use_trunk = not _blbr_in_front(y, x, placed_set)
        active = SIDE_TRUNK_CELLS if use_trunk else BLBR_JOIN_CELLS
        rim_cells = [
            [oy0 + oy, ox0 + ox, tid]
            for oy, ox, tid in active
        ]
        combos = [
            {
                "id": "side_trunk",
                "label": "Side-by-side trunk",
                "default": use_trunk,
                "cells": [row[:] for row in SIDE_TRUNK_CELLS],
            },
            {
                "id": "blbr_join",
                "label": "Side-by-side join",
                "default": not use_trunk,
                "cells": [row[:] for row in BLBR_JOIN_CELLS],
            },
        ]
        if under_n:
            combos.insert(1, {
                "id": "1n_2s_full",
                "label": "Full 1N/2S (N behind · rims dropped)",
                "cells": [],
            })
        overlaps.append({
            "id": f"{'BL-BR' if under_n else 'E'}:{y},{x}:{b[0]},{b[1]}",
            "kind": "BL-BR" if under_n else "E",
            "keeps": [[y, x], [b[0], b[1]]],
            "origin": [y, x],
            "bbox": {"ly": oy0 + 1, "lx": ox0 + 6, "lh": 8, "lw": 2},
            "cells": rim_cells,
            "combos": combos,
            "label_note": "Drop BL east + BR west only",
        })

    # SE / SW overlaps for non-1n2s pairs (or additional row-3 links)
    for y, x in sorted(placed_set):
        s = (y + 5, x + 3)
        if s not in placed_set:
            continue
        if (y, x) in n12:
            continue
        cells = _se_join_cells(stamps)
        # clip highlight to footprint intersection ox3-7, oy5-9
        oy0, ox0 = y - min_y, x - min_x
        overlaps.append({
            "id": f"SE:{y},{x}:{s[0]},{s[1]}",
            "kind": "SE",
            "keeps": [[y, x], [s[0], s[1]]],
            "origin": [y, x],
            "bbox": {"ly": oy0 + 5, "lx": ox0 + 3, "lh": 5, "lw": 5},
            "cells": [[oy0 + a, ox0 + b, t] for a, b, t in cells],
            "combos": [{
                "id": "se_join",
                "label": "SE join cells only",
                "default": True,
                "cells": [[a, b, t] for a, b, t in cells],
            }],
        })

    for y, x in sorted(placed_set):
        s = (y + 5, x - 3)
        if s not in placed_set:
            continue
        if (y, x) in n12:
            continue
        cells = _sw_join_cells(stamps)
        oy0, ox0 = y - min_y, (x - 3) - min_x
        overlaps.append({
            "id": f"SW:{y},{x}:{s[0]},{s[1]}",
            "kind": "SW",
            "keeps": [[y, x], [s[0], s[1]]],
            "origin": [y, x - 3],
            "bbox": {"ly": oy0 + 5, "lx": ox0 + 0, "lh": 5, "lw": 5},
            "cells": [[oy0 + a, ox0 + b, t] for a, b, t in cells],
            "combos": [{
                "id": "sw_join",
                "label": "SW join cells only",
                "default": True,
                "cells": [[a, b, t] for a, b, t in cells],
            }],
        })

    overlaps.extend(_horizontal_overlap_zones(placed_set, min_y, min_x))
    return overlaps


def apply_overlap_combo(
    keeps: Sequence[Keep],
    overlap_id: str,
    combo_id: str,
    master_path: Optional[Path] = None,
) -> Dict[str, Any]:
    if combo_id in ("1n_2s_full", "drop_bl_east_br_west"):
        # Granular compose already applies rim drop + joins
        base = compose_keeps(keeps, master_path=master_path, apply_joins=True)
        base["applied_overlap"] = overlap_id
        base["applied_combo"] = combo_id
        return base

    base = compose_keeps(keeps, master_path=master_path, apply_joins=True)
    hit = next((o for o in base["overlaps"] if o["id"] == overlap_id), None)
    if not hit:
        return {"ok": False, "error": f"overlap {overlap_id!r} not found"}
    combo = next((c for c in hit["combos"] if c["id"] == combo_id), None)
    if not combo:
        return {"ok": False, "error": f"combo {combo_id!r} not found"}

    grid = np.asarray(base["grid"], dtype=np.int64).copy()
    oy0 = hit["origin"][0] - base["origin_world"][0]
    ox0 = hit["origin"][1] - base["origin_world"][1]
    for cy, cx, tid in combo.get("cells") or []:
        y, x = oy0 + int(cy), ox0 + int(cx)
        if 0 <= y < grid.shape[0] and 0 <= x < grid.shape[1] and int(tid) > 0:
            grid[y, x] = int(tid)

    stamps, bank, _ = tree_packer.load_stamp_ids(master_path or tree_packer.DEFAULT_MASTER)
    H, W = grid.shape
    scale = 6
    im = Image.new("RGBA", (W * 8 * scale, H * 8 * scale), (24, 21, 70, 255))
    for y in range(H):
        for x in range(W):
            tid = int(grid[y, x])
            if tid <= 0 or tid >= len(bank):
                continue
            tile = Image.fromarray(bank[tid], "RGBA").resize((8 * scale, 8 * scale), Image.NEAREST)
            im.paste(tile, (x * 8 * scale, y * 8 * scale), tile)
    preview_path = Path(tree_packer.ROOT) / "out" / "builder_preview.png"
    im.convert("RGB").save(preview_path)

    base["grid"] = grid.tolist()
    base["preview_url"] = "/out/builder_preview.png"
    base["applied_overlap"] = overlap_id
    base["applied_combo"] = combo_id
    base["ok"] = True
    return base
