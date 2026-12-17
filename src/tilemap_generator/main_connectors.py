"""Round 10c: ridge connectors. Generalises Julius's south-bay fix to every ridge bay.

South side (taught): the straight back wall he drew in ridge 3-4 of seed 1003 is a face made of
the period-4 column cycle N1 N2 N3 N4 (A B C D) between a left joint column and a right joint
column. Here the same face is rebuilt for any bay width whose columns form a legal path
N1 -> ... -> N2 in the column-transition graph stored in main_learned_r10_connectors.json
(every edge is a set of H/D/A pairs already present in the taught/generated pair set).
Nothing is placed unless (a) both joint columns match exactly and (b) every pair in the patched
window is in the legal pair set (or was already present before the patch). Otherwise a gap is logged.

North side: see the round-10d block at the end of this file.
Load only: auto_placement must be false.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np

CONNECTORS = "main_learned_r10_connectors.json"
_DIRS = {"H": (0, 1), "V": (1, 0), "D": (1, 1), "A": (1, -1)}


@lru_cache(maxsize=1)
def load_config() -> dict:
    d = json.loads(Path(__file__).with_name(CONNECTORS).read_text())
    if d.get("auto_placement"):
        raise ValueError("main_learned_r10_connectors.json: auto_placement must be false (load only)")
    d["legal"] = {k: {(a, b) for a, b in v} for k, v in d["legal_pairs"].items()}
    return d


def _pairs(g: np.ndarray) -> set:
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


def _unseen_at_changes(old: np.ndarray, new: np.ndarray, legal: dict) -> list:
    """Pairs of `new` that involve a changed cell and are not in the legal pair set."""
    ch = np.pad(old != new, 1)
    g = np.pad(np.asarray(new, np.int64), 1)
    H, W = g.shape
    bad = set()
    for k, (dy, dx) in _DIRS.items():
        xs0, xs1 = max(0, -dx), W - max(0, dx)
        a, b = g[0:H - dy, xs0:xs1], g[dy:H, xs0 + dx:xs1 + dx]
        m = ((a != 0) | (b != 0)) & (ch[0:H - dy, xs0:xs1] | ch[dy:H, xs0 + dx:xs1 + dx])
        for v in np.unique(a[m] * 100000 + b[m]):
            pr = (int(v // 100000), int(v % 100000))
            if pr not in legal[k]:
                bad.add((k,) + pr)
    return sorted(bad)


def _repaint_walkable(new: np.ndarray, free: list, fixed_changed: np.ndarray, legal: dict, walk: tuple, limit: int = 20000):
    """Choose 15/16/101 for the free walkable cells (original value tried first) so that every pair that
    touches a free cell is in the legal set. Returns the repainted window or None."""
    g = np.pad(np.asarray(new, np.int64), 1)
    H, W = g.shape
    order = sorted((y + 1, x + 1) for y, x in free)
    pending = set(order)
    nodes = [0]

    def ok(y, x, v):
        for k, (dy, dx) in _DIRS.items():
            for sgn in (1, -1):
                y2, x2 = y + sgn * dy, x + sgn * dx
                if not (0 <= y2 < H and 0 <= x2 < W) or (y2, x2) in pending:
                    continue
                a, b = (v, int(g[y2, x2])) if sgn == 1 else (int(g[y2, x2]), v)
                if (a or b) and (a, b) not in legal[k]:
                    return False
        return True

    def dfs(i):
        if i == len(order):
            return True
        nodes[0] += 1
        if nodes[0] > limit:
            return False
        y, x = order[i]
        pending.discard((y, x))
        orig = int(g[y, x])
        for v in [orig] + [q for q in walk if q != orig]:
            if ok(y, x, v):
                g[y, x] = v
                if dfs(i + 1):
                    return True
        g[y, x] = orig
        pending.add((y, x))
        return False

    return g[1:-1, 1:-1].copy() if dfs(0) else None


def face_path(cfg: dict, width: int, end: str | None = None):
    """Cheapest column-name path start..end of the given width; the pure A B C D cycle costs 0."""
    s = cfg["south"]
    cyc = s["cycle"]
    nxt = {cyc[i]: cyc[(i + 1) % 4] for i in range(4)}
    best = {(s["start"], 1): (0, [s["start"]])}
    for _ in range(width - 1):
        new = {}
        for (a, run), (c, p) in best.items():
            for b in s["edges"].get(a, []):
                r2 = run + 1 if a == b else 1
                if r2 > 2:
                    continue  # the taught doubled column is two wide, never three
                c2 = c + (0 if nxt[a] == b else 1 if a == b else 3)
                if (b, r2) not in new or c2 < new[(b, r2)][0]:
                    new[(b, r2)] = (c2, p + [b])
        best = new
    hits = [v for (n, _r), v in best.items() if n == (end or s["end"])]
    return None if not hits or width < 2 else min(hits, key=lambda v: v[0])[1]


def _norm(v, walk):
    return 15 if v in walk else int(v)


def apply_south_bays(l1: np.ndarray, ridges: list, cfg: dict | None = None) -> dict:
    """Rebuild the south bay of every single-box ridge as a straight face. Returns a report."""
    cfg = cfg or load_config()
    s = cfg["south"]
    walk = set(s["walkable"])
    left = list(s["left_joint"])
    rights = [list(r) for r in s["right_joints"]]
    cols = s["columns"]
    legal = load_north()["legal"]  # r10 legal pairs + the pairs learned from Julius's round-10d edit
    done, gaps = [], []
    for ri, r in enumerate(ridges):
        bx = r["boxes"]
        info = dict(ridge=[int(r["a"]), int(r["b"])])
        if len(bx) != 1:
            gaps.append(dict(kind="r10c_south_bay_skipped", reason="jog ridge (multi-box)", **info))
            continue
        y0, x0, y1, x1 = (int(v) for v in bx[0])
        info["box"] = [y0, x0, y1, x1]
        wf = x1 - x0 - 2
        top = y1 - s["face_top"]
        if wf < 2 or y1 - y0 < 12 or top < 4 or x0 < 4 or x1 + 5 > l1.shape[1]:
            gaps.append(dict(kind="r10c_south_bay_skipped", reason="bay too small", **info))
            continue
        lc = [_norm(v, walk) for v in l1[top:top + 6, x0]]
        rc = [_norm(v, walk) for v in l1[top:top + 6, x1 - 1]]
        rn = [[_norm(v, walk) for v in q] for q in rights]
        if lc != [15 if v in walk else v for v in left] or rc not in rn:
            gaps.append(dict(kind="r10c_south_bay_skipped", reason="joint columns differ from taught context", **info))
            continue
        if int(l1[top, x0 + 1]) == cols["N1"][0]:
            continue  # already straight (round-10 exact patch)
        # round 10d: the variant right joint (37 36 52 ...) closes on column N4 (Julius's ridge 0-1 face, N1..N4 N1..N4)
        end_by_joint = load_north()["south"]["end_by_right_joint"]
        path = face_path(cfg, wf, end_by_joint[rn.index(rc)] if len(end_by_joint) > rn.index(rc) else None)
        if path is None:
            gaps.append(dict(kind="r10c_south_bay_skipped", reason="no legal column path for face width %d" % wf, **info))
            continue
        wy0, wy1, wx0, wx1 = top - 4, y1 + 1, x0 - 4, x1 + 5
        old = l1[wy0:wy1, wx0:wx1].copy()
        new = old.copy()
        for i, nm in enumerate(path):
            cx = x0 + 1 + i - wx0
            for k, v in enumerate(cols[nm]):
                new[top + k - wy0, cx] = v
            new[top + s["face_rows"] - wy0:y1 - wy0, cx] = 0
        # the plateau lattice (15/16/101) is global; near the joints re-pick those cells from legal pairs only
        free = [(yy, xx) for yy in range(top - 3 - wy0, top + 1 - wy0) for xx in range(new.shape[1])
                if int(new[yy, xx]) in walk and (xx >= x1 - 3 - wx0 or xx <= x0 + 2 - wx0)]
        fixed = _repaint_walkable(new, free, new != old, legal, tuple(s["walkable"]))
        if fixed is not None:
            new = fixed
        bad = _unseen_at_changes(old, new, legal) if fixed is not None else [("-", 0, 0)]
        if bad:
            gaps.append(dict(kind="r10c_south_bay_skipped", reason="patched window has unseen pairs", unseen=[list(b) for b in bad[:6]], **info))
            continue
        l1[wy0:wy1, wx0:wx1] = new
        done.append(dict(width=wf, path="".join(p[1] for p in path), **info))
    return dict(done=done, gaps=gaps)


# ---------------------------------------------------------------------------------------------
# Round 10d: Julius's north-side connector edit (julius_north_connector_2026-12-05.aseprite)
#   * north straight face: left bevel + flat 2/3 over 9/8 rim + right bevel, between the NE and NW inner
#     corners of a bay (or one bevel plus the existing rim for an isolated corner)
#   * isolated SW inner corner: the face runs on N1 N2 and a diagonal staircase closes it
# Template cells with id -2 are plateau cells (walkable 15/16/101), re-picked from legal pairs only.
# ---------------------------------------------------------------------------------------------
NORTH_JSON = "main_learned_r10d_north.json"
FREE = -2


@lru_cache(maxsize=1)
def load_north() -> dict:
    d = json.loads(Path(__file__).with_name(NORTH_JSON).read_text())
    if d.get("auto_placement"):
        raise ValueError("main_learned_r10d_north.json: auto_placement must be false (load only)")
    base = load_config()
    legal = {k: set(v) for k, v in base["legal"].items()}
    for k, v in d["learned_pairs"].items():
        legal[k] |= {(a, b) for a, b in v}
    d["legal"] = legal
    return d


def inner_corners(topo: dict) -> list:
    """Concave corners of the coarse mask the L1 stamper has no standalone part for (tile coordinates)."""
    mk = np.pad(topo["mask"], 1)
    m0 = topo["margin"]
    out = []
    for dy, dx, nm in ((-1, 1, "NE"), (-1, -1, "NW"), (1, 1, "SE"), (1, -1, "SW")):
        for y, x in zip(*np.where(mk)):
            if mk[y + dy, x] and mk[y, x + dx] and not mk[y + dy, x + dx]:
                out.append(dict(corner=nm, y=int(m0 + 2 * (y - 1)), x=int(m0 + 2 * (x - 1))))
    return out


def _walk_at(y, x, trio=(15, 16, 101)):
    from . import main_parts as mp
    return mp.walkable_at(y, x, trio)


def _is_wall(l1, y, x, trio_list):
    return [int(v) for v in l1[y, x:x + 3]] in trio_list


def _rim_at(l1, y, c):
    return int(l1[y, c]) in (2, 3) and int(l1[y + 1, c]) in (8, 9)


def _solve_and_check(l1, cells, fills, footprint, legal, walk, limit=30000):
    """cells: {(y,x): id} fixed ids (0 allowed). fills: set of (y,x) plateau cells. footprint: (y0,y1,x0,x1).
    Returns (window origin, new window) or (None, reason)."""
    y0, y1, x0, x1 = footprint
    wy0, wy1, wx0, wx1 = y0 - 5, y1 + 6, x0 - 5, x1 + 6
    if wy0 < 0 or wx0 < 0 or wy1 > l1.shape[0] or wx1 > l1.shape[1]:
        return None, "window outside map"
    old = l1[wy0:wy1, wx0:wx1].copy()
    new = old.copy()
    for (y, x), v in cells.items():
        new[y - wy0, x - wx0] = v
    for (y, x) in fills:
        new[y - wy0, x - wx0] = _walk_at(y, x)
    fixed_cells = {(y - wy0, x - wx0) for (y, x) in cells}
    free = [(yy, xx) for yy in range(new.shape[0]) for xx in range(new.shape[1])
            if (yy, xx) not in fixed_cells and int(new[yy, xx]) in walk
            and (((yy + wy0, xx + wx0) in fills) or (y0 - 3 <= yy + wy0 <= y1 + 3 and x0 - 3 <= xx + wx0 <= x1 + 3))]
    fixed = _repaint_walkable(new, free, None, legal, tuple(sorted(walk)), limit=limit)
    if fixed is None:
        return None, "no legal plateau assignment"
    bad = _unseen_at_changes(old, fixed, legal)
    if bad:
        return None, "unseen pairs %s" % [list(b) for b in bad[:4]]
    return (wy0, wx0), fixed


def _place_north(l1, ne, nw, N, legal, walk):
    """ne/nw: (y,x) of the NE / NW inner corner record or None. Returns (ok, info)."""
    L = {(dy, dx): v for dy, dx, v in N["left"]}
    Rt = {(dy, dx): v for dy, dx, v in N["right"]}
    y = (ne or nw)[0]
    cells, fills = {}, set()
    H, W = l1.shape
    top, bot = N["rim_top"], N["rim_bottom"]
    if ne:
        x = ne[1]
        for dy in (-2, -1):  # wall rows the bevel replaces
            if not _is_wall(l1, y + dy, x - 1, N["wall_left"]):
                return False, "left wall context differs"
    if nw:
        x2 = nw[1]
        for dy in (-2, -1):
            if not _is_wall(l1, y + dy, x2, N["wall_right"]):
                return False, "right wall context differs"
    if ne and nw:
        x, x2 = ne[1], nw[1]
        if x2 - x < 8:
            return False, "bay too narrow for both bevels"
        c0, c1 = x + 4, x2 - 3
        t0 = top[0]
        topf = lambda c: top[(c - c0) % 2]
    elif ne:
        x = ne[1]
        c0 = x + 4
        cs = next((c for c in range(c0, min(W - 3, c0 + 80)) if all(_rim_at(l1, y, c + k) for k in range(3))), None)
        if cs is None:
            return False, "no existing rim to continue"
        c1 = cs - 1
        base_t = int(l1[y, cs])
        t_c0 = base_t if (cs - c0) % 2 == 0 else (top[0] + top[1] - base_t)
        topf = lambda c: top[0] + top[1] - t_c0 if (c - c0) % 2 else t_c0
    else:
        x2 = nw[1]
        c1 = x2 - 3
        ce = next((c for c in range(c1, max(2, c1 - 80), -1) if all(_rim_at(l1, y, c - k) for k in range(3))), None)
        if ce is None:
            return False, "no existing rim to continue"
        c0 = ce + 1
        base_t = int(l1[y, ce])
        topf = lambda c: base_t if (c - ce) % 2 == 0 else (top[0] + top[1] - base_t)
    if ne and nw:
        botf = lambda c: bot[(c - c0) % 2]
    elif ne:  # the bevel needs 9 under the first rim cell (x+4); keep it and flip the existing rim bottom if out of phase
        botf = lambda c: bot[(c - c0) % 2]
    else:
        b_ce = int(l1[y + 1, ce])
        botf = lambda c: b_ce if (c - ce) % 2 == 0 else (bot[0] + bot[1] - b_ce)
    for c in range(c0, c1 + 1):
        cells[(y, c)] = topf(c)
        cells[(y + 1, c)] = botf(c)
        cells[(y - 1, c)] = 0
        cells[(y - 2, c)] = 0
    rim_end = c1
    if ne and not nw and botf(cs) != int(l1[y + 1, cs]):
        c = cs
        while c < W - 1 and int(l1[y, c]) in (2, 3) and int(l1[y + 1, c]) in (8, 9):
            cells[(y + 1, c)] = botf(c)
            c += 1
        rim_end = c - 1
    if ne:
        for (dy, dx), v in L.items():
            cells[(y + dy, ne[1] + dx)] = v
    if nw:
        for (dy, dx), v in Rt.items():
            cells[(y + dy, nw[1] + dx)] = v
        cells[(y + 1, nw[1] - 2)] = botf(nw[1] - 2)
    # rim cells not part of template keep (y-2..y-1) empty only where empty already or the base arm sits
    for k, v in list(cells.items()):
        if v == FREE:
            fills.add(k)
            del cells[k]
    fx0 = (ne[1] - 1) if ne else c1 - 3
    fx1 = (nw[1] + 2) if nw else c0 + 3
    for yy in range(y + N["fill_rows"][0], y + N["fill_rows"][1] + 1):
        for xx in range(fx0, fx1 + 1):
            if int(l1[yy, xx]) not in walk and (yy, xx) not in cells:
                fills.add((yy, xx))
    allk = list(cells) + list(fills)
    fp = (min(k[0] for k in allk), max(k[0] for k in allk), min(k[1] for k in allk), max(k[1] for k in allk))
    # cells set to 0 that are already 0 are no-ops; fills override template zeros only where listed
    for k in fills:
        cells.pop(k, None)
    res, new = _solve_and_check(l1, cells, fills, fp, legal, walk)
    if res is None:
        return False, new
    wy0, wx0 = res
    l1[wy0:wy0 + new.shape[0], wx0:wx0 + new.shape[1]] = new
    return True, dict(y=int(y), x0=int(fx0), x1=int(fx1), rim=[int(c0), int(rim_end)])


def apply_north(l1: np.ndarray, corners: list) -> dict:
    """Straight north face for every NE / NW inner corner. Marks corner records `resolved_by`."""
    d = load_north()
    N = d["north"]
    legal = d["legal"]
    walk = set(load_config()["south"]["walkable"])
    done, gaps = [], []
    nes = {(c["y"], c["x"]): c for c in corners if c["corner"] == "NE"}
    nws = {(c["y"], c["x"]): c for c in corners if c["corner"] == "NW"}
    used = set()
    pairs = []
    for (y, x), ne in sorted(nes.items()):
        cand = sorted(k for k in nws if k[0] == y and k[1] > x and k not in used)
        if cand and cand[0][1] - x <= 80:
            nw = cand[0]
            used.add(nw)
            pairs.append((ne, nws[nw], (y, x), nw))
        else:
            pairs.append((ne, None, (y, x), None))
    for nw, c in sorted(nws.items()):
        if nw not in used:
            pairs.append((None, c, None, nw))
    for ne, nwc, nek, nwk in pairs:
        ok, info = _place_north(l1, nek, nwk, N, legal, walk)
        rec = dict(ne=list(nek) if nek else None, nw=list(nwk) if nwk else None)
        if ok:
            done.append(dict(info, **rec))
            for c in (ne, nwc):
                if c:
                    c["resolved_by"] = "r10d_north_straight_face"
        else:
            gaps.append(dict(kind="r10d_north_corner_skipped", reason=info, **rec))
    return dict(done=done, gaps=gaps)


def apply_sw(l1: np.ndarray, corners: list, skip: set) -> dict:
    """Isolated SW inner corner: extend the face on N1 N2 and close it with the diagonal staircase."""
    d = load_north()
    legal = d["legal"]
    walk = set(load_config()["south"]["walkable"])
    P = d["sw"]["patches"][0]
    (r0, r1), (c0, c1) = P["rows"], P["cols"]
    ctx = np.array(P["ctx"])
    fx = np.array(P["fixed"])
    face_ok = [list(v) for v in P["face_end_col_ids"]]
    done, gaps = [], []
    for c in corners:
        if c["corner"] != "SW" or (c["y"], c["x"]) in skip:
            continue
        y, x = c["y"], c["x"]
        if y + r0 < 0 or x + c0 < 0 or y + r1 >= l1.shape[0] or x + c1 >= l1.shape[1]:
            continue
        blk = l1[y + r0:y + r1 + 1, x + c0:x + c1 + 1]
        nb = np.where(np.isin(blk, list(walk)), 15, blk)
        m = np.ones(ctx.shape, bool)
        m[2:7, 0] = False  # face end column checked below
        if not np.array_equal(nb[m], ctx[m]):
            gaps.append(dict(kind="r10d_sw_corner_skipped", reason="corner block differs from taught context", y=y, x=x))
            continue
        if [int(v) for v in nb[2:7, 0]] not in face_ok:
            gaps.append(dict(kind="r10d_sw_corner_skipped", reason="face end column differs", y=y, x=x))
            continue
        cells, fills = {}, set()
        for i in range(fx.shape[0]):
            for j in range(fx.shape[1]):
                v = int(fx[i, j])
                if v == -1:
                    continue
                cell = (y + r0 + i, x + c0 + j)
                if v == FREE:
                    fills.add(cell)
                else:
                    cells[cell] = v
        fp = (y + r0, y + r1, x + c0, x + c1)
        res, new = _solve_and_check(l1, cells, fills, fp, legal, walk)
        if res is None:
            gaps.append(dict(kind="r10d_sw_corner_skipped", reason=new, y=y, x=x))
            continue
        wy0, wx0 = res
        l1[wy0:wy0 + new.shape[0], wx0:wx0 + new.shape[1]] = new
        c["resolved_by"] = "r10d_sw_staircase"
        done.append(dict(y=y, x=x))
    return dict(done=done, gaps=gaps)
