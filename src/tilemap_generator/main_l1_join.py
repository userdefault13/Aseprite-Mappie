"""Round 15: L1 formations join through Julius's taught L/U joins (mountain.aseprite, 2026-12-06 19:15).

Julius: "okay in mountain i have a break down of L and U shapes for all 4 sides". His sheet has an assembled 4-lobe join
formation (U notches on N/E/S/W, L corners between the lobes), a compact 4-lobe join and the exploded parts of both.

Growth is round 14 first (main_l1_grow: every formation starts as the smallest formable mountain and climbs the taught
ladder; formations do not touch). Then the join fill: a 16x16 window slides over the mask and every mask cell inside it is
re-tiled so that every 2x2 window of tiles is one that occurs in his complete pieces (the round-14 ladder, rect bodies and
the assembled 4-lobe L/U join formation, plus horizontal mirrors). Formation cells prefer their own tile, uncovered mask
cells prefer mountain. A window is kept only if coverage grows, every adjacency pair is in the round-15 taught set
(main_learned_r15_l1_LU_joins.json) and nothing falls below the smallest mountain. No pairing is invented.
What is still uncovered is hidden (ground).
"""
from __future__ import annotations

import json
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import main_l1_grow as grow
from . import main_r13 as r13

JSONS = {15: "main_learned_r15_l1_LU_joins.json", 16: "main_learned_r16_l1_cross_joins.json", 17: "main_learned_r17_l1_plateau_fill.json",
         18: "main_learned_r18_l1_cross_to_rect.json",
         20: "main_learned_r20_l1_world100_edit.json",
         21: "main_learned_r21_l1_plateau_open.json",
         23: "main_learned_r21_l1_plateau_open.json",
         24: "main_learned_r21_l1_plateau_open.json",
         25: "main_learned_r25_l1_filled_example.json",
         26: "main_learned_r25_l1_filled_example.json",
         27: "main_learned_r25_l1_filled_example.json",
         28: "main_learned_r25_l1_filled_example.json",
         29: "main_learned_r25_l1_filled_example.json",
         30: "main_learned_r25_l1_filled_example.json",
         31: "main_learned_r31_l1_handbuild.json",
         32: "main_learned_r32_l1_handbuild_east.json",
         33: "main_learned_r33_l1_filled_rules.json",
         34: "main_learned_r33_l1_filled_rules.json",
         35: "main_learned_r33_l1_filled_rules.json",
         36: "main_learned_r33_l1_filled_rules.json",
         37: "main_learned_r37_l1_sample08_joins.json",
         38: "main_learned_r38_l1_sample15_hills.json"}   # round 38: v37 + sample15 seed518 I/U hand-mod windows/pairs; round 37: sample-08 joins
VERSION = 18   # round 18: + cross with all 4 arms joined to rect bodies; r17: his plateau answers (18 holes = plateau, asymmetric variants kept, interiors = yellow checkerboard); r16: + his N-S / W-E cross (straight arms meeting faces, inside corners) and the completed compact join
JSON_NAME = JSONS[VERSION]
WIN18 = 24   # 24 -> 52.3% crop / 55.6% red box; 28 -> 52.5% / 53.9%; 32 -> 55.7% / 53.9% on the crop but the 70x90 test mask never finished (backtracking blow-up), so 24 stays


VERSION_DEFAULT = VERSION


def use_version(v: int) -> None:
    """Switch the learned set (15 = L/U join sheet, 16 = + cross). Clears every cache."""
    global VERSION, JSON_NAME
    VERSION, JSON_NAME = int(v), JSONS[int(v)]
    for f in (load_r15, taught_pairs, _tables, templates, strict_pairs, seam_pairs, _base_windows, _wmodel, imitate_stamps, imitate_subs):
        f.cache_clear()
JOIN_MIN_GAIN = 6
RULE2_PATH = None    # bool tile grid of path (Dirt) tiles: never overwritten, never part of a bridge
RULE2_GRASS = None   # round 27 rule 2: bool tile grid of empty grass that is not path/trees/POI/water (set by main_mountain_world); None = no extra cells
SEAM_R = 2
NODE_LIMIT = 4000
_DIRS = {"H": (0, 1), "V": (1, 0), "D": (1, 1), "A": (1, -1)}


@lru_cache(maxsize=1)
def load_r15() -> dict:
    d = json.loads(Path(__file__).with_name(JSON_NAME).read_text())
    if d.get("auto_placement"):
        raise ValueError(JSON_NAME + ": auto_placement must be false")
    return d


@lru_cache(maxsize=1)
def taught_pairs() -> frozenset:
    return frozenset(tuple(p) for p in load_r15()["pairs"])


def is_taught(ids: np.ndarray) -> bool:
    return not (r13.pairs(ids) - taught_pairs())


@lru_cache(maxsize=1)
def _tables():
    """alphabet + per-direction allowed tables (dense bool, and python bitsets over the alphabet)."""
    used = set()
    for ids in templates().values():  # L1 tiles only: the tiles his taught L1 pieces actually use
        used |= {int(v) for v in np.unique(ids)}
    used.add(0)
    T = {p for p in seam_pairs() if p[1] in used and p[2] in used}
    alpha = sorted(used)
    idx = {t: i for i, t in enumerate(alpha)}
    M = max(alpha) + 1
    dense = {}
    fw, bw = {}, {}
    for k in _DIRS:
        m = np.zeros((M, M), bool)
        m[0, 0] = True
        f = [0] * len(alpha)
        b = [0] * len(alpha)
        f[idx[0]] |= 1 << idx[0]
        b[idx[0]] |= 1 << idx[0]
        for kk, a, c in T:
            if kk == k:
                m[a, c] = True
                f[idx[a]] |= 1 << idx[c]
                b[idx[c]] |= 1 << idx[a]
        dense[k], fw[k], bw[k] = m, f, b
    return alpha, idx, dense, fw, bw


@lru_cache(maxsize=1)
def templates() -> dict:
    """name -> ids: the round-14 ladder pieces (smallest first), small rect bodies and his join formation."""
    t = dict(grow.fixed_templates())
    for ch in (5, 6, 7):
        for cw in (5, 6, 7):
            t["rect_%dx%d" % (2 * ch, 2 * cw)] = grow.rect_body(ch, cw, 0)
    for name, ids in load_r15()["templates"].items():
        t[name] = np.array(ids, np.int64)
    return {k: v for k, v in sorted(t.items(), key=lambda kv: (int((kv[1] != 0).sum()), kv[0])) if is_taught(v)}


@lru_cache(maxsize=1)
def strict_pairs() -> frozenset:
    """Seam pairs: only adjacencies that occur inside his complete taught pieces (ladder, rect bodies, the join formation,
    the compact join's drawn cells) plus their horizontal mirror. A strict subset of taught_pairs()."""
    s = set()
    for ids in templates().values():
        s |= r13.pairs(ids)
    np_ = load_r15()["new_pairs"]
    if isinstance(np_, dict):
        s |= {tuple(p) for p in np_.get("compact_join", [])}
    s |= r13.mirror_pairs(s, r13.load_r13()["flip"])
    return frozenset(s & taught_pairs())


PLATEAU = (14, 15, 16, 17, 37, 38, 101)


@lru_cache(maxsize=1)
def seam_pairs() -> frozenset:
    """Pairs a seam may use: every in-piece pair, plus every other taught pair except a plateau tile against bare ground
    (those come from his edited maps where another layer covers the edge; in a seam they leave open plateau edges)."""
    P = set(PLATEAU)
    if VERSION >= 21:  # round 21: Julius allows plateau fill to touch grass with no rim
        extra = set(taught_pairs())
    else:
        extra = {p for p in taught_pairs() if not (0 in p[1:] and (p[1] in P or p[2] in P))}
    return frozenset(strict_pairs() | extra)


def windows2(ids: np.ndarray) -> set:
    """Every 2x2 window (zero padded) of a piece, as (nw, ne, sw, se), all-zero excluded."""
    g = np.pad(np.asarray(ids, np.int64), 1)
    a, b, c, d = g[:-1, :-1], g[:-1, 1:], g[1:, :-1], g[1:, 1:]
    k = np.stack([a, b, c, d], -1).reshape(-1, 4)
    k = k[(k != 0).any(1)]
    return {tuple(int(v) for v in r) for r in np.unique(k, axis=0)}


_EXTRA_W2: set = set()


def window_set() -> set:
    """2x2 windows a seam may form: those inside his complete pieces (ladder, rect bodies, the join formation, the drawn
    cells of the compact join) and their horizontal mirrors, plus the pieces already placed in this run."""
    return _base_windows() | _EXTRA_W2


@lru_cache(maxsize=1)
def _base_windows() -> frozenset:
    w = set()
    fl = r13.load_r13()["flip"]
    pieces = list(templates().values())
    for ch in range(5, 11):
        for cw in range(5, 11):
            for v in range(4):
                pieces.append(grow.rect_body(ch, cw, v))
    for ids in pieces:
        w |= windows2(ids)
        try:
            m = r13._mirror(ids)
            if is_taught(m):
                w |= windows2(m)
        except Exception:
            pass
    for grp in load_r15().get("new_windows_r20", {}).values():  # round 20: 2x2 windows from his hand-painted world window
        w |= {tuple(int(v) for v in x) for x in grp} - {(0, 0, 0, 0)}
    return frozenset(w)


def bad_windows(g: np.ndarray, y0, y1, x0, x1) -> np.ndarray:
    """Mask (same window, no padding) of cells in a 2x2 window outside window_set()."""
    W2 = window_set()
    sy0, sy1, sx0, sx1 = max(0, y0 - 1), min(g.shape[0], y1 + 1), max(0, x0 - 1), min(g.shape[1], x1 + 1)
    G = np.zeros((y1 - y0 + 2, x1 - x0 + 2), np.int64)
    G[sy0 - y0 + 1:sy1 - y0 + 1, sx0 - x0 + 1:sx1 - x0 + 1] = g[sy0:sy1, sx0:sx1]
    out = np.zeros(G.shape, bool)
    for yy in range(G.shape[0] - 1):
        for xx in range(G.shape[1] - 1):
            k = (int(G[yy, xx]), int(G[yy, xx + 1]), int(G[yy + 1, xx]), int(G[yy + 1, xx + 1]))
            if any(k) and k not in W2:
                out[yy:yy + 2, xx:xx + 2] = True
    return out[1:-1, 1:-1]


def bad_cells(g: np.ndarray, y0=0, y1=None, x0=0, x1=None) -> np.ndarray:
    """Cells of g[y0:y1, x0:x1] (zero padded) that take part in an untaught pair; returns a mask the size of the window+2."""
    _, _, dense, _, _ = _tables()
    y1 = g.shape[0] if y1 is None else y1
    x1 = g.shape[1] if x1 is None else x1
    G = np.zeros((y1 - y0 + 2, x1 - x0 + 2), np.int64)
    sy0, sy1, sx0, sx1 = max(0, y0 - 1), min(g.shape[0], y1 + 1), max(0, x0 - 1), min(g.shape[1], x1 + 1)
    G[sy0 - y0 + 1:sy1 - y0 + 1, sx0 - x0 + 1:sx1 - x0 + 1] = g[sy0:sy1, sx0:sx1]
    H, W = G.shape
    out = np.zeros((H, W), bool)
    M = dense["H"].shape[0]
    for k, (dy, dx) in _DIRS.items():
        xs0, xs1 = max(0, -dx), W - max(0, dx)
        a = G[0:H - dy, xs0:xs1]
        b = G[dy:H, xs0 + dx:xs1 + dx]
        okv = np.zeros(a.shape, bool)
        inr = (a < M) & (b < M)
        okv[inr] = dense[k][a[inr], b[inr]]
        okv &= ~((a >= M) | (b >= M))
        bad = ~okv
        out[0:H - dy, xs0:xs1] |= bad
        out[dy:H, xs0 + dx:xs1 + dx] |= bad
    return out


def solve_seam(g: np.ndarray, var: np.ndarray, allow: np.ndarray, node_limit: int = NODE_LIMIT):
    """Assign g at var cells (allow = may be non-zero) so every pair touching them is taught. Fixed cells keep their value.
    Returns the solved copy or None. Exact search (arc consistency + MRV backtracking, preferred value = current)."""
    alpha, idx, _, fw, bw = _tables()
    N = len(alpha)
    H, W = g.shape
    Z = 1 << idx[0]
    ALL = (1 << N) - 1
    cells = [tuple(c) for c in np.argwhere(var)]
    vset = set(cells)
    dom = {}
    nbrs = []
    for k, (dy, dx) in _DIRS.items():
        nbrs.append((dy, dx, fw[k], bw[k]))

    def sup(d, tbl):
        m = 0
        x = d
        while x:
            lb = x & -x
            m |= tbl[lb.bit_length() - 1]
            x ^= lb
        return m

    def val(y, x):
        if (y, x) in vset:
            return dom[(y, x)]
        if 0 <= y < H and 0 <= x < W:
            v = int(g[y, x])
            return (1 << idx[v]) if v in idx else 0
        return Z

    for (y, x) in cells:
        dom[(y, x)] = ALL if allow[y, x] else Z
    for (y, x) in cells:  # fixed neighbours prune
        d = dom[(y, x)]
        for dy, dx, f, b in nbrs:
            for sy, sx, tb in ((y - dy, x - dx, f), (y + dy, x + dx, b)):
                if (sy, sx) not in vset:
                    d &= sup(val(sy, sx), tb)
        if not d:
            return None
        dom[(y, x)] = d

    def propagate(stack):
        while stack:
            y, x = stack.pop()
            d0 = dom[(y, x)]
            for dy, dx, f, b in nbrs:
                for ny, nx, tb in ((y + dy, x + dx, f), (y - dy, x - dx, b)):
                    if (ny, nx) in vset:
                        nd = dom[(ny, nx)] & sup(d0, tb)
                        if nd != dom[(ny, nx)]:
                            if not nd:
                                return False
                            dom[(ny, nx)] = nd
                            stack.append((ny, nx))
        return True

    if not propagate(list(cells)):
        return None
    pref = {c: int(g[c]) for c in cells}
    nodes = [0]

    def order(c, d):
        opts = [i for i in range(N) if d >> i & 1]
        p = idx.get(pref[c])
        opts.sort(key=lambda i: (i != p, alpha[i] == 0, i))
        return opts

    W2 = window_set()
    cur = {}
    cells.sort()

    def known(y, x):
        if (y, x) in vset:
            return cur.get((y, x))
        if 0 <= y < H and 0 <= x < W:
            return int(g[y, x])
        return 0

    def win_ok(y, x):
        for wy, wx in ((y - 1, x - 1), (y - 1, x), (y, x - 1), (y, x)):
            k = (known(wy, wx), known(wy, wx + 1), known(wy + 1, wx), known(wy + 1, wx + 1))
            if None in k:
                continue
            if any(k) and k not in W2:
                return False
        return True

    def dfs(i):
        nodes[0] += 1
        if nodes[0] > node_limit:
            return False
        if i == len(cells):
            return True
        c = cells[i]
        for v in order(c, dom[c]):
            saved = dict(dom)
            dom[c] = 1 << v
            cur[c] = alpha[v]
            if win_ok(*c) and propagate([c]) and dfs(i + 1):
                return True
            dom.clear()
            dom.update(saved)
            cur.pop(c, None)
        return False

    if not dfs(0):
        return None
    out = g.copy()
    for c in cells:
        out[c] = cur[c]
    return out


def _corr(m: np.ndarray, ids: np.ndarray) -> np.ndarray:
    H, W = m.shape
    h, w = ids.shape
    out = np.zeros((H - h + 1, W - w + 1), np.int32)
    for dy, dx in zip(*np.nonzero(ids)):
        out += m[dy:dy + H - h + 1, dx:dx + W - w + 1]
    return out


def try_join(l1: np.ndarray, target: np.ndarray, ids: np.ndarray, y: int, x: int):
    """Union of l1 and the piece at (y, x) (piece fills empty cells only), seam re-solved. Returns (new_l1, seam) or None."""
    h, w = ids.shape
    g = l1.copy()
    win = g[y:y + h, x:x + w]
    put = (ids != 0) & (win == 0)
    win[put] = ids[put]
    y0, y1, x0, x1 = max(0, y - 1), min(g.shape[0], y + h + 1), max(0, x - 1), min(g.shape[1], x + w + 1)
    bad = bad_cells(g, y0, y1, x0, x1)[1:-1, 1:-1] | bad_windows(g, y0, y1, x0, x1)
    if not bad.any():
        return g, []
    full = np.zeros(g.shape, bool)
    full[y0:y1, x0:x1] = bad
    var = full.copy()
    for _ in range(SEAM_R):
        var = grow._dilate1(var)
    var &= target | (g != 0)
    sol = solve_seam(g, var, target)
    if sol is None:
        return None
    sy0, sy1 = max(0, y0 - SEAM_R - 1), min(g.shape[0], y1 + SEAM_R + 1)
    sx0, sx1 = max(0, x0 - SEAM_R - 1), min(g.shape[1], x1 + SEAM_R + 1)
    if bad_cells(sol, sy0, sy1, sx0, sx1).any() or bad_windows(sol, sy0, sy1, sx0, sx1).any():
        return None
    seam = [(int(a), int(b), int(sol[a, b])) for a, b in np.argwhere(var)]
    return sol, seam


def join_pass(l1: np.ndarray, target: np.ndarray, min_gain: int = JOIN_MIN_GAIN, max_joins: int = 100000, tries_per_round: int = 60):
    l1 = l1.copy()
    tpl = templates()
    joins = []
    failed = set()
    while len(joins) < max_joins:
        unc = (target & (l1 == 0)).astype(np.int32)
        if unc.sum() < min_gain:
            break
        near = grow._dilate1(l1 != 0).astype(np.int32)
        cands = []
        for name, ids in tpl.items():
            h, w = ids.shape
            if h > target.shape[0] or w > target.shape[1]:
                continue
            fit = grow._fitmap(target, ids)
            gain = _corr(unc, ids)
            touch = _corr(near, ids)
            ok = fit & (gain >= min_gain) & (touch > 0)
            for yy, xx in zip(*np.nonzero(ok)):
                cands.append((-int(gain[yy, xx]), int((ids != 0).sum()), name, int(yy), int(xx)))
        if not cands:
            break
        cands.sort()
        done = False
        tried = 0
        for ng, _n, name, yy, xx in cands:
            if (name, yy, xx) in failed:
                continue
            tried += 1
            if tried > tries_per_round:
                break
            r = try_join(l1, target, tpl[name], yy, xx)
            if r is None:
                failed.add((name, yy, xx))
                continue
            new, seam = r
            gained = int((target & (new != 0)).sum() - (target & (l1 != 0)).sum())
            if gained < min_gain or ((new != 0) & ~target).any():
                failed.add((name, yy, xx))
                continue
            l1 = new
            joins.append(dict(piece=name, y=yy, x=xx, gain=gained, seam=seam))
            done = True
            break
        if not done:
            break
    return l1, joins


def fill_pass(l1: np.ndarray, target: np.ndarray, win: int = 16, stride: int = 4, node_limit: int = 30000, passes: int = 2):
    """Slide a win x win window over the mask; inside it, re-tile every mask cell with his 2x2 windows (formation cells
    prefer their tile, uncovered mask cells prefer mountain). Keep a window only if coverage grows, every pair stays taught
    and nothing drops below the smallest mountain. Returns (l1, patches) where patches replay the run exactly."""
    out = l1.copy()
    patches = []
    H, W = target.shape
    for _ in range(passes):
        grew = False
        for y in range(0, max(1, H - 4), stride):
            for x in range(0, max(1, W - 4), stride):
                box = np.zeros(target.shape, bool)
                box[y:y + win, x:x + win] = True
                if int((target & (out == 0) & box).sum()) < JOIN_MIN_GAIN:
                    continue
                pr = out.copy()
                pr[target & (out == 0)] = -1
                r = fill_region(out, box & target, target, node_limit=node_limit, prefer=pr)
                if r is None or int((r != 0).sum()) <= int((out != 0).sum()):
                    continue
                if r13.min_violations(r) or (r13.pairs(r[max(0, y - 2):y + win + 2, max(0, x - 2):x + win + 2]) - taught_pairs()):
                    continue
                ch = np.argwhere(r != out)
                patches.append(dict(y=y, x=x, cells=[(int(a), int(b), int(r[a, b])) for a, b in ch]))
                out = r
                grew = True
        if not grew:
            break
    return out, patches


def grow_mask(target: np.ndarray, variant_offset: int = 0) -> dict:
    """Round 14 growth from the smallest mountain, then the round-15 join fill (his L/U join windows)."""
    base = grow.grow_mask(target, variant_offset=variant_offset)
    _EXTRA_W2.clear()
    for f in base["formations"]:
        _EXTRA_W2.update(windows2(grow.spec_ids(tuple(f["spec"]))))
    l1, patches = fill_pass(base["l1"], target, win=(24 if VERSION < 18 else WIN18) if VERSION >= 16 else 16, stride=6 if VERSION >= 16 else 4)
    dropped = r13.enforce_mins(l1)
    comps, _ = r13.components(l1)
    covered = int(((l1 != 0) & target).sum())
    st = dict(base["stats"])
    st.update(covered_r14=st["covered"], covered=covered, hidden=int(target.sum()) - covered, join_fills=len(patches),
              formations_r14=st["formations"], formations=len(comps), mins_dropped=len(dropped),
              stray=int(((l1 != 0) & ~target).sum()))
    return dict(l1=l1, formations=base["formations"], patches=patches, stats=st, dropped=dropped)


def _components8(m: np.ndarray) -> int:
    from collections import deque
    occ = m != 0
    seen = np.zeros(occ.shape, bool)
    n = 0
    H, W = occ.shape
    for y0, x0 in zip(*np.nonzero(occ)):
        if seen[y0, x0]:
            continue
        n += 1
        q = deque([(int(y0), int(x0))])
        seen[y0, x0] = True
        while q:
            a, b = q.popleft()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    p, e = a + dy, b + dx
                    if 0 <= p < H and 0 <= e < W and occ[p, e] and not seen[p, e]:
                        seen[p, e] = True
                        q.append((p, e))
    return n


def grow_from_center(target: np.ndarray, node_limit: int = 300000) -> dict:
    """Round 19 (Julius t221u): one smallest mountain (hkit_k0) seeded at the centre of mass of each connected mask
    component, then the SAME formation is expanded by re-solving a frontier band with his taught 2x2 windows (joins,
    cross-to-rect, plateau checkerboard). Only the piece holding the seed is kept, so a connected mask gives one
    connected mountain. Growth stops where no taught window continues it."""
    target = np.asarray(target, bool)
    H, W = target.shape
    from .main_world import _label
    lab, n = _label(target, True)
    out = np.zeros((H, W), np.int64)
    seeds = []
    stops = []
    seed = grow.fixed_templates()[grow.SMALLEST]
    for i in range(1, n + 1):
        comp = lab == i
        ys, xs = np.nonzero(comp)
        cy, cx = ys.mean(), xs.mean()
        best = None
        for y in range(int(cy) - 12, int(cy) + 12):
            for x in range(int(cx) - 12, int(cx) + 12):
                if y < 0 or x < 0 or y + seed.shape[0] > H or x + seed.shape[1] > W:
                    continue
                if grow._fits(comp, seed, y, x):
                    d = (y + seed.shape[0] / 2 - cy) ** 2 + (x + seed.shape[1] / 2 - cx) ** 2
                    if best is None or d < best[0]:
                        best = (d, y, x)
        if best is None:
            stops.append(dict(component=i, reason="smallest mountain does not fit"))
            continue
        _, sy, sx = best
        cur = np.zeros((H, W), np.int64)
        r13.stamp(cur, seed, sy, sx)
        seeds.append(dict(component=i, y=sy, x=sx, com=[round(float(cy), 2), round(float(cx), 2)]))
        R = 4
        while True:
            unc = comp & (cur == 0)
            if not unc.any():
                break
            near_unc = unc.copy()
            for _ in range(3):
                near_unc = grow._dilate1(near_unc)
            band = cur != 0
            for _ in range(R):
                band = grow._dilate1(band)
            var = comp & band & ((cur == 0) | near_unc)
            prefer = np.where(cur != 0, cur, -1)
            r = fill_region(cur, var, comp, node_limit=node_limit, prefer=prefer)
            ok = False
            if r is not None:
                if _components8(r) > 1:
                    keep = _seed_component(r, sy + seed.shape[0] // 2, sx + seed.shape[1] // 2)
                    r = np.where(keep, r, 0)
                gain = int(((r != 0) & comp).sum() - ((cur != 0) & comp).sum())
                if gain > 0 and not r13.min_violations(r) and not (r13.pairs(r) - taught_pairs()):
                    cur = r
                    ok = True
            if ok:
                R = 4
            else:
                R += 4
                if R > 120:
                    stops.append(dict(component=i, reason="no taught continuation", uncovered=int(unc.sum())))
                    break
        out[cur != 0] = cur[cur != 0]
    covered = int(((out != 0) & target).sum())
    short = _shortfalls(target, out)
    for s_ in short:
        s_["why"] = _why_stopped(target, out, s_["bbox"])
    st = dict(target_cells=int(target.sum()), covered=covered, hidden=int(target.sum()) - covered,
              components=_components8(out), stray=int(((out != 0) & ~target).sum()), seeds=seeds, stops=stops,
              short_of_edge=short)
    return dict(l1=out, formations=[], patches=[], stats=st, dropped=[])


def _expand_seed(comp: np.ndarray, seed: np.ndarray, sy: int, sx: int, blocked: np.ndarray, node_limit: int,
                stop_R: int = 120, deadline=None, start=None) -> np.ndarray:
    """Expand ONE formation stamped at (sy, sx) outward inside `comp`, never entering `blocked` (other pieces plus a
    one-cell gap). Only the piece holding the seed is kept. Returns the grid of this piece alone."""
    H, W = comp.shape
    allowed = comp & ~blocked
    if start is None:
        cur = np.zeros((H, W), np.int64)
        r13.stamp(cur, seed, sy, sx)
    else:  # round 26: keep growing a piece that already exists
        cur = np.where(allowed | (start != 0), start, 0)
    R = 4
    fails = 0
    while True:
        if deadline is not None and time.time() > deadline:
            break
        unc = allowed & (cur == 0)
        if not unc.any():
            break
        near_unc = unc.copy()
        for _ in range(3):
            near_unc = grow._dilate1(near_unc)
        band = cur != 0
        for _ in range(R):
            band = grow._dilate1(band)
        var = allowed & band & ((cur == 0) | near_unc)
        prefer = np.where(cur != 0, cur, -1)
        r = fill_region(cur, var, allowed, node_limit=node_limit, prefer=prefer, mask=comp)
        ok = False
        if r is not None:
            if _components8(r) > 1:
                keep = _seed_component(r, sy + seed.shape[0] // 2, sx + seed.shape[1] // 2)
                r = np.where(keep, r, 0)
            gain = int(((r != 0) & allowed).sum() - ((cur != 0) & allowed).sum())
            if gain > 0 and not r13.min_violations(r) and not (r13.pairs(r) - taught_pairs()):
                cur = r
                ok = True
        if ok:
            R = 4
        else:
            R += 4
            if R > stop_R:
                break
    return cur


def _label_components(m: np.ndarray) -> list:
    from collections import deque
    m = np.asarray(m, bool)
    seen = np.zeros(m.shape, bool)
    H, W = m.shape
    out = []
    for y0, x0 in zip(*np.nonzero(m)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        q = deque([(int(y0), int(x0))])
        cells = []
        while q:
            a, b = q.popleft()
            cells.append((a, b))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    p, e = a + dy, b + dx
                    if 0 <= p < H and 0 <= e < W and m[p, e] and not seen[p, e]:
                        seen[p, e] = True
                        q.append((p, e))
        mk = np.zeros(m.shape, bool)
        for a, b in cells:
            mk[a, b] = True
        out.append(mk)
    return sorted(out, key=lambda k: -int(k.sum()))


def grow_multi(target: np.ndarray, node_limit: int = 20000, max_pieces: int = 12, imitate: bool = True, deadline=None) -> dict:
    """Round 21 (Julius): separate mountains inside one mask area are fine. Grow-from-center first (one smallest
    mountain at the mask component's centre of mass, expanded outward). Then, while an uncovered region of the mask can
    still hold the smallest mountain, seed another smallest mountain at that region's own centre of mass and expand it.
    Pieces keep >= 1 empty cell between them, so they stay separate. Nothing is hardcoded from his layout."""
    target = np.asarray(target, bool)
    if VERSION >= 23 and imitate:
        return grow_imitate(target, node_limit=node_limit)
    H, W = target.shape
    from .main_world import _label
    lab, n = _label(target, True)
    out = np.zeros((H, W), np.int64)
    seeds = []
    seed = grow.fixed_templates()[grow.SMALLEST]
    sh, sw = seed.shape

    def place(region, blocked):
        free = region & ~blocked
        ys, xs = np.nonzero(free)
        if not len(ys):
            return None
        cy, cx = ys.mean(), xs.mean()
        best = None
        for y in range(int(cy) - 14, int(cy) + 15):
            for x in range(int(cx) - 14, int(cx) + 15):
                if y < 0 or x < 0 or y + sh > H or x + sw > W:
                    continue
                if grow._fits(free, seed, y, x):
                    d = (y + sh / 2 - cy) ** 2 + (x + sw / 2 - cx) ** 2
                    if best is None or d < best[0]:
                        best = (d, y, x)
        return None if best is None else (best[1], best[2], [round(float(cy), 2), round(float(cx), 2)])

    for i in range(1, n + 1):
        comp = lab == i
        pieces = 0
        while pieces < max_pieces and (deadline is None or time.time() < deadline):
            occ = out != 0
            blocked = grow._dilate1(occ) & ~occ if pieces else np.zeros((H, W), bool)
            blocked = blocked | occ
            if pieces == 0:
                cand = place(comp, blocked)
            else:
                cand = None
                for reg in _label_components(comp & ~blocked):
                    cand = place(reg, blocked)
                    if cand is not None:
                        break
            if cand is None:
                break
            sy, sx, com = cand
            piece = _expand_seed(comp, seed, sy, sx, blocked, node_limit, stop_R=(120 if pieces == 0 else 24), deadline=deadline)
            if r13.min_violations(piece) or (r13.pairs(piece) - taught_pairs()):
                break
            out[piece != 0] = piece[piece != 0]
            pieces += 1
            seeds.append(dict(component=i, piece=pieces, y=int(sy), x=int(sx), com=com,
                              cells=int((piece != 0).sum())))
    covered = int(((out != 0) & target).sum())
    short = _shortfalls(target, out)
    for s_ in short:
        s_["why"] = _why_stopped(target, out, s_["bbox"])
    st = dict(target_cells=int(target.sum()), covered=covered, hidden=int(target.sum()) - covered,
              components=_components8(out), stray=int(((out != 0) & ~target).sum()), seeds=seeds, short_of_edge=short)
    return dict(l1=out, formations=[], patches=[], stats=st, dropped=[])


_STAMP_ORIGIN: dict = {}


@lru_cache(maxsize=1)
def imitate_stamps() -> tuple:
    """Round 23: Julius's hand-painted pieces as exact tile stamps (+ horizontal mirrors that stay fully taught)."""
    d = json.loads(Path(__file__).with_name("main_learned_r25_l1_filled_stamps.json" if VERSION >= 25 else "main_learned_r23_l1_julius_stamps.json").read_text())
    out = []
    for name, v in sorted(d["stamps"].items(), key=lambda kv: -kv[1]["cells"]):
        _STAMP_ORIGIN[name] = tuple(v["origin_in_window"])
        _STAMP_ORIGIN[name + "_mirror"] = tuple(v["origin_in_window"])
        ids = np.array(v["ids"], np.int64)
        if is_taught(ids):
            out.append((name, ids))
        try:
            m = r13._mirror(ids)
            if m.shape == ids.shape and not np.array_equal(m, ids) and is_taught(m):
                out.append((name + "_mirror", np.asarray(m, np.int64)))
        except Exception:
            pass
    return tuple(out)


def _zero_reach(blockmask: np.ndarray) -> np.ndarray:
    """Cells not in blockmask that 4-connect to the grid border through cells not in blockmask."""
    from collections import deque
    H, W = blockmask.shape
    seen = np.zeros((H, W), bool)
    q = deque()
    for y in range(H):
        for x in range(W):
            if (y in (0, H - 1) or x in (0, W - 1)) and not blockmask[y, x]:
                seen[y, x] = True
                q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            p, r = y + dy, x + dx
            if 0 <= p < H and 0 <= r < W and not blockmask[p, r] and not seen[p, r]:
                seen[p, r] = True
                q.append((p, r))
    return seen


def _pockets(out: np.ndarray, k: int) -> np.ndarray:
    """Empty cells that the pieces enclose once their gaps of up to 2k cells are closed (so a nearly closed bay counts)."""
    occ = out != 0
    d = occ.copy()
    for _ in range(k):
        d = grow._dilate1(d)
    return (~occ) & ~_zero_reach(d)


def _regions4(m: np.ndarray) -> list:
    H, W = m.shape
    seen = np.zeros((H, W), bool)
    res = []
    for y0, x0 in zip(*np.nonzero(m)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        st = [(int(y0), int(x0))]
        cells = []
        while st:
            y, x = st.pop()
            cells.append((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                p, r = y + dy, x + dx
                if 0 <= p < H and 0 <= r < W and m[p, r] and not seen[p, r]:
                    seen[p, r] = True
                    st.append((p, r))
        res.append(cells)
    return res


def _bad_win(g: np.ndarray) -> set:
    return windows2(g) - window_set()


def _post24(out: np.ndarray, target: np.ndarray, placed: list, stamps, deadline, keep_bay: bool = True) -> tuple:
    """Round 24: (c) drop rimless plateau slivers and put his peak stamps in their place, (2) fill every enclosed region
    (plateau tops, holes inside a piece) with the 15/16 checkerboard, 15 where y+x is even. A region that connects to the
    outside grass is not enclosed. His own empty bay (a big enclosed hole inside a stamp placed exactly) is left as he drew it."""
    H, W = out.shape
    P = set(PLATEAU)
    info = dict(slivers_removed=0, hills_replaced=0, enclosed_regions=0, enclosed_filled=0, enclosed_left_his_bay=0)
    out = out.copy()
    # (c) rimless slivers: an 8-connected piece made only of plateau tiles
    removed = np.zeros((H, W), bool)
    lab = _label_components(out != 0)
    for comp in lab:
        if set(int(v) for v in np.unique(out[comp])) <= P:
            removed |= comp
            out[comp] = 0
            info["slivers_removed"] += 1
    if removed.any():
        peaks = [t for nm, t in stamps if nm in ("julius_piece_5", "julius_piece_6")] + [grow.fixed_templates()[grow.SMALLEST]]
        zone = removed.copy()
        for _ in range(3):
            zone = grow._dilate1(zone)
        for _ in range(6):
            occ = out != 0
            free = target & zone & ~(occ | grow._dilate1(occ)) & ~_pockets(out, 3)
            best = None
            ys, xs = np.nonzero(removed)
            cy, cx = ys.mean(), xs.mean()
            for t in peaks:
                th, tw = t.shape
                for y in range(0, H - th + 1):
                    for x in range(0, W - tw + 1):
                        if grow._fits(free, t, y, x):
                            d = (y + th / 2 - cy) ** 2 + (x + tw / 2 - cx) ** 2
                            if best is None or d < best[0]:
                                best = (d, t, y, x)
            if best is None:
                break
            _, t, y, x = best
            cand = out.copy()
            r13.stamp(cand, t, y, x)
            if r13.min_violations(cand) or (r13.pairs(cand) - taught_pairs()):
                break
            out = cand
            info["hills_replaced"] += 1
            removed[y:y + t.shape[0], x:x + t.shape[1]] = False
            zone[y:y + t.shape[0], x:x + t.shape[1]] = False
    # (2) enclosed plateau tops / holes
    reach = _zero_reach(out != 0)
    enc = (out == 0) & ~reach
    exact = [(p["y"], p["y"] + p["h"], p["x"], p["x"] + p["w"]) for p in placed if p.get("trimmed", 1) == 0]
    base_bad = _bad_win(out)
    for cells in sorted(_regions4(enc), key=len, reverse=True):
        info["enclosed_regions"] += 1
        ys = [c[0] for c in cells]
        xs = [c[1] for c in cells]
        if keep_bay and len(cells) >= 100 and any(a <= min(ys) and max(ys) < b and c <= min(xs) and max(xs) < d for a, b, c, d in exact):
            info["enclosed_left_his_bay"] += 1
            continue
        if VERSION < 36 and any(not target[y, x] for y, x in cells):
            continue
        chk = np.zeros((H, W), np.int64)
        for y, x in cells:
            chk[y, x] = 15 if (y + x) % 2 == 0 else 16
        cand = np.where(chk != 0, chk, out)
        allow = target | (chk != 0)   # v36 rule 1: a hole the mountain surrounds is mountain, red mask or not
        ok = not r13.min_violations(cand) and not (r13.pairs(cand) - taught_pairs()) and _bad_win(cand) <= base_bad
        if not ok:   # close the seam with taught windows: re-solve the region plus a one-cell ring of the rim around it
            reg = chk != 0
            for rad in (1, 2, 3, 4, 6):   # widen the ring of rim cells the taught windows may re-tile around the hole
                v_ = reg.copy()
                for _ in range(rad):
                    v_ = grow._dilate1(v_)
                var = v_ & ((out != 0) | reg)
                r = fill_region(cand, var, var & allow, node_limit=8000, prefer=cand, nonzero=reg)
                if r is not None and all(r[y, x] != 0 for y, x in cells) and not ((r != 0) & ~allow).any() \
                        and not r13.min_violations(r) and not (r13.pairs(r) - taught_pairs()) and _bad_win(r) <= base_bad:
                    cand, ok = r, True
                    break
        if ok:
            out = cand
            info["enclosed_filled"] += 1
    reach = _zero_reach(out != 0)
    info["enclosed_unfilled_cells"] = int(((out == 0) & ~reach).sum())
    return out, info


@lru_cache(maxsize=1)
def imitate_subs() -> tuple:
    """Round 25: sub-formation stamps cut from Julius's filled example (+ horizontal mirrors that stay taught), biggest first."""
    d = json.loads(Path(__file__).with_name("main_learned_r25_l1_filled_stamps.json").read_text())
    out = []
    for name, v in list(d.get("subs", {}).items()) + list(d.get("stamps", {}).items()):   # sub-formations, then his whole pieces (peaks included)
        ids = np.array(v["ids"], np.int64)
        out.append((name, ids))
        try:
            m = r13._mirror(ids)
            if m.shape == ids.shape and not np.array_equal(m, ids) and is_taught(m) and not (windows2(m) - window_set()):
                out.append((name + "_mirror", np.asarray(m, np.int64)))
        except Exception:
            pass
    out.sort(key=lambda kv: -int((kv[1] != 0).sum()))
    return tuple(out)


def _place_subs25(out: np.ndarray, target: np.ndarray, subs, deadline) -> tuple:
    """Round 25: fill the leftover mask with his sub-formation stamps, biggest that fits first, one empty cell between pieces,
    never inside a pocket the pieces enclose. Position: the fit nearest the centre of the free mask."""
    H, W = out.shape
    S = 1
    while S < H + 64 or S < W + 64:
        S *= 2
    placed = []
    out = out.copy()
    occ_f = {}
    for nm, t in subs:
        o = np.zeros((S, S))
        o[:t.shape[0], :t.shape[1]] = (t != 0)
        occ_f[nm] = (np.conj(np.fft.rfft2(o)), int((t != 0).sum()))
    while time.time() < deadline:
        occ = out != 0
        free = target & ~(occ | grow._dilate1(occ)) & ~_pockets(out, 3)
        if not free.any():
            break
        ys, xs = np.nonzero(free)
        cy, cx = ys.mean(), xs.mean()
        F = np.fft.rfft2(free.astype(float), s=(S, S))
        done = False
        for nm, t in subs:
            cf, n = occ_f[nm]
            cnt = np.fft.irfft2(F * cf, s=(S, S))[:H, :W]
            h, w = t.shape
            fit = np.abs(cnt - n) < 0.5
            fit[H - h + 1:, :] = False
            fit[:, W - w + 1:] = False
            if not fit.any():
                continue
            fy, fx = np.nonzero(fit)
            order = np.argsort((fy + h / 2 - cy) ** 2 + (fx + w / 2 - cx) ** 2)
            for k in order[:5]:
                y, x = int(fy[k]), int(fx[k])
                cand = out.copy()
                r13.stamp(cand, t, y, x)
                if r13.min_violations(cand) or (r13.pairs(cand) - taught_pairs()):
                    continue
                out = cand
                placed.append(dict(stamp=nm, y=y, x=x, cells=n))
                done = True
                break
            if done:
                break
        if not done:
            break
    return out, placed


def _grow_pieces26(out: np.ndarray, target: np.ndarray, frozen: np.ndarray, deadline, node_limit: int) -> tuple:
    """Round 26: every placed piece that is not one of his exactly placed whole pieces keeps growing into its part of the mask
    (taught windows only, one empty cell between pieces) until it fills what it can or the time slice ends."""
    out = out.copy()
    pieces = [c for c in _label_components(out != 0) if not (c & frozen).any()]
    grown = 0
    for k, pc in enumerate(pieces):
        now = time.time()
        if now > deadline:
            break
        sl = now + (deadline - now) / (len(pieces) - k)
        ys, xs = np.nonzero(pc)
        i = int(np.argmin((ys - ys.mean()) ** 2 + (xs - xs.mean()) ** 2))
        grid = np.where(pc, out, 0)
        others = (out != 0) & ~pc
        blocked = others | grow._dilate1(others)
        new = _expand_seed(target, np.zeros((1, 1), np.int64), int(ys[i]), int(xs[i]), blocked, node_limit, stop_R=48, deadline=sl, start=grid)
        if r13.min_violations(new) or (r13.pairs(new) - taught_pairs()):
            continue
        if int((new != 0).sum()) > int(pc.sum()):
            out[pc] = 0
            out[new != 0] = new[new != 0]
            grown += 1
    return out, grown


def _bridge27(out: np.ndarray, target: np.ndarray, box: np.ndarray, deadline, node_limit: int) -> tuple:
    """Round 27 steps 2-3: connect separate pieces into one range. For each pair of pieces (closest first, one-cell gaps first),
    find the shortest corridor of free mask cells between them, force it to be mountain, and let the taught windows re-tile the
    corridor plus a band of both pieces' rims. Kept only when the two pieces really merge and no rule breaks."""
    out = out.copy()
    merged = 0
    tb = target & box
    for _round in range(12):
        if time.time() > deadline:
            break
        comps = _label_components(out != 0)
        cand = []
        for i in range(len(comps)):
            d = comps[i].copy()
            for k in range(1, 17):
                d = grow._dilate1(d)
                for j in range(i + 1, len(comps)):
                    if (d & comps[j]).any() and not any(c[0] == i and c[1] == j for c in cand):
                        cand.append((i, j, k))
        cand.sort(key=lambda c: c[2])
        did = False
        for i, j, _k in cand:
            if time.time() > deadline:
                break
            A, B = comps[i], comps[j]
            if not ((grow._dilate1(A) | grow._dilate1(B)) & box).any() and not (A & box).any() and not (B & box).any():
                continue
            occ = out != 0
            free = tb & ~occ
            # shortest path of free cells (8-connected) from A's border to B's border
            from collections import deque
            nA = grow._dilate1(A) & free
            nB = grow._dilate1(B) & free
            prev = {}
            q = deque()
            for y, x in zip(*np.nonzero(nA)):
                prev[(int(y), int(x))] = None
                q.append((int(y), int(x)))
            goal = None
            while q:
                y, x = q.popleft()
                if nB[y, x]:
                    goal = (y, x)
                    break
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        p_ = (y + dy, x + dx)
                        if 0 <= p_[0] < out.shape[0] and 0 <= p_[1] < out.shape[1] and free[p_] and p_ not in prev:
                            prev[p_] = (y, x)
                            q.append(p_)
            if goal is None:
                continue
            path = np.zeros(out.shape, bool)
            c = goal
            while c is not None:
                path[c] = True
                c = prev[c]
            others = np.zeros(out.shape, bool)
            for k, cm in enumerate(comps):
                if k not in (i, j):
                    others |= cm
            blockedo = grow._dilate1(others)
            wide = grow._dilate1(grow._dilate1(path)) & tb & ~blockedo
            for core in (wide, grow._dilate1(path) & tb & ~blockedo, path):
                for kk in (2, 3, 4, 6, 8):
                    var = core.copy()
                    for _ in range(kk):
                        var = grow._dilate1(var)
                    var &= (tb | A | B) & ~blockedo & box
                    allow = var & (tb | A | B)
                    near = core.copy()
                    for _ in range(max(1, kk - 1)):
                        near = grow._dilate1(near)
                    # the corridor becomes mountain; existing mountain away from the join stays mountain, near it the rims may be re-cut
                    r = fill_region(out, var, allow, node_limit=node_limit, prefer=out, nonzero=(core | (occ & ~near)) & var)
                    if r is None:
                        continue
                    for cm in _label_components(r != 0):   # drop loose bits the re-tiling leaves that touch no old piece
                        if not (cm & occ).any():
                            r = np.where(cm, 0, r)
                    if ((r != 0) & ~target).any() or r13.min_violations(r) or (r13.pairs(r) - taught_pairs()):
                        continue
                    if int((r != 0).sum()) < int(occ.sum()) - 4:
                        continue
                    if len(_label_components(r != 0)) >= len(comps):
                        continue
                    out = r
                    merged += 1
                    did = True
                    break
                if did:
                    break
            if did:
                break
        if not did:
            break
    return out, merged


def _build27(out: np.ndarray, target: np.ndarray, placed: list, stamps, deadline, node_limit: int, box: np.ndarray) -> tuple:
    """Round 27 (Julius's build order, inside the crop box): 1 place a fitting preset formation, 2-3 extend/bridge it into the
    existing mountain so the pieces become one range, 4 seal every hole the mountain surrounds with mountain tiles
    (15/16 checkerboard plateau), 5 repeat until nothing more fits."""
    info = dict(r27_rounds=0, r27_presets=0, r27_bridges=0, r27_holes_sealed=0, r27_holes_unsealed_cells=0, r27_pieces_added=[])
    target = target.copy()
    for _ in range(5):
        if time.time() > deadline:
            break
        before = out.copy()
        out, more = _place_subs25(out, target & box, imitate_subs(), deadline)
        info["r27_presets"] += len(more)
        info["r27_pieces_added"] += [m_["stamp"] for m_ in more]
        g2 = RULE2_GRASS if (RULE2_GRASS is not None and RULE2_GRASS.shape == out.shape) else np.zeros(out.shape, bool)
        out, nb = _bridge27(out, target | g2, box, deadline, node_limit)   # rule 2: any empty non-path grass may become mountain
        info["r27_bridges"] += nb
        target = target | ((out != 0) & g2)
        enc = (out == 0) & ~_zero_reach(out != 0)   # a hole the mountain surrounds is mountain area, mask or not
        target |= enc
        out, pi = _post24(out, target, placed, stamps, deadline, keep_bay=False)
        info["r27_holes_sealed"] += pi["enclosed_filled"]
        info["r27_rounds"] += 1
        if np.array_equal(before, out):
            break
    info["r27_holes_unsealed_cells"] = int(((out == 0) & ~_zero_reach(out != 0)).sum())
    return out, info, target


def _closing(m: np.ndarray, k: int) -> np.ndarray:
    d = m.copy()
    for _ in range(k):
        d = grow._dilate1(d)
    for _ in range(k):
        d = ~grow._dilate1(~d)
    return d


def _straight_spans28(out: np.ndarray, ok: np.ndarray, comps: list, max_len: int = 12) -> list:
    """Rule 3: straight horizontal/vertical runs of contiguous free cells between two different pieces. [(len, i, j, cells)]"""
    H, W = out.shape
    lab = np.full((H, W), -1)
    for k, c in enumerate(comps):
        lab[c] = k
    res = {}
    for y in range(H):
        for x in range(W):
            i = lab[y, x]
            if i < 0:
                continue
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                cells = []
                yy, xx = y + dy, x + dx
                while 0 <= yy < H and 0 <= xx < W and ok[yy, xx] and out[yy, xx] == 0 and len(cells) <= max_len:
                    cells.append((yy, xx))
                    yy += dy
                    xx += dx
                if cells and 0 <= yy < H and 0 <= xx < W and lab[yy, xx] >= 0 and lab[yy, xx] != i:
                    j = int(lab[yy, xx])
                    key = (min(i, j), max(i, j))
                    if key not in res or len(cells) < res[key][0]:
                        res[key] = (len(cells), key[0], key[1], cells)
    return sorted(res.values(), key=lambda r_: r_[0])


def _bridge28(out: np.ndarray, target: np.ndarray, box: np.ndarray, deadline, node_limit: int, budget: int = 40) -> tuple:
    """Rules 3 + 4 (+ rule 2 corridor fallback): merge separate pieces. A straight run of free non-path cells between two pieces becomes
    a bridge 3 wide (rule 3); a 1-2 cell gap is never a single-tile thread: the grass around the bridge point is converted so the
    segment reaches a 3-wide neck (rule 4, the smallest preset's 3x3 footprint). Re-tiled with the taught windows only."""
    out = out.copy()
    log = []
    tb = target & box
    tries = 0
    for _round in range(10):
        if time.time() > deadline or tries >= budget:
            break
        comps = _label_components(out != 0)
        ok = tb & ~(out != 0)
        spans = [(l, i, j, c, "rule3" if l > 2 else "rule4") for l, i, j, c in _straight_spans28(out, ok, comps)]
        did = False
        for glen, i, j, cells, kind in spans:
            if time.time() > deadline or tries >= budget:
                break
            A, B = comps[i], comps[j]
            line = np.zeros(out.shape, bool)
            for c in cells:
                line[c] = True
            others = np.zeros(out.shape, bool)
            for k, cm in enumerate(comps):
                if k not in (i, j):
                    others |= cm
            blockedo = grow._dilate1(others)
            occ = out != 0
            neck = grow._dilate1(line) & tb & ~blockedo   # 3-wide neck, rule 4's 3x3 cap: at most 1 cell beyond the line each side
            # v36: re-tile only the gap plus a 2-cell rim (the old 3–6 dilate re-solved both whole mountains and failed)
            cores = [(line, 2), (neck, 2)] if VERSION >= 36 else []
            cores += [(neck, 3), (neck, 4), (neck, 6), (line, 3)]
            for core, kk in cores:
                if did:
                    break
                tries += 1
                var = core.copy()
                for _ in range(kk):
                    var = grow._dilate1(var)
                var &= (tb | A | B) & ~blockedo & box
                if VERSION >= 36 and kk <= 2:
                    var &= (A | B | line | neck)
                near = core.copy()
                for _ in range(max(1, kk - 1)):
                    near = grow._dilate1(near)
                nz = (core | occ) & var if (VERSION >= 36 and kk <= 2) else (core | (occ & ~near)) & var
                r = fill_region(out, var, var & (tb | A | B), node_limit=node_limit, prefer=out, nonzero=nz)
                if r is None:
                    continue
                for cm in _label_components(r != 0):
                    if not (cm & occ).any():
                        r = np.where(cm, 0, r)
                if ((r != 0) & ~target).any() or r13.min_violations(r) or (r13.pairs(r) - taught_pairs()):
                    continue
                rc = _label_components(r != 0)
                if int((r != 0).sum()) < int(occ.sum()) - 4 or len(rc) > len(comps) or not any((c_ & A).any() and (c_ & B).any() for c_ in rc):
                    continue
                if RULE2_PATH is not None and RULE2_PATH.shape == r.shape and ((r != 0) & ~occ & RULE2_PATH).any():
                    continue
                new = (r != 0) & ~occ
                log.append(dict(kind=kind, gap=glen, y=int(cells[0][0]), x=int(cells[0][1]), new_cells=int(new.sum()), newly_on_grass=int((new & ~_ORIG_TARGET[0]).sum()) if _ORIG_TARGET[0] is not None else None))
                out = r
                did = True
                break
            if did:
                break
        if not did:
            break
    return out, log


_ORIG_TARGET = [None]


def _build28(out: np.ndarray, target: np.ndarray, placed: list, stamps, deadline, node_limit: int, box: np.ndarray, frozen: np.ndarray) -> tuple:
    """Round 28: his build order with all four rules, inside the crop box. Rule 2: any empty non-path grass may become mountain
    (the red area is closed over tabs, notches and narrow bands of such grass); 1 presets; 2 extend (grow pieces); 3/4 bridge;
    rule 1 seal every enclosed hole; repeat."""
    info = dict(r28_rounds=0, r28_presets=0, r28_bridges=[], r28_holes_sealed=0, r28_rule2_cells_added=0, r28_pieces_added=[])
    deadline = min(deadline, time.time() + 170)
    g2 = RULE2_GRASS if (RULE2_GRASS is not None and RULE2_GRASS.shape == out.shape) else np.zeros(out.shape, bool)
    path = RULE2_PATH if (RULE2_PATH is not None and RULE2_PATH.shape == out.shape) else np.zeros(out.shape, bool)
    _ORIG_TARGET[0] = target.copy()
    target = target.copy()
    ext = _closing(target | (out != 0), 2) & g2 & ~path & ~target & box   # rule 2
    target |= ext
    info["r28_rule2_cells_added"] = int(ext.sum())
    for _ in range(4):
        if time.time() > deadline:
            break
        before = out.copy()
        out, more = _place_subs25(out, target & box, imitate_subs(), deadline)                       # build order 1
        info["r28_presets"] += len(more)
        info["r28_pieces_added"] += [m_["stamp"] for m_ in more]
        out, _ = _grow_pieces26(out, (target & box) | (out != 0), frozen, min(deadline, time.time() + 40), node_limit)   # 2 extend
        reach_t = target | g2   # rules 3/4: bridges may use any free non-path grass
        out, lg = _bridge28(out, reach_t & ~path, box, deadline, node_limit)                      # 3
        info["r28_bridges"] += lg
        target = target | ((out != 0) & g2)
        enc = (out == 0) & ~_zero_reach(out != 0)                                                  # 4 / rule 1
        target |= enc
        out, pi = _post24(out, target, placed, stamps, deadline, keep_bay=False)
        info["r28_holes_sealed"] += pi["enclosed_filled"]
        info["r28_rounds"] += 1
        if np.array_equal(before, out):
            break
    info["r28_holes_unsealed_cells"] = int(((out == 0) & ~_zero_reach(out != 0)).sum())
    return out, info, target


def _stretch29(a: np.ndarray, axis: int, k: int, L: int, n: int) -> np.ndarray:
    if axis == 0:
        return np.vstack([a[:k + L]] + [a[k:k + L]] * n + [a[k + L:]])
    return np.hstack([a[:, :k + L]] + [a[:, k:k + L]] * n + [a[:, k + L:]])


def _lib29(max_n: int = 10) -> list:
    """Round 29: his formations (r25 subs + whole pieces + mirrors) plus their stretched versions: a straight middle block of rows
    (or columns) repeated n times. A stretch is kept only when every pair/window it makes is taught and no min rule breaks."""
    ok = lambda a: is_taught(a) and not (windows2(a) - window_set()) and not r13.min_violations(a)
    lib = []
    for nm, F in imitate_subs():
        rows = (F != 0).sum(1)
        vt = bool(rows[-1] <= 2 and rows[-1] < rows.max())   # pointed V tip at the bottom
        lib.append((nm, F, vt))
        for ax in (0, 1):
            for L in (1, 2):
                for k in range(F.shape[ax] - L + 1):
                    if not ok(_stretch29(F, ax, k, L, 1)):
                        continue
                    for n in range(1, max_n + 1):
                        a = _stretch29(F, ax, k, L, n)
                        if ok(a):
                            lib.append(("%s_%s%dx%d" % (nm, "rows" if ax == 0 else "cols", k, n), a, vt))
    return lib


def _corr29(field: np.ndarray, occm: np.ndarray, S: int) -> np.ndarray:
    H, W = field.shape
    o = np.zeros((S, S))
    o[:occm.shape[0], :occm.shape[1]] = occm
    c = np.fft.irfft2(np.fft.rfft2(field.astype(float), s=(S, S)) * np.conj(np.fft.rfft2(o)), s=(S, S))[:H, :W]
    return np.rint(c).astype(int)


def _walk29(out: np.ndarray, target: np.ndarray, box: np.ndarray, deadline, node_limit: int, g2: np.ndarray, path: np.ndarray) -> tuple:
    """Round 29 (Julius's hand build): find the biggest blank red pocket, seed the smallest V-tip formation there stretched along its
    straight middle rows toward the open red, merge it into the mountain it touches with the taught windows, then take the next pocket
    (the turn) and continue until nothing fits."""
    H, W = out.shape
    S = 1
    while S < H + 64:
        S *= 2
    out = out.copy()
    lib = _lib29()
    avail_base = (target | g2) & box & ~path
    log = []
    for step in range(8):
        if time.time() > deadline:
            break
        occ = out != 0
        free = avail_base & ~occ & ~grow._dilate1(occ)
        pk = sorted(_regions4(free), key=len, reverse=True)
        if not pk or len(pk[0]) < 12:
            break
        P = np.zeros((H, W), bool)
        for c in pk[0]:
            P[c] = True
        pys = [c[0] for c in pk[0]]
        allowS = avail_base & ~occ
        ring = grow._dilate1(occ) & ~occ
        cands = []
        for nm, a, vt in lib:
            m = a != 0
            n = int(m.sum())
            h, w = a.shape
            if h > H or w > W:
                continue
            fit = _corr29(allowS, m, S) == n
            fit[H - h + 1:, :] = False
            fit[:, W - w + 1:] = False
            if not fit.any():
                continue
            inP = _corr29(P, m, S)
            con = _corr29(ring, m, S)
            ys, xs = np.nonzero(fit & (inP >= 0.6 * n))
            for y, x in zip(ys, xs):
                bottom_ok = vt and (y + h - 1) >= max(pys) - 1
                cands.append((int(inP[y, x]) + 4 * min(int(con[y, x]), 6) + (8 if bottom_ok else 0), nm, int(y), int(x), int(con[y, x]), bottom_ok))
        if step == 0 and any(c_[5] for c_ in cands):   # his step 2: the first seed is a pointed V-tip formation with its tip at the pocket's south end
            cands = [c_ for c_ in cands if c_[5]]
        cands.sort(key=lambda c_: -c_[0])
        placed = False
        tried = 0
        failed = []
        attempts = []
        for sc, nm, y, x, con, vt in cands:
            if tried >= 40 or time.time() > deadline:
                break
            if failed.count((y, x)) >= 2:   # at most 2 shapes per exact spot, then move on
                continue
            tried += 1
            failed.append((y, x))
            attempts.append((nm, y, x, con, sc))
            a = dict((n_, a_) for n_, a_, _v in lib)[nm]
            m = np.zeros((H, W), bool)
            m[y:y + a.shape[0], x:x + a.shape[1]] = a != 0
            cand = out.copy()
            r13.stamp(cand, a, y, x)
            merged = False
            if con:
                zone = (m & grow._dilate1(occ)) | (occ & grow._dilate1(m))
                for kk in (2, 3, 4):
                    var = zone.copy()
                    for _ in range(kk):
                        var = grow._dilate1(var)
                    var &= (avail_base | occ | m) & box
                    keep = (m | occ) & var & ~grow._dilate1(zone)
                    r = fill_region(cand, var, var, node_limit=node_limit, prefer=cand, nonzero=keep)
                    if r is None:
                        continue
                    if r13.min_violations(r) or (r13.pairs(r) - taught_pairs()) or ((r != 0) & ~occ & ~avail_base).any():
                        continue
                    rc = _label_components(r != 0)
                    touched = [c_ for c_ in _label_components(occ) if (c_ & grow._dilate1(m)).any()]
                    if any((c_ & m).any() and all((c_ & t_).any() for t_ in touched) for c_ in rc):
                        cand, merged = r, True
                        break
                if not merged:
                    continue   # touching but not joinable: try the next placement
            elif r13.min_violations(cand) or (r13.pairs(cand) - taught_pairs()):
                continue
            ys_, xs_ = np.nonzero(m)
            log.append(dict(step=step, stamp=nm, y=y, x=x, h=int(a.shape[0]), w=int(a.shape[1]), cells=int(m.sum()), vtip=vt, contact=con, merged=merged,
                            pocket=len(pk[0]), centre=[round(float(ys_.mean()), 1), round(float(xs_.mean()), 1)], attempts_before=attempts[:-1][:8]))
            out = cand
            placed = True
            break
        if not placed:
            log.append(dict(step=step, stopped=True, pocket=len(pk[0]), candidates=len(cands), tried=tried,
                            best=[(c_[1], c_[2], c_[3], c_[4]) for c_ in cands[:3]]))
            break
    return out, log


def _build29(out: np.ndarray, target: np.ndarray, placed: list, stamps, deadline, node_limit: int, box: np.ndarray) -> tuple:
    deadline = min(deadline, time.time() + 150)
    g2 = RULE2_GRASS if (RULE2_GRASS is not None and RULE2_GRASS.shape == out.shape) else np.zeros(out.shape, bool)
    path = RULE2_PATH if (RULE2_PATH is not None and RULE2_PATH.shape == out.shape) else np.zeros(out.shape, bool)
    target = target.copy()
    ext = _closing(target | (out != 0), 2) & g2 & ~path & ~target & box   # rule 2
    target |= ext
    before = out.copy()
    out, log = _walk29(out, target, box, deadline, node_limit, g2, path)
    target |= (out != 0) & g2
    enc = (out == 0) & ~_zero_reach(out != 0)   # rule 1
    target |= enc
    out, pi = _post24(out, target, placed, stamps, deadline, keep_bay=False)
    new = (out != 0) & (before == 0)
    info = dict(r29_walk=log, r29_rule2_cells_added=int(ext.sum()), r29_holes_sealed=pi["enclosed_filled"],
                r29_holes_unsealed_cells=int(((out == 0) & ~_zero_reach(out != 0)).sum()), r29_new_cells=int(new.sum()),
                r29_new_on_grass=int((new & g2).sum()), r29_path_overwritten=int(((out != 0) & path & (before == 0)).sum()))
    return out, info, target


def _join30(out: np.ndarray, target: np.ndarray, g2: np.ndarray, path: np.ndarray, deadline, node_limit: int, jbox=(85, 100, 0, 15)) -> tuple:
    """Round 30 (Julius, dashed box on the r29 crop): the south peninsula should have continued north to connect with the original mountain.
    Inside the box only: the island above and the peninsula below are re-tiled together with the taught windows (the island's V tip and the
    peninsula's top cap are opened into one straight N/S ridge with straight 23/29 faces and a continuous 15/16 plateau, rims rejoined,
    peninsula tip kept at the south end). A corridor of cells is forced to be mountain; loose bits the solver leaves are dropped; accepted
    only if the two pieces became one, 0 untaught pairs/windows, 0 min violations, nothing new on path/outside the allowed cells."""
    H, W = out.shape
    y0, y1, x0, x1 = jbox
    box = np.zeros((H, W), bool)
    box[y0:y1, x0:x1] = True
    info = dict(r30_joined=False, r30_tries=0)
    avail = ((target | g2) & ~path) & box
    occ = out != 0
    comps = _label_components(occ)
    inbox = [c for c in comps if (c & box).any()]
    # island = the biggest piece reaching the top of the box, peninsula = the piece with the lowest cells in the box
    west = np.zeros((H, W), bool)
    west[y0:y1, x0:x0 + 10] = True   # the dashed box is the west part: pieces are judged by their cells in the west 10 columns
    isl = max((c for c in inbox if (c[y0:y0 + 3, x0:x0 + 10]).any()), key=lambda c: int((c & west).sum()), default=None)
    cand_sw = [c for c in inbox if c is not isl and (c & west).any()]
    sw = max(cand_sw, key=lambda c: int((c & west).sum()), default=None)
    if isl is None or sw is None:
        return out, info
    R_ = np.arange(H)[:, None]
    for rows in ((88, 93), (89, 92), (87, 94), (88, 92), (89, 93), (88, 94)):
        for a, b in ((2, 8), (3, 9), (1, 8), (4, 9), (3, 8), (2, 9), (3, 7), (4, 8), (2, 7), (1, 7), (0, 7)):
            for top in (85, 86):
                for bot in (98, 97, 96):
                    if time.time() > deadline:
                        return out, info
                    info["r30_tries"] += 1
                    core = np.zeros((H, W), bool)
                    core[rows[0]:rows[1] + 1, a:b + 1] = True
                    var = np.zeros((H, W), bool)
                    var[top:99, x0:x1 - 1] = True
                    prot = np.broadcast_to(occ & var & ((R_ <= top) | (R_ >= bot)), out.shape)
                    r = fill_region(out, var, var & (avail | occ), node_limit=node_limit, prefer=out, nonzero=(core | prot) & var)
                    if r is None:
                        continue
                    lab = _label_components(r != 0)
                    main = [k for k in lab if (k & isl).any() and (k & sw).any()]
                    if not main:
                        continue
                    r2 = r.copy()
                    for k in lab:
                        if k is not main[0] and not (k & (occ & ~isl & ~sw)).any():
                            r2[k] = 0
                    if ((r2 != 0) & ~avail & ~occ).any() or r13.min_violations(r2) or (r13.pairs(r2) - taught_pairs()) or (windows2(r2) - window_set()):
                        continue
                    if ((r2 != 0) & path & ~occ).any() or (out != r2)[~box].any():
                        continue
                    info.update(r30_joined=True, r30_params=dict(rows=list(rows), cols=[a, b], top=top, bot=bot), r30_cells_changed=int((r2 != out).sum()),
                                r30_cells_added=int(((r2 != 0) & ~occ).sum()), r30_cells_removed=int(((r2 == 0) & occ).sum()))
                    return r2, info
    return out, info


def _erode_rect33(S, n, s, w, e):
    H, W = S.shape
    P = np.pad(S, ((n, s), (w, e)), constant_values=False)
    I = np.ones_like(S)
    for dy in range(-n, s + 1):
        for dx in range(-w, e + 1):
            I &= P[n + dy:n + dy + H, w + dx:w + dx + W]
    return I

def _build33(out, target, box, g2, path, deadline, node_limit):
    """Rule 5 (pocket fill): an enclosed empty pocket is flat plateau, one 15/16 checkerboard (15 where y+x even), no inner rims or ridges.
    Rule 6 (join): pieces whose gap is <= 4 cells merge into one silhouette (closing r=2) over land that is not path; the merged
    interior is plateau and only the outer silhouette gets rims and corner connectors (solved from the taught windows).
    Rule 7 (east growth): the silhouette grows over the red mountain-area mask in the box that touches it (within 2 cells).
    Faces: plateau starts 2 cells in from a north edge, 5 in from a south edge, 3 in from west/east edges (his v4 rim depths)."""
    land = (target | g2) & ~path & box
    occ = (out != 0)
    S0 = occ & box
    # rule 7: grow over mask components in the box that touch the piece
    red = target & box & ~path
    near = S0.copy()
    for _ in range(2):
        near = grow._dilate1(near)
    grow7 = np.zeros_like(red)
    for c in _label_components(red):
        if (c & near).any():
            grow7 |= c
    S = S0 | grow7
    # rule 6: merge across gaps <= 4 (closing r=2), land only
    S = S | (_closing(S, 2) & land)
    # rule 5: fill enclosed pockets (not path)
    enc = ~S & ~_zero_reach(S | ~box) & box & ~path
    S = S | enc
    info = dict(r33_grow7=int((grow7 & ~S0).sum()), r33_join6=0, r33_fill5=int(enc.sum()))
    H, W = out.shape
    yy, xx = np.mgrid[0:H, 0:W]
    chk = np.where((yy + xx) % 2 == 0, 15, 16)
    keep = None
    tries = []
    info['r33_tries'] = tries
    for extra in range(0, 4):
        if time.time() > deadline:
            break
        I = _erode_rect33(S, 2 + extra, 5 + extra, 3 + extra, 3 + extra) & box
        base = out.copy()
        base[box & ~S] = 0
        base[I] = chk[I]
        ring = box & S & ~I
        # ring cells adjacent to the box edge with fixed outside neighbours are var too
        var = ring.copy()
        I4 = I.copy(); I4[1:] |= I[:-1]; I4[:-1] |= I[1:]; I4[:, 1:] |= I[:, :-1]; I4[:, :-1] |= I[:, 1:]
        rimneed = ring & I4   # the plateau interior is always closed by a rim (never plateau against empty)
        must = None
        for k in range(2):   # rule 1: empty cells the solver leaves inside the silhouette must be mountain on the retry
            if time.time() > deadline:
                break
            t0 = time.time()
            nz = rimneed if must is None else (rimneed | must)
            res = fill_region(base, var, var, node_limit=node_limit * 4, prefer=out, nonzero=nz, edge_mask=S)
            tries.append((extra, k, "none" if res is None else "solved", round(time.time() - t0, 1)))
            if res is None:
                break
            for c in _label_components(res != 0):   # a speck the solver leaves apart from the range is dropped (min size rule)
                if c.sum() < 16 and not (c & ~box).any():
                    res = res.copy(); res[c] = 0
            enc1 = (res == 0) & ~_zero_reach(res != 0) & box
            mv = r13.min_violations(res); up = r13.pairs(res) - taught_pairs()
            ok = not mv and not up
            tries.append(("check", len(mv), sorted(up)[:4], int(enc1.sum())))
            if ok:
                cur = dict(info, r33_erode_extra=extra, r33_ring=int(ring.sum()), r33_interior=int(I.sum()), r33_enclosed_left=int(enc1.sum()), r33_retry=k)
                if not enc1.any():
                    info.update(cur)
                    return res, info, S
                if keep is None or enc1.sum() < keep[0]:
                    keep = (int(enc1.sum()), res, cur)
            must = enc1 if must is None else (must | enc1)
    if keep is not None:
        info.update(keep[2])
        return keep[1], info, S
    info.update(r33_failed=True)
    return out, info, S


_W34 = None


def _build34(out, target, box, g2, path, deadline, node_limit):
    """Round 34, rule 8 (the west column keeps its south end): the growth walk and peninsula join are also run on the west part of the box
    alone (cols < 37, as in r31). Mountain that walk built and the merged outline (rules 5-7) dropped is restored (components of >= 10 cells,
    west of col 40) and only its neighbourhood (2 cells, widened up to 12 until the seam solves) is re-solved from the taught windows, so the column joins the merged range.
    Everything else, including the whole east box, stays exactly as rules 5-7 left it."""
    import os
    if os.environ.get("MAPPIE_R34_DUMP"):
        np.savez(os.environ["MAPPIE_R34_DUMP"], out=out, target=target, box=box, g2=g2, path=path, w31=(_W34 if _W34 is not None else np.zeros_like(out)))
    res, info, S = _build33(out, target, box, g2, path, deadline, node_limit)
    if VERSION >= 35 and info.get("r33_failed"):   # round 35: the one-shot outline failed (box edge clash); solve region by region instead
        res, i35, S = _build35(out, target, box, g2, path, deadline, node_limit)
        info.update(i35)
    if _W34 is None:
        return res, info, S
    H, W = res.shape
    cols = np.zeros((H, W), bool); cols[:, :40] = True
    w = _W34
    lost = (w != 0) & (res == 0) & box & cols
    lost = np.logical_or.reduce([c for c in _label_components(lost) if c.sum() >= 10] + [np.zeros_like(lost)])
    info["r34_lost_cells"] = int(lost.sum())
    if not lost.any():
        return res, info, S
    S8 = S | (w != 0)
    tries = []
    for rad in (2, 4, 6, 8, 10, 12):   # the seam re-solve grows until the body's west rim can be re-tiled around the restored column
        d = lost.copy()
        for _ in range(rad):
            d = grow._dilate1(d)
        v = d & box & cols
        base = res.copy(); base[lost] = w[lost]
        for must in (lost, None):
            t0 = time.time()
            r2 = fill_region(base, v, v & S8, node_limit=node_limit * 4, prefer=base, nonzero=must, edge_mask=S8)
            tries.append((rad, must is not None, "none" if r2 is None else "solved", round(time.time() - t0, 1)))
            if r2 is None:
                continue
            for c in _label_components(r2 != 0):
                if c.sum() < 16 and not (c & ~box).any():
                    r2 = r2.copy(); r2[c] = 0
            if r13.min_violations(r2) or (r13.pairs(r2) - taught_pairs()):
                continue
            enc1 = (r2 == 0) & ~_zero_reach(r2 != 0) & box
            info.update(r34_restored=int(((r2 != 0) & lost).sum()), r34_resolved_cells=int(v.sum()), r34_enclosed_left=int(enc1.sum()), r34_radius=rad, r34_tries=tries)
            return r2, info, S8
    info["r34_failed"] = True; info["r34_tries"] = tries
    return res, info, S


import os as _os
_R35_DEBUG = bool(_os.environ.get("MAPPIE_R35_DEBUG"))
_R35_TRY_S = 25.0   # seconds per outline attempt


def _silhouette35(out, target, box, g2, path):
    """Rules 5-7 silhouette (as in _build33) + the r35 gap from fixed mountain outside the build area."""
    land = (target | g2) & ~path & box
    S0 = (out != 0) & box
    red = target & box & ~path
    near = S0.copy()
    for _ in range(2):
        near = grow._dilate1(near)
    grow7 = np.zeros_like(red)
    for c in _label_components(red):
        if (c & near).any():
            grow7 |= c
    S = S0 | grow7
    S = S | (_closing(S, 2) & land)
    enc = ~S & ~_zero_reach(S | ~box) & box & ~path
    S = S | enc
    fx = (out != 0) & ~box
    for _ in range(2):
        fx = grow._dilate1(fx)
    S = S & ~(fx & ~S0)
    S = S0 | (S & g2)   # new mountain only on rule-2 grass (never water, lake bank, trees, POI or path)
    return S, S0


def _build35(out, target, box, g2, path, deadline, node_limit, min_cells=12):
    """Round 35: rules 5-7 + closed rim solved one mountain region (connected piece of the silhouette) at a time. A region whose outline
    cannot be solved at any interior depth is shrunk (its added cells dropped, only what was already there kept and re-solved); if that
    also fails the region falls back to the input (r31) cells. Every region's result is checked (taught pairs, min size) before it is kept."""
    S, S0 = _silhouette35(out, target, box, g2, path)
    H, W = out.shape
    yy, xx = np.mgrid[0:H, 0:W]
    chk = np.where((yy + xx) % 2 == 0, 15, 16)
    cur = out.copy()
    regions = []
    comps = sorted(_label_components(S), key=lambda c: -int(c.sum()))
    for c in comps:
        ys, xs = np.nonzero(c)
        rec = dict(rows=[int(ys.min()), int(ys.max())], cols=[int(xs.min()), int(xs.max())], cells=int(c.sum()))
        if c.sum() < min_cells or time.time() > deadline:
            rec["result"] = "kept (too small)" if c.sum() < min_cells else "kept (time)"
            regions.append(rec); continue
        done = False
        for stage, C in (("rules", c), ("shrunk", c & S0)):
            if done or not C.any():
                continue
            for extra in range(4):
                if time.time() > deadline:
                    break
                ext = C | ((cur != 0) & ~box)   # mountain that continues outside the build area is part of the shape, not its outline
                I = _erode_rect33(ext, 2 + extra, 5 + extra, 3 + extra, 3 + extra) & C
                ring = C & ~I
                base = cur.copy()
                base[c & ~C] = 0
                base[I] = chk[I]
                I4 = I.copy(); I4[1:] |= I[:-1]; I4[:-1] |= I[1:]; I4[:, 1:] |= I[:, :-1]; I4[:, :-1] |= I[:, 1:]
                need = ring & I4
                t0 = time.time()
                r = fill_region(base, ring, ring, node_limit=node_limit, prefer=cur, nonzero=need, edge_mask=ext, time_limit=min(deadline, time.time() + _R35_TRY_S))
                rec.setdefault("tries", []).append((stage, extra, int(ring.sum()), "none" if r is None else "solved", round(time.time() - t0, 1)))
                if _R35_DEBUG:
                    print("r35", rec["rows"], rec["cols"], rec["tries"][-1], flush=True)
                if r is None:
                    continue
                for q in _label_components((r != 0) & c):
                    if q.sum() < 16 and not (grow._dilate1(q) & (r != 0) & ~c).any():
                        r = r.copy(); r[q] = 0
                if r13.min_violations(r) or (r13.pairs(r) - taught_pairs()):
                    continue
                enc1 = (r == 0) & ~_zero_reach(r != 0) & c
                rec.update(result=stage, depth=extra, interior=int(I.sum()), enclosed=int(enc1.sum()))
                cur = r; done = True
                break
        if not done:
            rec["result"] = "fallback (input kept)"
        regions.append(rec)
    return cur, dict(r35_regions=regions), S


def grow_imitate(target: np.ndarray, node_limit: int = 4000, time_budget: float = 200.0, max_repair_tries: int = 200) -> dict:
    max_repair_tries = 40 if VERSION >= 24 else max_repair_tries
    """Round 23 (Julius t235u: learn from my example). Place his hand-painted pieces as exact stamps wherever the mask
    shape fits (biggest first, one empty cell between pieces); a stamp that pokes out of the mask by a few cells is trimmed and
    the trim re-solved with the taught windows. Whatever mask is left over is grown with the r21 multi-piece grower (plateau
    fill is the last choice there). Nothing is placed unless every pair is taught and no min-size rule breaks."""
    target = np.asarray(target, bool)
    H, W = target.shape
    holes_added = 0
    if VERSION >= 26:
        time_budget = max(time_budget, 235.0)
    if _os.environ.get("MAPPIE_TIME_BUDGET"):   # round 35: a loaded machine can run the box build past the wall-clock deadline; allow a longer budget (default unchanged)
        time_budget = max(time_budget, float(_os.environ["MAPPIE_TIME_BUDGET"]))
    deadline = time.time() + time_budget
    own32 = VERSION if VERSION >= 32 else None   # round 32: whole-window phases run on the v31 set (crop-only); the new windows are used only by the box build
    if own32 is not None:
        use_version(31)
    out = np.zeros((H, W), np.int64)
    frozen = np.zeros((H, W), bool)
    placed = []
    stamps = imitate_stamps()
    tries = 0
    used = set()
    cands = []
    for name, st in stamps:
        h, w = st.shape
        occm = st != 0
        n = int(occm.sum())
        for y in range(0, H - h + 1):
            for x in range(0, W - w + 1):
                inm = int((target[y:y + h, x:x + w] & occm).sum())
                if inm == n or (n - inm <= 12 and inm >= 0.9 * n):
                    oy, ox = _STAMP_ORIGIN.get(name, (0, 0))
                    cands.append((inm, n - inm, name, y, x, n, abs(y - oy) + abs(x - ox)))
    # biggest piece first; for each, the spot nearest where he painted it (the source map), then fewest trimmed cells
    cands.sort(key=lambda c: (-c[5], c[6], c[1], c[2], c[3], c[4]))
    byname = dict(stamps)
    fails = {}
    for inm, outn, name, y, x, _n, _d in cands:
        if time.time() > deadline:
            break
        base = name.replace("_mirror", "")
        if base in used:   # each of his pieces is stamped once per map (either orientation)
            continue
        st = byname[name]
        h, w = st.shape
        occ = out != 0
        blocked = occ | grow._dilate1(occ)
        if (blocked[y:y + h, x:x + w] & (st != 0)).any():
            continue
        grid = np.zeros((H, W), np.int64)
        r13.stamp(grid, st, y, x)
        if outn:
            if fails.get(name, 0) >= max_repair_tries:
                continue
            bad = (grid != 0) & ~target
            allow = target & ~blocked
            r = None
            if VERSION >= 24:
                # round 24: cut the stamp back by d cells around the poking-out part, then let the taught windows re-grow it
                # (arm ends, rim runs, corners, peaks all come from his windows); keep only a single connected piece
                for d in (0, 2, 4, 6, 8):
                    cutm = bad.copy()
                    for _ in range(d):
                        cutm = grow._dilate1(cutm)
                    g2 = np.where(cutm, 0, grid)
                    for rad in (3, 5):
                        var = cutm.copy()
                        for _ in range(rad):
                            var = grow._dilate1(var)
                        var &= (target | bad) & ~blocked
                        r = fill_region(g2, var, allow, node_limit=node_limit, prefer=grid)
                        if r is not None and _components8(r) > 1:   # drop the stray bits the re-grow leaves, keep the main piece
                            r = np.where(_label_components(r != 0)[0], r, 0)
                        if (r is not None and not ((r != 0) & ~target).any() and not r13.min_violations(r)
                                and not (r13.pairs(r) - taught_pairs()) and _components8(r) == 1 and int((r != 0).sum()) >= 0.6 * int((st != 0).sum())):
                            break
                        r = None
                    if r is not None:
                        break
            if r is None:
                for rad in (2, 4, 6, 8, 12):   # widen the re-solved band until the taught windows can close the trimmed edge
                    var = bad.copy()
                    for _ in range(rad):
                        var = grow._dilate1(var)
                    var &= (target | bad) & ~blocked
                    r = fill_region(grid, var, allow, node_limit=node_limit, prefer=grid)
                    if r is not None and not ((r != 0) & ~target).any() and not r13.min_violations(r) and not (r13.pairs(r) - taught_pairs()):
                        break
                    r = None
            if r is None:
                fails[name] = fails.get(name, 0) + 1
                continue
            grid = r
        if r13.min_violations(grid) or (r13.pairs(grid) - taught_pairs()):
            continue
        out[grid != 0] = grid[grid != 0]
        if not outn:
            frozen |= grid != 0
        used.add(base)
        placed.append(dict(stamp=name, y=int(y), x=int(x), cells=int((grid != 0).sum()), trimmed=int(outn), h=int(h), w=int(w)))
    # leftover mask: r21 multi-piece grower, outside the stamped pieces and one empty cell around them
    occ = out != 0
    rem = target & ~(occ | grow._dilate1(occ))
    if VERSION >= 24:   # round 24: no new piece inside a pocket the placed pieces' rims enclose (his empty bay)
        rem &= ~_pockets(out, 3)
    extra = None
    subs_placed = []
    exact26 = VERSION >= 26 and bool(placed) and all(q["trimmed"] == 0 for q in placed)   # his own example window: reproduced as painted
    if VERSION >= 26 and not exact26:   # round 26 (Julius): an empty area surrounded by mountain area is mountain area, mask or not
        holes = ~target & ~_zero_reach(target)
        holes_added = int(holes.sum())
        target = target | holes
    if VERSION >= 25:   # round 25: leftover mask is filled with sub-formation stamps from his example, not bare peaks
        out, subs_placed = _place_subs25(out, target, imitate_subs(), deadline)
        if VERSION >= 26 and not exact26:
            out, grown26 = _grow_pieces26(out, target, frozen, deadline, node_limit)
            out, more = _place_subs25(out, target, imitate_subs(), deadline)
            subs_placed = subs_placed + more
    elif rem.any() and time.time() < deadline:
        extra = grow_multi(rem, node_limit=node_limit, imitate=False, deadline=deadline)
        e = extra["l1"]
        out[e != 0] = e[e != 0]
    v24 = {}
    if VERSION >= 24:
        out, v24 = _post24(out, target, placed, stamps, deadline, keep_bay=VERSION < 25)
        v24['sub_stamps_placed'] = len(subs_placed)
        v24['holes_added_to_mask'] = holes_added
        if own32 is not None:
            use_version(own32)
        if VERSION >= 29 and not exact26:
            import os
            bx = os.environ.get("MAPPIE_R27_BOX")
            box = np.zeros((H, W), bool)
            if bx:
                a_, b_, c_, d_ = (int(v) for v in bx.split(","))
                box[a_:b_, c_:d_] = True
            else:
                box[:] = True
            global _W34
            _W34 = None
            if VERSION >= 34:   # round 34, rule 8: the growth walk + peninsula join also run on the west part of the box alone (cols < 37), as in r31
                b31 = box.copy(); b31[:, 37:] = False
                if b31.any():
                    g2w = RULE2_GRASS if (RULE2_GRASS is not None and RULE2_GRASS.shape == out.shape) else np.zeros(out.shape, bool)
                    pw = RULE2_PATH if (RULE2_PATH is not None and RULE2_PATH.shape == out.shape) else np.zeros(out.shape, bool)
                    ow, _iw, tw = _build29(out.copy(), target.copy(), placed, stamps, deadline, node_limit, b31)
                    if os.environ.get("MAPPIE_R30_JBOX", "") != "off":
                        ow, _ = _join30(ow, tw, g2w, pw, min(deadline, time.time() + 150), node_limit)
                    _W34 = ow
            out, i29, target = _build29(out, target, placed, stamps, deadline, node_limit, box)
            v24.update(i29)
            if VERSION >= 33:   # round 33: rules 5-7 (pocket fill, join by merged silhouette, growth over the mask) replace the r30 targeted join
                g2_ = RULE2_GRASS if (RULE2_GRASS is not None and RULE2_GRASS.shape == out.shape) else np.zeros(out.shape, bool)
                p_ = RULE2_PATH if (RULE2_PATH is not None and RULE2_PATH.shape == out.shape) else np.zeros(out.shape, bool)
                out, i33, _S33 = (_build34 if VERSION >= 34 else _build33)(out, target, box, g2_, p_, min(deadline, time.time() + 200), node_limit)
                v24.update(i33)
                if VERSION >= 35 and os.environ.get("MAPPIE_R35_FULL", "on") != "off":   # round 35: the rest of the window, region by region
                    rest = ~box
                    out, i35f, _S35 = _build35(out, target, rest, g2_, p_, time.time() + float(os.environ.get("MAPPIE_R35_SECS", "300")), node_limit)
                    v24["r35_full_regions"] = i35f["r35_regions"]
                if VERSION >= 36:   # r37 samples: 1-2 cell grass gaps still join when the silhouette solver fails; enclosed holes fill off-mask
                    out, lg36 = _bridge28(out, (target | g2_) & ~p_, box, deadline, node_limit)
                    v24["r36_bridges"] = lg36
                    enc36 = (out == 0) & ~_zero_reach(out != 0)
                    target = target | enc36
                    out, pi36 = _post24(out, target, placed, stamps, deadline, keep_bay=False)
                    v24["r36_holes_sealed"] = pi36["enclosed_filled"]
                    v24["r36_holes_left"] = pi36["enclosed_unfilled_cells"]
            elif VERSION >= 30 and os.environ.get("MAPPIE_R30_JBOX", "") != "off":   # the peninsula join is tied to his dashed box in the y230 window
                g2_ = RULE2_GRASS if (RULE2_GRASS is not None and RULE2_GRASS.shape == out.shape) else np.zeros(out.shape, bool)
                p_ = RULE2_PATH if (RULE2_PATH is not None and RULE2_PATH.shape == out.shape) else np.zeros(out.shape, bool)
                out, i30 = _join30(out, target, g2_, p_, min(deadline, time.time() + 150), node_limit)
                v24.update(i30)
                v24["r30_enclosed_empty_after"] = int(((out == 0) & ~_zero_reach(out != 0)).sum())
        elif VERSION == 28 and not exact26:
            import os
            bx = os.environ.get("MAPPIE_R27_BOX")
            box = np.zeros((H, W), bool)
            if bx:
                a_, b_, c_, d_ = (int(v) for v in bx.split(","))
                box[a_:b_, c_:d_] = True
            else:
                box[:] = True
            out, i28, target = _build28(out, target, placed, stamps, deadline, node_limit, box, frozen)
            v24.update(i28)
        elif VERSION == 27 and not exact26:
            import os
            bx = os.environ.get("MAPPIE_R27_BOX")   # optional "y0,y1,x0,x1" tile box: build-order steps run only inside it
            box = np.zeros((H, W), bool)
            if bx:
                a_, b_, c_, d_ = (int(v) for v in bx.split(","))
                box[a_:b_, c_:d_] = True
            else:
                box[:] = True
            out, i27, target = _build27(out, target, placed, stamps, deadline, node_limit, box)
            v24.update(i27)
    covered = int(((out != 0) & target).sum())
    short = _shortfalls(target, out)
    for s_ in short:
        s_["why"] = _why_stopped(target, out, s_["bbox"])
    st_ = dict(target_cells=int(target.sum()), covered=covered, hidden=int(target.sum()) - covered, **v24,
               components=_components8(out), stray=int(((out != 0) & ~target).sum()), seeds=placed,
               fallback_pieces=(extra["stats"]["seeds"] if extra else subs_placed), short_of_edge=short, timed_out=bool(time.time() > deadline))
    return dict(l1=out, formations=[], patches=[], stats=st_, dropped=[])


def _seed_component(r: np.ndarray, y: int, x: int) -> np.ndarray:
    from collections import deque
    occ = r != 0
    keep = np.zeros(occ.shape, bool)
    if not occ[y, x]:
        return occ
    q = deque([(y, x)])
    keep[y, x] = True
    H, W = occ.shape
    while q:
        a, b = q.popleft()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                p, e = a + dy, b + dx
                if 0 <= p < H and 0 <= e < W and occ[p, e] and not keep[p, e]:
                    keep[p, e] = True
                    q.append((p, e))
    return keep



def _shortfalls(target: np.ndarray, out: np.ndarray, min_cells: int = 4) -> list:
    """Connected regions of the mask that the grown mountain did not reach (>= min_cells), largest first."""
    from collections import deque
    unc = target & (out == 0)
    seen = np.zeros(unc.shape, bool)
    H, W = unc.shape
    res = []
    for y0, x0 in zip(*np.nonzero(unc)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        q = deque([(int(y0), int(x0))])
        cells = []
        while q:
            a, b = q.popleft()
            cells.append((a, b))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    p, e = a + dy, b + dx
                    if 0 <= p < H and 0 <= e < W and unc[p, e] and not seen[p, e]:
                        seen[p, e] = True
                        q.append((p, e))
        if len(cells) >= min_cells:
            ys = [c[0] for c in cells]
            xs = [c[1] for c in cells]
            res.append(dict(cells=len(cells), bbox=[min(ys), min(xs), max(ys), max(xs)]))
    return sorted(res, key=lambda d: -d["cells"])


def _why_stopped(target: np.ndarray, out: np.ndarray, bbox: list) -> str:
    """Look at the painted rim that faces an uncovered mask region, side by side (N/S/E/W). For each painted rim pair
    (two adjacent painted cells along the rim) list whether any taught 2x2 window continues it outward into the
    uncovered region with a mountain tile. If none does, that rim is closed in his pieces: extending it would need an
    untaught pairing."""
    ws = window_set()
    H, W = out.shape
    y0, x0, y1, x1 = bbox
    unc = np.zeros(out.shape, bool)
    unc[y0:y1 + 1, x0:x1 + 1] = target[y0:y1 + 1, x0:x1 + 1] & (out[y0:y1 + 1, x0:x1 + 1] == 0)

    def cont(kind, pair):
        if kind == "S":
            return {(w[2], w[3]) for w in ws if (w[0], w[1]) == pair} - {(0, 0)}
        if kind == "N":
            return {(w[0], w[1]) for w in ws if (w[2], w[3]) == pair} - {(0, 0)}
        if kind == "E":
            return {(w[1], w[3]) for w in ws if (w[0], w[2]) == pair} - {(0, 0)}
        return {(w[0], w[2]) for w in ws if (w[1], w[3]) == pair} - {(0, 0)}

    # side = where the uncovered region lies relative to the painted rim
    sides = {"S": (-1, 0), "N": (1, 0), "E": (0, -1), "W": (0, 1)}
    notes = []
    for side, (dy, dx) in sides.items():
        pairs = {}
        for y, x in zip(*np.nonzero(unc)):
            p, e = y + dy, x + dx
            if not (0 <= p < H and 0 <= e < W and out[p, e]):
                continue
            if side in ("S", "N"):
                cands = [((p, e - 1), (p, e)), ((p, e), (p, e + 1))]
            else:
                cands = [((p - 1, e), (p, e)), ((p, e), (p + 1, e))]
            for (ay, ax), (by, bx) in cands:
                if 0 <= ay < H and 0 <= ax < W and 0 <= by < H and 0 <= bx < W and out[ay, ax] and out[by, bx]:
                    pair = (int(out[ay, ax]), int(out[by, bx]))
                    pairs[pair] = pairs.get(pair, 0) + 1
        if not pairs:
            continue
        closed = sorted(pr for pr in pairs if not cont(side, pr))
        open_ = sorted(pr for pr in pairs if cont(side, pr))
        where = {"S": "uncovered region lies south of the painted rim", "N": "uncovered region lies north of the painted rim",
                 "E": "uncovered region lies east of the painted rim", "W": "uncovered region lies west of the painted rim"}[side]
        txt = where + ": rim pairs " + str(sorted(pairs))
        if closed:
            txt += "; closed (taught windows continue them only to ground): " + str(closed)
        if open_:
            txt += "; some taught outward continuation exists for: " + str(open_)
        notes.append(txt)
    return " | ".join(notes) if notes else "no painted rim directly borders this region"

def restamp(res: dict, shape) -> np.ndarray:
    g = grow.restamp(res["formations"], shape)
    for p in res["patches"]:
        for a, b, v in p["cells"]:
            g[a, b] = v
    return g


# ---------------------------------------------------------------------------------------------------------------------
# Region fill: overlapping 2x2-window model learned from his complete pieces (every 2x2 window of the output must occur in
# one of his pieces or its horizontal mirror). This is how the L/U joins, bends and notches of his join sheet are reused
# on any mask outline without inventing a pairing.

@lru_cache(maxsize=1)
def _wmodel():
    alpha, idx, _, _, _ = _tables()
    Wl = sorted(window_set_static() | {(0, 0, 0, 0)})
    if VERSION >= 33:   # round 33: the solver only uses windows whose six pairs are all taught (9 legacy windows were not)
        T = taught_pairs()
        Wl = [w for w in Wl if not ({("H", w[0], w[1]), ("H", w[2], w[3]), ("V", w[0], w[2]), ("V", w[1], w[3]), ("D", w[0], w[3]), ("A", w[1], w[2])} - T)]
    Wa = np.array([[idx[v] for v in w] for w in Wl], np.int64)
    freq = np.bincount(Wa.ravel(), minlength=len(alpha)).astype(np.float64)
    return alpha, idx, Wa, freq


def window_set_static() -> frozenset:
    return _base_windows()


_FILL = (15, 16, 37, 38)


_FILL23 = (15, 16, 37, 38)


def fill_region(l1: np.ndarray, var: np.ndarray, allow: np.ndarray, node_limit: int = 6000, prefer=None, mask=None, nonzero=None, edge_mask=None, time_limit=None):
    """Re-tile the var cells of l1 (allow = may be non-zero) so every 2x2 window is one of his. Cells outside var are fixed.
    prefer: optional grid of preferred values (default l1).
    mask: round 21 only (VERSION >= 21): the real mask; a plateau-fill tile (15/16/37/38) may not sit 4-adjacent to a cell
    outside the mask (grass outside the mountain area). Plateau against grass inside the mask stays allowed.
    Returns the new grid or None."""
    alpha, idx, Wa, freq = _wmodel()
    N = len(alpha)
    ys, xs = np.nonzero(var)
    if not len(ys):
        return l1.copy()
    y0, y1, x0, x1 = max(0, ys.min() - 2), min(l1.shape[0], ys.max() + 3), max(0, xs.min() - 2), min(l1.shape[1], xs.max() + 3)
    sub = l1[y0:y1, x0:x1]
    V = var[y0:y1, x0:x1]
    AL = allow[y0:y1, x0:x1]
    PR = (l1 if prefer is None else prefer)[y0:y1, x0:x1]
    h, w = sub.shape
    D = np.zeros((h + 2, w + 2, N), bool)
    D[:, :, idx[0]] = True                      # padding / outside = ground
    for yy in range(h):
        for xx in range(w):
            if V[yy, xx]:
                D[yy + 1, xx + 1, :] = AL[yy, xx]
                D[yy + 1, xx + 1, idx[0]] = True
            else:
                v = int(sub[yy, xx])
                D[yy + 1, xx + 1, :] = False
                if v in idx:
                    D[yy + 1, xx + 1, idx[v]] = True
                else:
                    return None
    if (VERSION == 21 and mask is not None) or edge_mask is not None:   # r33: edge_mask = silhouette; no plateau on its outer edge
        pm = np.pad(np.asarray(mask if edge_mask is None else edge_mask, bool), 1)[y0:y1 + 2, x0:x1 + 2]   # (h+2, w+2) padded like D; outside the grid = outside the mask
        inner = pm[1:-1, 1:-1]
        outn = ~(pm[:-2, 1:-1] & pm[2:, 1:-1] & pm[1:-1, :-2] & pm[1:-1, 2:]) | ~inner
        for yy in range(h):
            for xx in range(w):
                if V[yy, xx] and outn[yy, xx]:
                    for t in _FILL:
                        if t in idx:
                            D[yy + 1, xx + 1, idx[t]] = False
    if nonzero is not None:   # round 24: these cells must end up as mountain (a plateau top may not stay empty)
        for yy in range(h):
            for xx in range(w):
                if V[yy, xx] and nonzero[y0 + yy, x0 + xx]:
                    D[yy + 1, xx + 1, idx[0]] = False
    vcells = [(yy + 1, xx + 1) for yy, xx in zip(*np.nonzero(V))]
    vset = set(vcells)
    blocks = {(cy + dy, cx + dx) for cy, cx in vcells for dy in (-1, 0) for dx in (-1, 0)}

    def prop(queue):
        queue = list(queue)
        inq = set(queue)
        while queue:
            by, bx = queue.pop()
            inq.discard((by, bx))
            c = ((by, bx), (by, bx + 1), (by + 1, bx), (by + 1, bx + 1))
            m = D[c[0]][Wa[:, 0]] & D[c[1]][Wa[:, 1]] & D[c[2]][Wa[:, 2]] & D[c[3]][Wa[:, 3]]
            if not m.any():
                return False
            for i, cc in enumerate(c):
                if cc not in vset:
                    continue
                nd = np.zeros(N, bool)
                nd[Wa[m, i]] = True
                nd &= D[cc]
                if not np.array_equal(nd, D[cc]):
                    D[cc] = nd
                    for dy in (-1, 0):
                        for dx in (-1, 0):
                            b = (cc[0] + dy, cc[1] + dx)
                            if b in blocks and b not in inq:
                                inq.add(b)
                                queue.append(b)
        return True

    if not prop(blocks):
        return None
    stack = []
    nodes = 0
    while True:
        best = None
        for c in vcells:
            n = int(D[c].sum())
            if n > 1 and (best is None or n < best[0]):
                best = (n, c)
        if best is None:
            break
        c = best[1]
        opts = list(np.nonzero(D[c])[0])
        p = idx.get(int(PR[c[0] - 1, c[1] - 1]))
        if VERSION >= 23:  # round 23: plateau fill is the last choice (his edit: 18% plateau, the rest rim/body tiles)
            opts.sort(key=lambda i: (i != p, alpha[i] == 0, alpha[i] in _FILL23, -freq[i], i))
        else:
            opts.sort(key=lambda i: (i != p, alpha[i] == 0, -freq[i], i))
        placed = False
        while opts and not placed:
            nodes += 1
            if nodes > node_limit or (time_limit is not None and time.time() > time_limit):
                return None
            v = opts.pop(0)
            snap = D.copy()
            D[c] = False
            D[c][v] = True
            if prop([(c[0] + dy, c[1] + dx) for dy in (-1, 0) for dx in (-1, 0)]):
                stack.append((snap, c, opts))
                placed = True
            else:
                D[...] = snap
        while not placed:
            if not stack:
                return None
            snap, c, opts = stack.pop()
            D[...] = snap
            while opts and not placed:
                nodes += 1
                if nodes > node_limit or (time_limit is not None and time.time() > time_limit):
                    return None
                v = opts.pop(0)
                snap2 = D.copy()
                D[c] = False
                D[c][v] = True
                if prop([(c[0] + dy, c[1] + dx) for dy in (-1, 0) for dx in (-1, 0)]):
                    stack.append((snap2, c, opts))
                    placed = True
                else:
                    D[...] = snap2
    out = l1.copy()
    for cy, cx in vcells:
        out[y0 + cy - 1, x0 + cx - 1] = alpha[int(np.nonzero(D[cy, cx])[0][0])]
    return out


def small_map(cat, size=(280, 196)):
    """Round-14 small map, plus a fourth row: his assembled L/U join formation and three test masks (L, U, T) grown with
    joins. Returns (ground, l1, placed)."""
    ground0, l10, placed = r13.small_map(cat)
    W, H = size
    l1 = np.zeros((H, W), np.int64)
    l1[:l10.shape[0], :l10.shape[1]] = l10
    ground = np.full((H, W), 102, np.int64)
    y = max(p[1] + p[3] for p in placed) + 10
    x = 8
    clover = templates()["join_clover"]
    r13.stamp(l1, clover, y, x)
    placed = list(placed) + [("join_clover", y, x) + clover.shape]
    x += clover.shape[1] + 8
    if "cross_24x20" in templates():  # round 16: his N-S / W-E cross
        cr = templates()["cross_24x20"]
        r13.stamp(l1, cr, y, x)
        placed.append(("cross_24x20", y, x) + cr.shape)
        x += cr.shape[1] + 8
    if "compact_join" in templates():  # round 17: the completed compact 4-lobe join (18 holes = plateau)
        cj = templates()["compact_join"]
        r13.stamp(l1, cj, y, x)
        placed.append(("compact_join", y, x) + cj.shape)
        x += cj.shape[1] + 8
    masks = {}
    m = np.zeros((40, 40), bool); m[2:38, 2:16] = True; m[24:38, 2:38] = True; masks["test_L"] = m
    m = np.zeros((40, 44), bool); m[2:38, 2:16] = True; m[2:38, 28:42] = True; m[24:38, 2:42] = True; masks["test_U"] = m
    m = np.zeros((40, 44), bool); m[2:16, 2:42] = True; m[2:38, 15:29] = True; masks["test_T"] = m
    for name, m in masks.items():
        res = grow_mask(m)
        h, w = m.shape
        if x + w > W - 2:
            break
        win = l1[y:y + h, x:x + w]
        win[res["l1"] != 0] = res["l1"][res["l1"] != 0]
        placed.append((name, y, x, h, w))
        x += w + 6
    if "cross_to_rect_56x56" in templates():  # round 18: his cross with all 4 arms joined to a rect (as drawn + mirror), row 5
        y += 41 + 8
        x = 8
        for nm in ("cross_to_rect_56x56", "cross_to_rect_56x56_mirror"):
            c = templates()[nm]
            r13.stamp(l1, c, y, x)
            placed.append((nm, y, x) + c.shape)
            x += c.shape[1] + 8
    return ground, l1, placed
