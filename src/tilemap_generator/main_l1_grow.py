"""Round 14: grow every L1 mountain formation from the smallest formable mountain.

Julius (2026-12-06): "for all mountain formations we should start with the smallest formable mountain ... and work our way to the
second image when forming the first level", "have it keep growing to cover as much mountain spaces", "the remaining fringes can be
grouped into smaller formations or hide".

A formation is always one taught piece, never a free-form outline:
  seed   : the smallest formable mountain = horizontal-run kit with k = 0 (left cap + right cap, 7 rows x 6 cols; his third image)
  grow   : replace the formation by a bigger taught piece whose box contains the current one and that still fits the target mask:
           H kit (6 + 2k wide), V kit (9 tall, m <= 1), the 7x6 diamond N04 (his second image), diamonds 9x8 / 10x10 / 13x10,
           diagonal rectangles, then the generator's taught rectangular L1 body (stamp_l1_mask, >= 10x10, grows 2 cells per side).
           Each step must keep every adjacency pair in the frozen taught set (main_learned_r14_l1_taught.json).
  stop   : no bigger piece fits the mask, every bigger piece would touch another formation, or it would need an untaught pair.
  fringe : the rest of the mask is seeded again (a regrouped small formation if the 7x6 seed fits); what is left is hidden (ground).
Formations never touch (>= 1 empty cell between them): joins between pieces are not taught.
"""
from __future__ import annotations

import json
import random
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import main_r13 as r13

TAUGHT_JSON = "main_learned_r14_l1_taught.json"
SMALLEST = "hkit_k0"     # his third image
SECOND = "mini_7x6"      # his second image (sheet piece N04)
LAYER_NAME = "mountain"


@lru_cache(maxsize=1)
def taught_pairs() -> frozenset:
    d = json.loads(Path(__file__).with_name(TAUGHT_JSON).read_text())
    return frozenset(tuple(p) for p in d["pairs"])


def is_taught(ids: np.ndarray) -> bool:
    return not (r13.pairs(ids) - taught_pairs())


@lru_cache(maxsize=1)
def fixed_templates() -> dict:
    """name -> ids for every fixed taught piece used as a growth step (smallest first)."""
    t = dict(r13.templates())
    for k in range(0, 3):
        t["hkit_k%d" % k] = r13.hkit(k)
    for m in (0, 1):
        t["vkit_m%d" % m] = r13.vkit(m)
    for name in list(t):
        mir = name + "_mirror"
        if mir in t or name.endswith("_mirror") or name.startswith("diag_rect"):
            continue
        try:
            g = r13._mirror(t[name])
        except Exception:
            continue
        if not np.array_equal(g, t[name]) and is_taught(g):
            t[mir] = g
    return {k: v for k, v in sorted(t.items(), key=lambda kv: (int((kv[1] != 0).sum()), kv[0])) if is_taught(v)}


_RECT_CACHE: dict = {}


def rect_body(ch: int, cw: int, variant: int = 0, cat=None) -> np.ndarray:
    """The generator's taught rectangular L1 body for a ch x cw coarse rectangle (2ch x 2cw cells, ch, cw >= 5)."""
    key = (ch, cw, variant)
    if key not in _RECT_CACHE:
        from . import main_parts as mp
        cat = cat or _cat()
        m = np.zeros((ch + 2, cw + 2), bool)
        m[1:1 + ch, 1:1 + cw] = True
        g = np.zeros(((ch + 2) * 2, (cw + 2) * 2), np.int64)
        mp.stamp_l1_mask(g, cat.pools["l1"], m, 0, 0, random.Random(variant), Counter())
        ys, xs = np.nonzero(g)
        g = g[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        assert g.shape == (2 * ch, 2 * cw), (key, g.shape)
        _RECT_CACHE[key] = g
    return _RECT_CACHE[key]


@lru_cache(maxsize=1)
def _cat():
    from . import main_parts as mp
    return mp.build_catalog()


def spec_ids(spec) -> np.ndarray:
    if spec[0] == "tpl":
        return fixed_templates()[spec[1]] if spec[1] in fixed_templates() else r13.hkit(int(spec[1][6:]))
    if spec[0] == "hkit":
        return r13.hkit(int(spec[1]))
    return rect_body(int(spec[1]), int(spec[2]), int(spec[3]))


def spec_name(spec) -> str:
    if spec[0] == "tpl":
        return spec[1]
    if spec[0] == "hkit":
        return "hkit_k%d" % spec[1]
    return "rect_%dx%d" % (2 * spec[1], 2 * spec[2])


def _fits(free: np.ndarray, ids: np.ndarray, y: int, x: int) -> bool:
    h, w = ids.shape
    if y < 0 or x < 0 or y + h > free.shape[0] or x + w > free.shape[1]:
        return False
    return bool(free[y:y + h, x:x + w][ids != 0].all())


def _fitmap(free: np.ndarray, ids: np.ndarray) -> np.ndarray:
    H, W = free.shape
    h, w = ids.shape
    if h > H or w > W:
        return np.zeros((0, 0), bool)
    out = np.ones((H - h + 1, W - w + 1), bool)
    for dy, dx in zip(*np.nonzero(ids)):
        out &= free[dy:dy + H - h + 1, dx:dx + W - w + 1]
    return out


def _dilate1(m: np.ndarray) -> np.ndarray:
    p = np.pad(m, 1)
    out = np.zeros_like(m)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            out |= p[dy:dy + m.shape[0], dx:dx + m.shape[1]]
    return out


def _grow_one(free: np.ndarray, avail: np.ndarray, seed_variant: int):
    """Seed the smallest mountain in `free` and grow it two ways -- one size step at a time (the ladder) and biggest step
    first -- and keep whichever covers more. Returns a formation dict or None."""
    a = _grow_mode(free, avail, seed_variant, ladder=True)
    if a is None:
        return None
    b = _grow_mode(free, avail, seed_variant, ladder=False)
    return a if a["cells"] >= b["cells"] else b


def _grow_mode(free: np.ndarray, avail: np.ndarray, seed_variant: int, ladder: bool):
    seed_ids = fixed_templates()[SMALLEST]
    fm = _fitmap(free, seed_ids)
    if not fm.size or not fm.any():
        return None
    # seed where the most free room is (so it can grow), ties -> top-left
    I = np.pad(free.astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    H, W = free.shape
    ys, xs = np.nonzero(fm)
    r = 12
    y0 = np.clip(ys + 3 - r, 0, H); y1 = np.clip(ys + 3 + r, 0, H); x0 = np.clip(xs + 3 - r, 0, W); x1 = np.clip(xs + 3 + r, 0, W)
    room = I[y1, x1] - I[y0, x1] - I[y1, x0] + I[y0, x0]
    k = int(np.lexsort((xs, ys, -room))[0])
    spec, y, x = ("tpl", SMALLEST), int(ys[k]), int(xs[k])
    steps = [(spec_name(spec), y, x)]
    sec = fixed_templates()[SECOND]
    if ladder and _fits(free, sec, y, x):  # his order: smallest mountain -> the 7x6 diamond (same box, diagonal outline)
        spec = ("tpl", SECOND)
        steps.append((SECOND, y, x))
    while True:
        cur = spec_ids(spec)
        n_cur = int((cur != 0).sum())
        cy0, cx0, cy1, cx1 = y, x, y + cur.shape[0], x + cur.shape[1]
        cands = []
        # fixed pieces whose box contains the current box
        for name, ids in fixed_templates().items():
            h, w = ids.shape
            if h < cy1 - cy0 or w < cx1 - cx0 or int((ids != 0).sum()) <= n_cur:
                continue
            for yy in range(cy1 - h, cy0 + 1):
                for xx in range(cx1 - w, cx0 + 1):
                    cands.append((("tpl", name), yy, xx))
        if spec[0] in ("hkit",) or (spec[0] == "tpl" and spec[1].startswith("hkit_k") and not spec[1].endswith("mirror")):
            kk = int(spec[1]) if spec[0] == "hkit" else int(spec[1][6:])
            cands += [(("hkit", kk + 1), y, x), (("hkit", kk + 1), y, x - 2)]
        if spec[0] == "rect":
            _, ch, cw, v = spec
            cands += [(("rect", ch + 1, cw, v), y - 2, x), (("rect", ch + 1, cw, v), y, x),
                      (("rect", ch, cw + 1, v), y, x - 2), (("rect", ch, cw + 1, v), y, x)]
        else:
            bh, bw = cy1 - cy0, cx1 - cx0
            ch, cw = max(5, (bh + 1) // 2), max(5, (bw + 1) // 2)
            for yy in range(cy1 - 2 * ch, cy0 + 1):
                for xx in range(cx1 - 2 * cw, cx0 + 1):
                    cands.append((("rect", ch, cw, seed_variant % 4), yy, xx))
        best, why = None, Counter()
        for sp, yy, xx in cands:
            ids = spec_ids(sp)
            n = int((ids != 0).sum())
            if n <= n_cur or (best and ((n >= best[3]) if ladder else (n <= best[3]))):
                continue
            if not _fits(free, ids, yy, xx):
                why["mask_or_neighbour" if not _fits(avail, ids, yy, xx) else "neighbour_formation"] += 1
                continue
            if not is_taught(ids):
                why["no_taught_join"] += 1
                continue
            best = (sp, yy, xx, n)
        if best is None:
            stop = "mask edge" if why.get("mask_or_neighbour") else "no bigger piece"
            if why.get("no_taught_join") and not why.get("mask_or_neighbour"):
                stop = "no taught join"
            if why.get("neighbour_formation") and not why.get("mask_or_neighbour"):
                stop = "touches another formation"
            if spec_name(spec).startswith("vkit_m1") and _fits(free, np.ones((11, 6), np.int64), y - 2, x) | _fits(free, np.ones((11, 6), np.int64), y, x):
                stop = "V kit cap (m <= 1)"
            ids = spec_ids(spec)
            return dict(spec=list(spec), name=spec_name(spec), y=y, x=x, h=int(ids.shape[0]), w=int(ids.shape[1]),
                        cells=n_cur, steps=steps, stop=stop, mode="ladder" if ladder else "biggest-first")
        spec, y, x = best[0], best[1], best[2]
        steps.append((spec_name(spec), y, x))


def grow_mask(target: np.ndarray, existing: np.ndarray | None = None, max_formations: int = 100000, variant_offset: int = 0) -> dict:
    """Fill a boolean target mask (8px cells) with grown formations. Returns dict(l1, formations, stats).
    variant_offset (default 0 = unchanged output) shifts which of his 4 rect-body variants each formation uses (the mountain seed)."""
    H, W = target.shape
    l1 = np.zeros((H, W), np.int64) if existing is None else existing.copy()
    from .main_world import _label
    lab, n = _label(target, True)
    comps = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(lab == i)
        comps.append((len(ys), i, ys.min(), ys.max() + 1, xs.min(), xs.max() + 1))
    comps.sort(key=lambda c: (-c[0], c[1]))
    forms = []
    stats = Counter()
    for size, i, y0, y1, x0, x1 in comps:
        y0p, x0p = max(0, y0 - 2), max(0, x0 - 2)
        y1p, x1p = min(H, y1 + 2), min(W, x1 + 2)
        avail = (lab[y0p:y1p, x0p:x1p] == i)
        first = True
        while len(forms) < max_formations:
            occ = l1[y0p:y1p, x0p:x1p] != 0
            free = avail & ~_dilate1(occ)
            f = _grow_one(free, avail, len(forms) + variant_offset)
            if f is None:
                break
            ids = spec_ids(tuple(f["spec"]))
            f["y"] += y0p
            f["x"] += x0p
            f["steps"] = [(s, yy + y0p, xx + x0p) for s, yy, xx in f["steps"]]
            f["role"] = "main" if first else "regrouped"
            f["component"] = int(i)
            r13.stamp(l1, ids, f["y"], f["x"])
            forms.append(f)
            stats["cells_main" if first else "cells_regrouped"] += f["cells"]
            first = False
        stats["components"] += 1
        if first:
            stats["components_hidden"] += 1
    by_c = {}
    for f in forms:
        by_c.setdefault(f["component"], []).append(f)
    stats["cells_main"] = stats["cells_regrouped"] = 0
    for fs in by_c.values():
        big = max(fs, key=lambda f: f["cells"])
        for f in fs:
            f["role"] = "main" if f is big else "regrouped"
            stats["cells_main" if f is big else "cells_regrouped"] += f["cells"]
    covered = int(((l1 != 0) & target).sum())
    stats.update(target_cells=int(target.sum()), covered=covered, hidden=int(target.sum()) - covered,
                 formations=len(forms), stray=int(((l1 != 0) & ~target).sum()) if existing is None else 0)
    stats["stop"] = dict(Counter(f["stop"] for f in forms))
    return dict(l1=l1, formations=forms, stats=dict(stats))


def restamp(formations, shape) -> np.ndarray:
    g = np.zeros(shape, np.int64)
    for f in formations:
        r13.stamp(g, spec_ids(tuple(f["spec"])), f["y"], f["x"])
    return g
