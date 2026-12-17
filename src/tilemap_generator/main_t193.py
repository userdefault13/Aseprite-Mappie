"""Round 12: replay Julius's t193 hand edit of the seed-1057 forest + lake range map.

What it carries (load only, auto_placement stays false):
  * exact-context patches: where the generated ids (walkable ids normalised) equal the window he edited,
    his ids are copied into the cells he changed. Nothing is invented; every id is one he placed.
  * the pairs his edits placed, so the legality check treats them as taught.
The L2 block lift (U blocks / caps clear of the L1 south face) is a generalised rule in main_range.south_clear.
Region 3 (the NW bevel Julius moved, plus the 12 plateau cells he forgot to fill and the leftover stubs) is an exact pinned patch like the others.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np

JSON_NAME = "main_learned_r12_t193.json"
WALK = (15, 16, 101)


@lru_cache(maxsize=1)
def load_t193() -> dict:
    d = json.loads(Path(__file__).with_name(JSON_NAME).read_text())
    if d.get("auto_placement"):
        raise ValueError(JSON_NAME + ": auto_placement must be false (load only)")
    patches = {}
    for layer, lst in d["patches"].items():
        ps = []
        for q in lst:
            fx = np.array(q["fixed"], dtype=np.int64)
            ps.append(dict(id=q["id"], y=int(q["y"]), x=int(q["x"]), ctx=np.array(q["ctx"], dtype=np.int64), fixed=fx, chg=fx >= 0, n=int((fx >= 0).sum())))
        patches[layer] = ps
    return dict(patches=patches, pairs={k: {tuple(p) for p in v} for k, v in d["learned_pairs"].items()},
                not_learned=d.get("not_learned", []))


def _replay(g: np.ndarray, patches: list, walk) -> list:
    """Each patch is pinned to the absolute window he edited (y, x) and applied only if every id there still equals
    the stored context (walkable ids normalised). A periodic wall elsewhere never triggers it."""
    norm = g.copy()
    norm[np.isin(norm, walk)] = walk[0]
    H, W = g.shape
    done = []
    for q in patches:
        h, w = q["ctx"].shape
        y, x = q["y"], q["x"]
        if y < 0 or x < 0 or y + h > H or x + w > W or not (norm[y:y + h, x:x + w] == q["ctx"]).all():
            continue
        for dy, dx in zip(*np.where(q["chg"])):
            v = int(q["fixed"][dy, dx])
            g[y + dy, x + dx] = v  # verbatim: the patch is pinned, so the 3-wide phase is his
        done.append(dict(id=q["id"], y=y, x=x, cells=q["n"]))
    return done


def apply_t193(l1: np.ndarray, l2: np.ndarray, walk1=WALK, walk2=WALK) -> dict:
    d = load_t193()
    return dict(L1=_replay(l1, d["patches"]["L1"], tuple(walk1)), L2=_replay(l2, d["patches"]["L2"], tuple(walk2)))
