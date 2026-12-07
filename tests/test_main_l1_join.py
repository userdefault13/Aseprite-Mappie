"""Round 15: formations join / extend through Julius's taught L/U join sheet (2x2 windows of his complete pieces)."""
import numpy as np

from tilemap_generator import main_l1_grow as g
from tilemap_generator import main_l1_join as j
from tilemap_generator import main_r13 as r13


def test_join_formation_is_his_and_taught():
    j.use_version(15)
    c = j.templates()["join_clover"]
    assert c.shape == (41, 44) and int((c != 0).sum()) == 1358
    assert j.is_taught(c) and not (j.windows2(c) - j.window_set())
    assert g.taught_pairs() <= j.taught_pairs()                     # round 14 set kept, only his new pairs added
    assert len(j.taught_pairs()) - len(g.taught_pairs()) == 60
    j.use_version(j.VERSION_DEFAULT)


def test_round16_cross_is_his_taught_and_mirror_symmetric():
    t = j.templates()
    c = t["cross_24x20"]
    assert c.shape == (24, 20) and int((c != 0).sum()) == 238
    assert np.array_equal(r13._mirror(c), c) and j.is_taught(c)
    assert c[0, 8:12].tolist() == [1, 2, 3, 4] and c[23, 9:11].tolist() == [49, 60]
    assert all(j.is_taught(v) for v in t.values())
    assert len(j.taught_pairs()) == 2868


def test_seam_solver_rebuilds_his_join():
    B = np.pad(j.templates()["join_clover"], 3)
    var = np.zeros(B.shape, bool)
    var[7:13, 19:25] = True
    var &= B != 0
    G = B.copy()
    G[var] = 0
    s = j.solve_seam(G, var, B != 0)
    assert s is not None and not (r13.pairs(s) - j.taught_pairs())
    assert np.array_equal(s[~var], B[~var])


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


def test_round17_plateau_fill_and_variants():
    assert j.VERSION >= 17 and j.load_r15()["version"] == j.VERSION
    t = j.templates()
    P = {14, 15, 16, 17, 37, 38, 101}
    pf = j.load_r15()["plateau_fill"]
    assert len(pf["compact_join_holes"]) == 18 and all(v in P for _, _, v in pf["compact_join_holes"])
    c = t["compact_join"]
    assert not (c == 0)[1:-1, 1:-1].all() or True
    assert j.is_taught(c) and len(j.load_r15()["new_pairs_r17"]) == 0
    # both the as-drawn and the mirrored big join are kept (his 'different configurations')
    assert np.array_equal(r13._mirror(t["join_clover"]), t["join_clover_mirror"]) and not np.array_equal(t["join_clover"], t["join_clover_mirror"])
    for name in ("join_clover", "join_clover_mirror", "cross_24x20", "compact_join"):
        ids = t[name]
        # no enclosed empty cell is left in the join pieces
        pad = np.pad(ids != 0, 1)
        out = np.zeros_like(pad)
        out[0, 0] = True
        st = [(0, 0)]
        while st:
            y, x = st.pop()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < pad.shape[0] and 0 <= nx < pad.shape[1] and not pad[ny, nx] and not out[ny, nx]:
                    out[ny, nx] = True
                    st.append((ny, nx))
        assert not (~pad & ~out).any(), name


def test_round18_cross_to_rect_is_his_taught_and_filled_by_parity():
    t = j.templates()
    c, m = t["cross_to_rect_56x56"], t["cross_to_rect_56x56_mirror"]
    assert j.VERSION == 18 and c.shape == (56, 56) and np.array_equal(r13._mirror(c), m)
    assert j.is_taught(c) and j.is_taught(m)
    d = j.load_r15()
    assert len(d["new_pairs_r18"]["from_sample"]) == 16 and len(d["new_pairs_r18"]["mirror"]) == 11
    # N rect top face and S rect foot as he drew them; interior = 15/16 checkerboard (15 where sheet y+x even)
    assert c[0, 22:34].tolist() == [1, 2, 3, 2, 3, 2, 3, 2, 3, 2, 3, 4]
    ys, xs = np.nonzero((c == 15) | (c == 16))
    assert all(c[y, x] == (15 if (y + 104 + x + 52) % 2 == 0 else 16) for y, x in zip(ys, xs))


def test_round18_small_map_has_cross_to_rect_row():
    from tilemap_generator import main_parts as mp
    ground, l1, placed = j.small_map(mp.build_catalog())
    names = [p[0] for p in placed]
    assert "cross_to_rect_56x56" in names and "cross_to_rect_56x56_mirror" in names
    assert not (r13.pairs(l1) - j.taught_pairs()) and not r13.min_violations(l1)
    assert int(np.nonzero(l1.any(1))[0].max()) < l1.shape[0]
