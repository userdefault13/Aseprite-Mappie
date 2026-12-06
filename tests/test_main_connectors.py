import json
from pathlib import Path

import numpy as np

from tilemap_generator import main_connectors as mc
from tilemap_generator import main_parts as mp
from tilemap_generator import main_range as mr
from tilemap_generator import main_topo as mt

CFG = mc.load_config()
S = CFG["south"]
COLS = S["columns"]


def _bay(width, left=None, right=None, y0=20, x0=10):
    """Synthetic ridge bay: joint columns of the taught context plus garbage where the V sits."""
    y1 = y0 + 16
    x1 = x0 + width + 2
    top = y1 - 8
    l1 = np.zeros((40, 60), np.int64)
    l1[top - 2:top, x0 - 1:x1 + 1] = 15
    l1[top:top + 6, x0] = left or S["left_joint"]
    l1[top:top + 6, x1 - 1] = right or S["right_joints"][0]
    l1[top:y1, x0 + 1:x1 - 1] = 37
    ridges = [dict(a=0, b=1, boxes=[[y0, x0, y1, x1]])]
    return l1, ridges, (y0, x0, y1, x1, top)


def test_connectors_json_is_load_only_and_legal():
    d = json.loads(Path(mc.__file__).with_name(mc.CONNECTORS).read_text())
    assert d["auto_placement"] is False
    legal = CFG["legal"]
    for a, bs in S["edges"].items():
        for b in bs:
            A, B = COLS[a], COLS[b]
            for i in range(5):
                assert (A[i], B[i]) in legal["H"]
                if i < 4:
                    assert (A[i], B[i + 1]) in legal["D"] and (B[i], A[i + 1]) in legal["A"]


def test_face_path_is_julius_cycle_for_2_plus_4k_and_legal_for_every_width():
    assert "".join(p[1] for p in mc.face_path(CFG, 10)) == "1234123412"  # his A B C D A B C D A B
    for w in range(2, 60):
        p = mc.face_path(CFG, w)
        assert p is not None and len(p) == w and p[0] == "N1" and p[-1] == "N2"
        assert all(b in S["edges"][a] for a, b in zip(p, p[1:]))
        for i in range(len(p) - 2):
            assert not (p[i] == p[i + 1] == p[i + 2])  # doubled column is two wide at most
        if w % 4 == 2:
            assert "".join(x[1] for x in p) == ("1234" * 20)[:w - 1] + "2" if w > 2 else True


def test_south_bay_rebuilt_for_several_widths():
    for w in (6, 10, 14, 18, 12, 20, 22):
        l1, ridges, (y0, x0, y1, x1, top) = _bay(w)
        rep = mc.apply_south_bays(l1, ridges)
        assert len(rep["done"]) == 1 and not rep["gaps"], (w, rep)
        path = mc.face_path(CFG, w)
        for i, nm in enumerate(path):
            assert list(l1[top:top + 5, x0 + 1 + i]) == list(COLS[nm])
            assert not l1[top + 5:y1, x0 + 1 + i].any()  # V remainder erased
        assert list(l1[top:top + 6, x0]) == S["left_joint"]  # joints untouched
        assert l1[top, x1 - 1] == 15


def test_south_bay_variant_right_joint_closes_on_n4():
    # round 10d (Julius's ridge 0-1 face): the 37 36 52 joint pairs with column N4, never N2
    l1, ridges, (y0, x0, y1, x1, top) = _bay(10, right=S["right_joints"][1])
    before = l1.copy()
    rep = mc.apply_south_bays(l1, ridges)
    assert rep["done"] and rep["done"][0]["path"].endswith("4")
    assert list(l1[top:top + 5, x1 - 2]) == COLS["N4"]
    assert not mc._unseen_at_changes(before, l1, mc.load_north()["legal"])


def test_south_bay_unknown_joint_or_jog_is_logged_not_forced():
    l1, ridges, _ = _bay(10, left=[1, 2, 3, 4, 5, 6])
    before = l1.copy()
    rep = mc.apply_south_bays(l1, ridges)
    assert not rep["done"] and "joint" in rep["gaps"][0]["reason"] and np.array_equal(l1, before)
    l1, ridges, _ = _bay(10)
    ridges[0]["boxes"].append([0, 0, 4, 4])
    rep = mc.apply_south_bays(l1, ridges)
    assert not rep["done"] and "jog" in rep["gaps"][0]["reason"]


def test_south_bay_idempotent():
    l1, ridges, _ = _bay(14)
    mc.apply_south_bays(l1, ridges)
    once = l1.copy()
    rep = mc.apply_south_bays(l1, ridges)
    assert not rep["done"] and np.array_equal(l1, once)


def test_range_seed_1003_only_ridge_windows_change(monkeypatch):
    cat = mp.build_catalog()
    noop = lambda *a, **k: dict(done=[], gaps=[])
    monkeypatch.setattr(mc, "apply_north", noop)  # the round-10d north / SW pass has its own tests
    monkeypatch.setattr(mc, "apply_sw", noop)
    topo = mt.generate_range_topo(1003, (700, 700))
    after = mr.fill_range(cat, topo, 1003)
    monkeypatch.setattr(mc, "apply_south_bays", lambda l1, ridges, cfg=None: dict(done=[], gaps=[]))
    topo = mt.generate_range_topo(1003, (700, 700))
    before = mr.fill_range(cat, topo, 1003)
    assert np.array_equal(after["l2"], before["l2"])
    diff = after["l1"] != before["l1"]
    allow = np.zeros(diff.shape, bool)
    for d in after["connectors"]["done"]:
        y0, x0, y1, x1 = d["box"]
        allow[y1 - 10:y1 + 1, x0 - 1:x1 + 1] = True
    assert diff.any() and not (diff & ~allow).any()
    assert [d["box"] for d in after["connectors"]["done"]] == [[417, 115, 433, 137], [303, 265, 319, 287], [313, 415, 329, 435], [395, 557, 411, 571]]
    for d in after["connectors"]["done"]:  # every pair touching a changed cell (face or re-picked plateau cell) is legal
        y0, x0, y1, x1 = d["box"]
        sl = (slice(y1 - 12, y1 + 1), slice(x0 - 4, x1 + 5))
        assert not mc._unseen_at_changes(before["l1"][sl], after["l1"][sl], mc.load_north()["legal"])
