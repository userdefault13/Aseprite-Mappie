"""Round 10c: ridge connectors. Generalises Julius's south-bay fix to every ridge bay.

South side (taught): the straight back wall he drew in ridge 3-4 of seed 1003 is a face made of
the period-4 column cycle N1 N2 N3 N4 (A B C D) between a left joint column and a right joint
column. Here the same face is rebuilt for any bay width whose columns form a legal path
N1 -> ... -> N2 in the column-transition graph stored in main_learned_r10_connectors.json
(every edge is a set of H/D/A pairs already present in the taught/generated pair set).
Nothing is placed unless (a) both joint columns match exactly and (b) every pair in the patched
window is in the legal pair set (or was already present before the patch). Otherwise a gap is logged.

North side: not resolved (no legal source for a straight north rim); logged per ridge.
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


def face_path(cfg: dict, width: int):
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
    hits = [v for (n, _r), v in best.items() if n == s["end"]]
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
    legal = cfg["legal"]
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
        if lc != [15 if v in walk else v for v in left] or rc not in [[_norm(v, walk) for v in q] for q in rights]:
            gaps.append(dict(kind="r10c_south_bay_skipped", reason="joint columns differ from taught context", **info))
            continue
        if int(l1[top, x0 + 1]) == cols["N1"][0]:
            continue  # already straight (round-10 exact patch)
        path = face_path(cfg, wf)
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


def north_gaps(ridges: list) -> list:
    out = []
    for r in ridges:
        if len(r["boxes"]) == 1:
            y0, x0, y1, x1 = (int(v) for v in r["boxes"][0])
            out.append(dict(kind="r10c_north_bay_unresolved", ridge=[int(r["a"]), int(r["b"])], box=[y0, x0, y1, x1],
                            note="straight north rim not derivable from taught pairs; V-notch kept"))
    return out
