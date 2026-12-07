"""Round 13: Julius's mountain.aseprite update (julius_mountain_mins_diagonals_2026-12-06.aseprite).

He added (L1): the smallest L1 mountain that can be formed (7 rows x 6 cols), a family of diamond mountains with diagonal
outlines, two diagonal rectangles (NW-SE and NE-SW), horizontal/vertical run kits that show the minimum run, and 33 new
tileset-0 tiles (his ids 102..134). Everything here is data from his sheet: exact ids, no invented pairings.

* His ts0 is 135 tiles. Ids 0..101 equal the generator's; 102..134 are new and are appended to the generator ts0 as
  126..158 (his id + 24), because catalog ids 102..125 are other rounds' tiles.
* Pieces are stamped verbatim. Horizontal mirror uses the exact pixel flip map of the tileset; no rotation, no vertical mirror.
* Plateau holes inside a piece are filled with the 15/16/101 phase (every resulting pair is already in his sheet).
* auto_placement stays false: nothing places these pieces unless a caller asks (--hills, --small-mountains).
"""
from __future__ import annotations

import base64
import json
import random
from functools import lru_cache
from pathlib import Path

import numpy as np

JSON_NAME = "main_learned_r13_mins.json"
OFF = 24
WALK = (15, 16, 101)

# Minimums read from his sheet: the smallest mountain is 7 rows x 6 cols; the horizontal kit is left cap (3) + k mid pairs (2 each) +
# right cap (3), 7 rows tall; the vertical kit is top cap (2) + m mid periods (2 rows each) + bottom cap (5), 6 cols wide, and only
# m in {0, 1} is taught (m = 2 needs V pair 31-25, which his sheet never places).
MIN_MOUNTAIN_H, MIN_MOUNTAIN_W = 7, 6
HKIT_MIN_K = 0
VKIT_MAX_M = 1


@lru_cache(maxsize=1)
def load_r13() -> dict:
    d = json.loads(Path(__file__).with_name(JSON_NAME).read_text())
    if d.get("auto_placement"):
        raise ValueError(JSON_NAME + ": auto_placement must be false (load only)")
    pieces = {}
    for p in d["pieces"]:
        ids = np.array(p["ids"], dtype=np.int64)
        hm = np.zeros(ids.shape, bool)
        for y, x in p["holes"]:
            hm[y, x] = True
        pieces[p["name"]] = dict(p, ids=ids, holes=hm)
    tiles = [np.frombuffer(base64.b64decode(t["rgba_b64"]), np.uint8).reshape(8, 8, 4).copy() for t in d["new_tiles"]]
    flip = {int(k): int(v) for k, v in d["flip_map"].items()}
    pairs = {tuple(p) for p in d["learned_pairs"]}
    return dict(pieces=pieces, tiles=tiles, flip=flip, pairs=pairs, raw=d)


def mirror_pairs(pairs, flip) -> set:
    """Horizontal-mirror closure of a pair set (only where both tiles have an exact flip partner)."""
    out = set()
    for k, a, b in pairs:
        fa = flip.get(a, 0 if a == 0 else None)
        fb = flip.get(b, 0 if b == 0 else None)
        if fa is None or fb is None:
            continue
        if k == "H":
            out.add(("H", fb, fa))
        elif k == "V":
            out.add(("V", fa, fb))
        elif k == "D":
            out.add(("A", fa, fb))
        elif k == "A":
            out.add(("D", fa, fb))
    return out


def learned_pairs() -> set:
    d = load_r13()
    return d["pairs"] | mirror_pairs(d["pairs"], d["flip"])


def attach(cat) -> None:
    """Append his 33 new tiles to the catalog's tileset 0 (ids 126..158). Idempotent."""
    from .main_parts import _append_tiles
    d = load_r13()
    ts = cat.ase.tilesets[0]
    if ts.tiles.shape[0] >= 126 + len(d["tiles"]):
        return
    ids = _append_tiles(cat, 0, d["tiles"])
    assert ids == list(range(126, 126 + len(d["tiles"]))), ids


def piece_ids(name: str, mirror: bool = False, fill_holes: bool = True) -> np.ndarray:
    d = load_r13()
    p = d["pieces"][name]
    ids = p["ids"].copy()
    if fill_holes and p["holes"].any():
        for y, x in zip(*np.where(p["holes"])):
            ids[y, x] = WALK[(y + x) % 3]
    if mirror:
        fl = d["flip"]
        if any(int(v) not in fl for v in np.unique(ids) if v):
            raise ValueError(name + ": no exact horizontal flip for every tile")
        ids = np.vectorize(lambda v: fl.get(int(v), 0) if v else 0)(ids[:, ::-1]).astype(np.int64)
    return ids


def can_mirror(name: str) -> bool:
    d = load_r13()
    ids = d["pieces"][name]["ids"]
    return all(int(v) in d["flip"] for v in np.unique(ids) if v)


def _by_role(role: str) -> str:
    return next(n for n, p in load_r13()["pieces"].items() if p["role"] == role)


def hkit(k: int, mirror: bool = False) -> np.ndarray:
    """Left cap (3 cols) + k mid pairs + right cap (3 cols), 7 rows tall: width 6 + 2k, k >= 0."""
    if k < HKIT_MIN_K:
        raise ValueError("horizontal kit below its minimum")
    L, M, R = (load_r13()["pieces"][_by_role(r)]["ids"] for r in ("hcap_left", "hcap_mid", "hcap_right"))
    g = np.concatenate([L[:, 0:3]] + [M[:, 0:2]] * k + [R[:, 2:5]], axis=1)
    return _mirror(g) if mirror else g


def vkit(m: int, mirror: bool = False) -> np.ndarray:
    """Top cap (2 rows) + m mid periods (2 rows) + bottom cap (5 rows), 6 cols wide. Only m = 0 or 1 is taught."""
    if not 0 <= m <= VKIT_MAX_M:
        raise ValueError("vertical kit run outside the taught range")
    T, B = (load_r13()["pieces"][_by_role(r)]["ids"] for r in ("vcap_top", "vcap_bottom"))
    g = np.concatenate([T[0:2]] + [T[2:4]] * m + [B[2:7]], axis=0)
    return _mirror(g) if mirror else g


def _mirror(g: np.ndarray) -> np.ndarray:
    fl = load_r13()["flip"]
    return np.vectorize(lambda v: fl.get(int(v), 0) if v else 0)(g[:, ::-1]).astype(np.int64)


def templates() -> dict:
    """name -> ids for every stampable small mountain (plateau holes filled)."""
    t = {}
    for role in ("mini_7x6", "mini_9x8", "mini_10x10", "mini_13x10", "diag_rect_NW_SE", "diag_rect_NE_SW"):
        n = _by_role(role)
        t[role] = piece_ids(n)
        if can_mirror(n) and role not in ("diag_rect_NW_SE", "diag_rect_NE_SW"):
            t[role + "_mirror"] = piece_ids(n, mirror=True)
    for k in (0, 1, 2, 4):
        t["hkit_k%d" % k] = hkit(k)
    for m in (0, 1):
        t["vkit_m%d" % m] = vkit(m)
    return t


def stamp(l1: np.ndarray, ids: np.ndarray, y: int, x: int) -> None:
    h, w = ids.shape
    win = l1[y:y + h, x:x + w]
    win[ids != 0] = ids[ids != 0]


def components(l1: np.ndarray):
    """8-connected components of non-zero L1: list of (y0, y1, x0, x1, cells)."""
    from .main_world import _label
    lab, n = _label(l1 != 0, True)
    out = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(lab == i)
        out.append((int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max()), int(len(ys))))
    return out, lab


def min_violations(l1: np.ndarray) -> list:
    """L1 components smaller than the smallest mountain (rows < 7 or cols < 6)."""
    comps, _ = components(l1)
    return [c for c in comps if (c[1] - c[0] + 1) < MIN_MOUNTAIN_H or (c[3] - c[2] + 1) < MIN_MOUNTAIN_W]


def enforce_mins(l1: np.ndarray) -> list:
    """Drop L1 components below the minimum mountain (nothing is grown: a grown piece would need pairs he has not taught)."""
    comps, lab = components(l1)
    dropped = []
    for i, c in enumerate(comps, 1):
        if (c[1] - c[0] + 1) < MIN_MOUNTAIN_H or (c[3] - c[2] + 1) < MIN_MOUNTAIN_W:
            l1[lab == i] = 0
            dropped.append(c)
    return dropped


def place_hills(l1: np.ndarray, l2: np.ndarray, seed: int, count: int, margin: int = 8, border: int = 14) -> list:
    """Drop `count` small mountains (diamonds, diagonal rectangles, kits; some mirrored) on bare ground, `margin` cells clear of
    every existing L1/L2 cell and of each other. Deterministic per seed. Returns [(name, y, x, h, w)]."""
    from .main_world import dilate
    rng = random.Random(int(seed) * 977 + 13)
    tpl = templates()
    names = sorted(tpl)
    H, W = l1.shape
    blocked = dilate((l1 != 0) | (l2 != 0), margin)
    placed = []
    tries = 0
    while len(placed) < count and tries < 4000:
        tries += 1
        n = rng.choice(names)
        ids = tpl[n]
        h, w = ids.shape
        y, x = rng.randint(border, H - border - h), rng.randint(border, W - border - w)
        if blocked[y:y + h, x:x + w].any():
            continue
        stamp(l1, ids, y, x)
        blocked |= dilate(_box(blocked.shape, y, x, h, w), margin)
        placed.append((n, y, x, h, w))
    return placed


def _box(shape, y, x, h, w):
    m = np.zeros(shape, bool)
    m[y:y + h, x:x + w] = True
    return m


def small_map(cat, size=(150, 110)):
    """Test map: every smallest-mountain template, mirrored and unmirrored, on grass. Returns (ground, l1, placed)."""
    attach(cat)
    W, H = size
    l1 = np.zeros((H, W), np.int64)
    ground = np.full((H, W), 102, np.int64)
    tpl = templates()
    rows = [
        ["mini_7x6", "mini_7x6_mirror", "mini_9x8", "mini_9x8_mirror", "mini_10x10", "mini_10x10_mirror", "mini_13x10", "mini_13x10_mirror"],
        ["diag_rect_NW_SE", "diag_rect_NE_SW", "vkit_m0", "vkit_m1", "hkit_k0", "hkit_k1", "hkit_k2", "hkit_k4"],
    ]
    from . import main_l1_grow as grow  # round 14: third row = the growth ladder, smallest mountain first
    ladder = ["hkit_k0", "mini_7x6", "vkit_m1", "diag_rect_NE_SW", "mini_10x10", "mini_13x10", "rect_14x10", "rect_16x16"]
    tpl = dict(tpl, rect_14x10=grow.rect_body(7, 5), rect_16x16=grow.rect_body(8, 8))
    rows = rows + [ladder]
    placed = []
    y = 10
    for row in rows:
        x = 8
        rh = 0
        for n in row:
            ids = tpl[n]
            h, w = ids.shape
            if x + w > W - 4:
                break
            stamp(l1, ids, y, x)
            placed.append((n, y, x, h, w))
            x += w + 8
            rh = max(rh, h)
        y += rh + 10
    return ground, l1, placed


_DIRS = {"H": (0, 1), "V": (1, 0), "D": (1, 1), "A": (1, -1)}


def pairs(g: np.ndarray) -> set:
    """Adjacent-tile pairs ('H','V','D','A', a, b) of a grid, zero-padded, skipping (0, 0). Same convention as tools/paircheck."""
    g = np.pad(np.asarray(g, np.int64), 1)
    H, W = g.shape
    s = set()
    for k, (dy, dx) in _DIRS.items():
        xs0, xs1 = max(0, -dx), W - max(0, dx)
        a = g[0:H - dy, xs0:xs1]
        b = g[dy:H, xs0 + dx:xs1 + dx]
        m = (a != 0) | (b != 0)
        for v in np.unique(a[m] * 100000 + b[m]):
            s.add((k, int(v // 100000), int(v % 100000)))
    return s


def sheet_pairs() -> set:
    """Every pair in his L1 sheet (as stamped from the library, holes left empty) plus its horizontal-mirror closure."""
    d = load_r13()
    H, W = d["raw"]["sheet"]["h"], d["raw"]["sheet"]["w"]
    g = np.zeros((H, W), np.int64)
    for p in d["pieces"].values():
        stamp(g, p["ids"], p["y"], p["x"])
    s = pairs(g)
    return s | mirror_pairs(s, d["flip"])
