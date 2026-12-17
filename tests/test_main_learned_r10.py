import hashlib
import json
from pathlib import Path

import numpy as np

from tilemap_generator import main_parts as mp
from tilemap_generator import main_range as mr
from tilemap_generator import main_topo as mt

JSON = Path(mp.__file__).with_name("main_learned_r10_fix.json")


def _h(a):
    return hashlib.md5(np.asarray(a).tobytes()).hexdigest()[:10]


def test_r10_json_is_load_only_and_wired():
    d = json.loads(JSON.read_text())
    assert d["auto_placement"] is False
    cat = mp.build_catalog()
    assert len(cat.l1_patches_r10) == 1
    assert len(cat.learned_pairs_r10["l1"]) == 28


def test_r10_patch_replays_his_straight_back_wall():
    cat = mp.build_catalog()
    q = cat.l1_patches_r10[0]
    h, w = q["ctx"].shape
    l1 = np.pad(q["ctx"], 3)  # ctx is walkable-normalised: 15 stands for 15/16/101
    n = mp.apply_l1_patches(l1, cat.l1_patches_r10, cat.walkable_l1)
    assert n == 1
    win = l1[3:3 + h, 3:3 + w]
    chg = q["chg"]
    assert np.array_equal(win[chg], q["fixed"][chg])
    assert (win[chg] == 0).sum() == 24 and (win[chg] != 0).sum() == 50
    # idempotent: the fixed state is no longer the pre-fix context
    assert mp.apply_l1_patches(l1, cat.l1_patches_r10, cat.walkable_l1) == 0


def test_r10_learned_pairs_appear_in_the_fix_and_are_untyped_new():
    cat = mp.build_catalog()
    d = json.loads(JSON.read_text())
    q = d["l1_patches"][0]
    fixed = np.array(q["ctx"])
    chg = np.array(q["fixed"]) >= 0
    fixed[chg] = np.array(q["fixed"])[chg]
    g = np.pad(fixed, 1)
    seen = set()
    for k, (dy, dx) in {"H": (0, 1), "V": (1, 0), "D": (1, 1), "A": (1, -1)}.items():
        for y in range(g.shape[0]):
            for x in range(g.shape[1]):
                y2, x2 = y + dy, x + dx
                if 0 <= y2 < g.shape[0] and 0 <= x2 < g.shape[1] and (g[y, x] or g[y2, x2]):
                    seen.add((k, int(g[y, x]), int(g[y2, x2])))
    walk = {15, 16, 101}
    for p in cat.learned_pairs_r10["l1"]:
        k, a, b = p
        assert p in seen or (a in walk or b in walk)  # plateau cells in the window are phase-normalised
    assert d["learned_pairs"]["by_type"] == {"H": 10, "V": 0, "D": 9, "A": 9}


def test_old_seeds_unchanged():
    cat = mp.build_catalog()
    g5, g7 = mp.generate(cat, 5000), mp.generate(cat, 7002)
    assert (_h(g5["l1"]), _h(g5["l2"]), _h(g7["l1"]), _h(g7["l2"])) == (
        "e5fdbc91e5", "fa4462a48c", "c5525b8bad", "3cff27e622")


def test_range_seed1003_bay_matches_julius_fix():
    cat = mp.build_catalog()
    r = mr.fill_range(cat, mt.generate_range_topo(1003, (700, 700)), 1003)
    rows = json.loads(JSON.read_text())["l1_patches"][0]["face_rows"]
    assert r["l1"][307:312, 346:356].tolist() == rows
    assert (r["l1"][312:315, 346:356] == 0).sum() == 30  # leftover V cells cleared
