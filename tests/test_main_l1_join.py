"""Round 15: formations join / extend through Julius's taught L/U join sheet (2x2 windows of his complete pieces)."""
import numpy as np

from tilemap_generator import main_l1_grow as g
from tilemap_generator import main_l1_join as j
from tilemap_generator import main_r13 as r13


def test_join_formation_is_his_and_taught():
    c = j.templates()["join_clover"]
    assert c.shape == (41, 44) and int((c != 0).sum()) == 1358
    assert j.is_taught(c) and not (j.windows2(c) - j.window_set())
    assert g.taught_pairs() <= j.taught_pairs()                     # round 14 set kept, only his new pairs added
    assert len(j.taught_pairs()) - len(g.taught_pairs()) == 60


def test_seam_solver_rebuilds_his_join():
    B = np.pad(j.templates()["join_clover"], 3)
    var = np.zeros(B.shape, bool)
    var[7:13, 19:25] = True
    var &= B != 0
    G = B.copy()
    G[var] = 0
    s = j.solve_seam(G, var, B != 0)
    assert s is not None and np.array_equal(s, B)


def test_grow_mask_r15_never_worse_and_all_taught():
    t = np.zeros((70, 90), bool)
    t[5:40, 5:45] = True
    t[30:44, 40:85] = True
    t[44:66, 70:85] = True
    base = g.grow_mask(t)
    res = j.grow_mask(t)
    l1 = res["l1"]
    assert res["stats"]["covered"] >= base["stats"]["covered"]
    assert not (r13.pairs(l1) - j.taught_pairs())
    assert not r13.min_violations(l1)
    assert not ((l1 != 0) & ~t).any()
    assert np.array_equal(j.restamp(res, t.shape), l1)
    for f in res["formations"]:
        assert f["steps"][0][0] == g.SMALLEST
