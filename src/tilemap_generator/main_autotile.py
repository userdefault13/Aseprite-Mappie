"""Role autotiler for Julius's 2026-11-30 main tileset.

Learns only from stored tile indices in ``julius_main_tileset_2026-11-30.aseprite``.
Layer 1 (tileset 0) is the plateau; Layer 2 (tileset 1) is the cap that sits on it.
Each painted component is its own footprint. A cell's role key is the 8-direction
distance to the footprint edge. Rules map role -> tile counts (and parity).
Deep interior (all cardinal distances at cap) may use the painted fill tiles
(L1 15/16, L2 peak fill) even when the example mounds were small. Any other
unseen role is red: we do not invent a tile.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from tilemap_generator.ase_tilemap import AseFile, read

REF_NAME = "julius_main_tileset_2026-11-30.aseprite"
DIRS8 = (
    (-1, 0, "N"), (1, 0, "S"), (0, 1, "E"), (0, -1, "W"),
    (-1, 1, "NE"), (-1, -1, "NW"), (1, 1, "SE"), (1, -1, "SW"),
)
# N,S,E,W,NE,NW,SE,SW — sized to his painted bands (shallow L1, deeper L2 south).
DEFAULT_CAPS = {
    "l1": (4, 6, 6, 6, 3, 3, 3, 3),
    "l2": (4, 10, 8, 8, 3, 3, 3, 3),
}
LAYER_INFO = {
    "l1": {"layer": "Layer 1", "tileset_id": 0, "rules": "main_l1_rules.json"},
    "l2": {"layer": "Layer 2", "tileset_id": 1, "rules": "main_l2_rules.json"},
}
# 4-neighbour empty mask bits: N=1 S=2 E=4 W=8
NBIT, SBIT, EBIT, WBIT = 1, 2, 4, 8
CARDINAL = {NBIT: "rim_n", SBIT: "rim_s", EBIT: "rim_e", WBIT: "rim_w"}
CORNER = {
    NBIT | EBIT: "corner_ne",
    NBIT | WBIT: "corner_nw",
    SBIT | EBIT: "corner_se",
    SBIT | WBIT: "corner_sw",
}


def _root(root=None) -> Path:
    if root is not None:
        return Path(root)
    return Path(__file__).resolve().parents[2]


def ref_path(root=None) -> Path:
    return _root(root) / "assets" / "reference" / REF_NAME


def rules_path(level: str, root=None) -> Path:
    return _root(root) / "assets" / "reference" / LAYER_INFO[level]["rules"]


def load_ase(root=None) -> AseFile:
    return read(ref_path(root))


def fill_holes(m: np.ndarray) -> np.ndarray:
    h, w = m.shape
    outside = np.zeros_like(m, dtype=bool)
    st = [(y, x) for y in range(h) for x in (0, w - 1) if not m[y, x]]
    st += [(y, x) for x in range(w) for y in (0, h - 1) if not m[y, x]]
    for y, x in st:
        outside[y, x] = True
    while st:
        y, x = st.pop()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not m[ny, nx] and not outside[ny, nx]:
                outside[ny, nx] = True
                st.append((ny, nx))
    return ~outside


def dist_keys(F: np.ndarray, cap: int) -> np.ndarray:
    """(H, W, 8) steps (1..cap) from each filled cell to the first empty cell."""
    F = np.asarray(F, dtype=bool)
    H, W = F.shape
    out = np.full((H, W, 8), cap, np.int8)
    for k, (dy, dx, _n) in enumerate(DIRS8):
        cur = F.copy()
        for step in range(1, cap):
            sh = np.zeros_like(F)
            ys0, ys1 = max(0, -dy * step), H - max(0, dy * step)
            xs0, xs1 = max(0, -dx * step), W - max(0, dx * step)
            if ys1 > ys0 and xs1 > xs0:
                sh[ys0:ys1, xs0:xs1] = F[ys0 + dy * step: ys1 + dy * step, xs0 + dx * step: xs1 + dx * step]
            hit = cur & ~sh
            out[..., k][hit] = step
            cur = cur & sh
    return out


def _k(d: np.ndarray, caps, level: int) -> str:
    if level == 0:
        return ",".join(str(int(min(v, c))) for v, c in zip(d, caps))
    return ",".join(str(int(min(v, c))) for v, c in zip(d[:4], caps[:4]))


def role_name(d, caps) -> str:
    caps = tuple(int(c) for c in caps)
    d = [min(int(v), c) for v, c in zip(d, caps)]
    near_cut = 4
    n, s, e, w = (int(v) for v in d[:4])
    ne, nw, se, sw = (int(v) for v in d[4:])
    near = [nm for nm, v in zip("NSEW", (n, s, e, w)) if v < near_cut]
    if not near:
        diag = [nm for nm, v in zip(("NE", "NW", "SE", "SW"), (ne, nw, se, sw)) if v < min(near_cut, 3)]
        return "inner corner " + diag[0] if diag else "interior"
    if len(near) == 1:
        f = near[0]
        depth = {"N": n, "S": s, "E": e, "W": w}[f]
        return {"N": "north rim", "S": "south face", "E": "east side", "W": "west side"}[f] + " d{}".format(depth)
    if len(near) == 2 and set(near) in ({"N", "E"}, {"N", "W"}, {"S", "E"}, {"S", "W"}):
        return "outer corner " + "".join(sorted(near, key="NSEW".index))
    return "thin " + "".join(near)


def components(ids: np.ndarray) -> List[np.ndarray]:
    """4-connected painted islands, each cropped with only that island's ids."""
    H, W = ids.shape
    seen = np.zeros((H, W), dtype=bool)
    out: List[np.ndarray] = []
    for r in range(H):
        for c in range(W):
            if ids[r, c] == 0 or seen[r, c]:
                continue
            stack = [(r, c)]
            cells = []
            seen[r, c] = True
            while stack:
                y, x = stack.pop()
                cells.append((y, x))
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < H and 0 <= nx < W and not seen[ny, nx] and ids[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
            ys = [p[0] for p in cells]
            xs = [p[1] for p in cells]
            y0, y1, x0, x1 = min(ys), max(ys), min(xs), max(xs)
            g = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.int64)
            for y, x in cells:
                g[y - y0, x - x0] = ids[y, x]
            out.append(g)
    return out


def _rim_mask(occ: np.ndarray, y: int, x: int) -> int:
    h, w = occ.shape
    m = 0
    if y == 0 or not occ[y - 1, x]:
        m |= NBIT
    if y == h - 1 or not occ[y + 1, x]:
        m |= SBIT
    if x == w - 1 or not occ[y, x + 1]:
        m |= EBIT
    if x == 0 or not occ[y, x - 1]:
        m |= WBIT
    return m


def _class_of(mask: int) -> Optional[str]:
    if mask in CARDINAL:
        return CARDINAL[mask]
    if mask in CORNER:
        return CORNER[mask]
    if mask:
        return "rare_{}".format(mask)
    return None


def _trace_contours(occ: np.ndarray) -> List[List[Tuple[int, int, int]]]:
    rims = {}
    ys, xs = np.where(occ)
    for y, x in zip(ys.tolist(), xs.tolist()):
        m = _rim_mask(occ, y, x)
        if m:
            rims[(y, x)] = m
    seen = set()
    traces = []
    dirs = ((0, 1), (1, 0), (0, -1), (-1, 0))
    for sy, sx in sorted(rims):
        if (sy, sx) in seen:
            continue
        trace = []
        y, x, di = sy, sx, 0
        for _ in range(len(rims) + 2):
            if (y, x) in seen and trace:
                break
            seen.add((y, x))
            trace.append((y, x, rims[(y, x)]))
            found = False
            for k in (1, 0, 3, 2):
                ndi = (di + k) % 4
                dy, dx = dirs[ndi]
                ny, nx = y + dy, x + dx
                if (ny, nx) in rims and (ny, nx) not in seen:
                    y, x, di = ny, nx, ndi
                    found = True
                    break
            if not found:
                for k in range(4):
                    dy, dx = dirs[k]
                    ny, nx = y + dy, x + dx
                    if (ny, nx) in rims and (ny, nx) not in seen:
                        y, x, di = ny, nx, k
                        found = True
                        break
            if not found:
                break
        if len(trace) >= 2:
            traces.append(trace)
    return traces


def measure_runs(grid: np.ndarray) -> Dict[str, List[int]]:
    occ = np.asarray(grid) != 0
    if int(occ.sum()) < 4:
        return {}
    found: Dict[str, List[int]] = defaultdict(list)
    for trace in _trace_contours(occ):
        classes = [_class_of(m) for _, _, m in trace]
        i = 0
        while i < len(classes):
            c = classes[i]
            j = i + 1
            while j < len(classes) and classes[j] == c:
                j += 1
            if c:
                found[c].append(j - i)
            i = j
        turn_idx = []
        for k, c in enumerate(classes):
            if c is None:
                continue
            if c.startswith("corner") or c.startswith("rare"):
                turn_idx.append(k)
            elif c.startswith("rim"):
                prev = classes[k - 1] if k else classes[-1]
                if prev != c:
                    turn_idx.append(k)
        if len(turn_idx) >= 2:
            closed = abs(trace[0][0] - trace[-1][0]) + abs(trace[0][1] - trace[-1][1]) <= 2
            pts = turn_idx + ([turn_idx[0] + len(classes)] if closed else [])
            for a, b in zip(pts, pts[1:]):
                d = b - a
                if d > 0:
                    found["turn_spacing"].append(d)
    return dict(found)


def aggregate_run_rules(per: List[Dict[str, List[int]]]) -> Dict[str, dict]:
    bags: Dict[str, List[int]] = defaultdict(list)
    for d in per:
        for k, vs in d.items():
            bags[k].extend(int(v) for v in vs if int(v) > 0)
    rules = {}
    for k, vs in sorted(bags.items()):
        hist = Counter(vs)
        rules[k] = {
            "min": int(min(vs)),
            "max": int(max(vs)),
            "n": len(vs),
            "hist": {str(i): hist[i] for i in sorted(hist)},
        }
    return rules


def validate_runs(grid: np.ndarray, rules: Dict[str, dict]) -> List[str]:
    viol = []
    for cls, vs in measure_runs(grid).items():
        rule = rules.get(cls)
        if not rule:
            continue
        lo, hi = int(rule["min"]), int(rule["max"])
        for v in vs:
            if v < lo or v > hi:
                viol.append("{} length {} outside {}-{}".format(cls, v, lo, hi))
    return viol


def _interior_pair(counter: Counter) -> List[int]:
    """Most common non-zero interior tiles (prefer a parity pair)."""
    items = [(t, c) for t, c in counter.items() if t]
    items.sort(key=lambda a: (-a[1], a[0]))
    return [t for t, _ in items[:4]] or [0]


def learn(level: str, root=None, ase: Optional[AseFile] = None) -> dict:
    info = LAYER_INFO[level]
    ase = ase or load_ase(root)
    cel, _lay, ts = ase.tilemap(info["layer"])
    caps = DEFAULT_CAPS[level]
    cap = int(max(caps))
    comps = components(cel.ids)
    exact: Dict[str, Counter] = defaultdict(Counter)
    cardinal: Dict[str, Counter] = defaultdict(Counter)
    exact_par: Dict[str, Counter] = defaultdict(Counter)
    cardinal_par: Dict[str, Counter] = defaultdict(Counter)
    roles = Counter()
    role_tiles: Dict[str, Counter] = defaultdict(Counter)
    role_par: Dict[str, Counter] = defaultdict(Counter)
    interiors = Counter()
    run_views = []
    unused = set(range(1, ts.tiles.shape[0]))
    used = {int(i) for i in np.unique(cel.ids) if i}
    unused -= used
    empty_art = {i for i in range(ts.tiles.shape[0]) if int(ts.tiles[i, :, :, 3].max()) == 0}
    unused -= empty_art
    painted_total = 0
    for g in comps:
        painted = g != 0
        painted_total += int(painted.sum())
        F = fill_holes(painted)
        D = dist_keys(F, cap)
        # learn tiles from painted cells only (holes in demos are not open-top caps)
        ys, xs = np.where(painted)
        for y, x in zip(ys.tolist(), xs.tolist()):
            d = D[y, x]
            t = int(g[y, x])
            rn = role_name(d, caps)
            roles[rn] += 1
            if rn == "interior":
                interiors[t] += 1
            role_tiles[rn][t] += 1
            role_par["{}|{}{}".format(rn, x % 2, y % 2)][t] += 1
            for lv, table, ptable in (
                (0, exact, exact_par),
                (1, cardinal, cardinal_par),
            ):
                key = _k(d, caps, lv)
                table[key][t] += 1
                ptable["{}|{}{}".format(key, x % 2, y % 2)][t] += 1
        if int(painted.sum()) >= 30 and min(g.shape) >= 6:
            # skip 2-wide fill strips; run limits come from mound-like pieces
            mw = 10**9
            for arr in (painted, painted.T):
                for row in arr:
                    if not row.any():
                        continue
                    n = 0
                    for v in list(row) + [False]:
                        if v:
                            n += 1
                        elif n:
                            mw = min(mw, n)
                            n = 0
            if mw >= 3:
                run_views.append(measure_runs(g))
    fill = _interior_pair(interiors)
    # L1's sandy fill (15/16) is painted as its own patch, often classified "thin";
    # if we saw almost no interior tiles, use the most common 2-tile repeating fill.
    if level == "l1" and (not fill or interiors.most_common(1)[0][1] < 4):
        fill = [15, 16]
    if level == "l2" and not fill:
        fill = [152]
    doc = {
        "source": REF_NAME,
        "layer": info["layer"],
        "tileset_id": info["tileset_id"],
        "ntiles": int(ts.tiles.shape[0]),
        "note": "role key = steps to footprint edge N,S,E,W,NE,NW,SE,SW (capped). learned from painted cells only.",
        "cap": cap,
        "caps_exact": list(caps),
        "caps_cardinal": list(caps[:4]),
        "painted_cells": painted_total,
        "components": len(comps),
        "used_tiles": sorted(used),
        "unused_nonempty_tiles": sorted(unused),
        "roles_painted": dict(roles.most_common()),
        "roles": {k: dict(v) for k, v in role_tiles.items()},
        "roles_par": {k: dict(v) for k, v in role_par.items()},
        "interior_tiles": fill,
        "interior_hist": {str(k): int(v) for k, v in interiors.most_common()},
        "run_rules": aggregate_run_rules(run_views),
        "exact": {k: dict(v) for k, v in exact.items()},
        "cardinal": {k: dict(v) for k, v in cardinal.items()},
        "exact_par": {k: dict(v) for k, v in exact_par.items()},
        "cardinal_par": {k: dict(v) for k, v in cardinal_par.items()},
    }
    rules_path(level, root).write_text(json.dumps(doc, indent=1, sort_keys=True))
    return doc


def load_rules(level: str, root=None, ase: Optional[AseFile] = None) -> dict:
    p = rules_path(level, root)
    return json.loads(p.read_text()) if p.is_file() else learn(level, root, ase)


def _pick(counter: dict) -> int:
    items = sorted(((int(t), int(c)) for t, c in counter.items() if int(t) != 0), key=lambda a: (-a[1], a[0]))
    if not items:
        items = sorted(((int(t), int(c)) for t, c in counter.items()), key=lambda a: (-a[1], a[0]))
    return items[0][0] if items else 0


def autotile(mask: np.ndarray, rules: dict) -> Tuple[np.ndarray, Dict[str, int], List[Tuple[int, int, str]]]:
    """Deterministic tiles for a footprint. Unseen non-interior roles are red (tile 0 + gap)."""
    F = np.asarray(mask, dtype=bool)
    caps = tuple(rules["caps_exact"])
    cap = int(rules["cap"])
    fill = [int(t) for t in rules.get("interior_tiles") or [0]]
    D = dist_keys(F, cap)
    tiles = np.zeros(F.shape, np.int32)
    stats: Counter = Counter()
    gaps: List[Tuple[int, int, str]] = []
    ys, xs = np.where(F)
    for y, x in zip(ys.tolist(), xs.tolist()):
        d = D[y, x]
        par = "|{}{}".format(x % 2, y % 2)
        t = None
        how = None
        for name, table, key in (
            ("exact+parity", rules["exact_par"], _k(d, caps, 0) + par),
            ("exact", rules["exact"], _k(d, caps, 0)),
            ("cardinal+parity", rules["cardinal_par"], _k(d, caps, 1) + par),
            ("cardinal", rules["cardinal"], _k(d, caps, 1)),
        ):
            if key in table:
                t = _pick(table[key])
                how = name
                break
        rn = role_name(d, caps)
        if t is None and rn == "interior" and fill:
            t = fill[(x + y) % len(fill)]
            how = "interior-fill"
        if t is None and "roles_par" in rules:
            rk = "{}|{}{}".format(rn, x % 2, y % 2)
            if rk in rules["roles_par"]:
                t = _pick(rules["roles_par"][rk])
                how = "role+parity"
        if t is None and "roles" in rules and rn in rules["roles"]:
            t = _pick(rules["roles"][rn])
            how = "role"
        if t is None or t == 0:
            stats["red"] += 1
            gaps.append((x, y, rn))
            tiles[y, x] = 0
        else:
            stats[how] += 1
            tiles[y, x] = t
    return tiles, dict(stats), gaps


def coverage_report(rules: dict, ase: AseFile, level: str) -> dict:
    """Re-autotile each painted component and measure painted-cell agreement + red."""
    info = LAYER_INFO[level]
    cel, _lay, _ts = ase.tilemap(info["layer"])
    comps = components(cel.ids)
    painted = 0
    match = 0
    red = 0
    per = []
    for i, g in enumerate(comps):
        m = g != 0
        tiles, stats, gaps = autotile(m, rules)
        n = int(m.sum())
        ok = int(((tiles == g) & m).sum())
        r = int(stats.get("red", 0))
        painted += n
        match += ok
        red += r
        if n >= 16:
            per.append({"i": i, "n": n, "match": ok, "red": r, "agree": round(ok / n, 3) if n else 0})
    return {
        "level": level,
        "painted": painted,
        "match": match,
        "agree": round(match / painted, 4) if painted else 0,
        "red": red,
        "red_frac": round(red / painted, 4) if painted else 0,
        "exact_keys": len(rules["exact"]),
        "roles": rules["roles_painted"],
        "unused_tiles": rules["unused_nonempty_tiles"],
        "interior_tiles": rules["interior_tiles"],
        "run_rules": rules["run_rules"],
        "big_components": per,
    }
