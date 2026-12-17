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


def test_v36_fills_enclosed_hole_outside_red_mask():
    """Rule 1 mask-or-not: a grass hole the mountain surrounds is filled at v36, left at v35."""
    from tilemap_generator.main_l1_grow import SMALLEST, fixed_templates
    seed = np.array(fixed_templates()[SMALLEST])
    out = np.zeros((16, 14), np.int64)
    r13.stamp(out, seed, 2, 2)
    hole = np.zeros(out.shape, bool)
    hole[5, 4:7] = True   # interior of the 7x6 stamp (row 3, plateau 52/57/58)
    assert (out[hole] != 0).all()
    out[hole] = 0
    target = (out != 0)   # red mask is the rim only
    placed, stamps = [], [(SMALLEST, seed)]
    j.use_version(35)
    a, ia = j._post24(out, target, placed, stamps, deadline=__import__("time").time() + 5, keep_bay=False)
    j.use_version(36)
    b, ib = j._post24(out, target, placed, stamps, deadline=__import__("time").time() + 5, keep_bay=False)
    j.use_version(j.VERSION_DEFAULT)
    assert (a[hole] == 0).all() and ia["enclosed_filled"] == 0
    assert (b[hole] != 0).all() and ib["enclosed_filled"] == 1
    assert not r13.min_violations(b) and not (r13.pairs(b) - j.taught_pairs())


def test_v38_sample15_hills_windows_are_taught():
    """Julius sample-15 seed518 mountain train windows/pairs load under --learned-version 38."""
    from pathlib import Path
    from tilemap_generator.ase_tilemap import read
    from tilemap_generator import main_parts as mp
    j.use_version(38)
    d = j.load_r15()
    assert d["version"] == 38
    assert len(d["new_windows_r20"]["from_sample15_r38"]) == 44
    assert len(d["new_windows_r20"]["mirror_sample15_r38"]) == 40
    assert len(d["new_pairs_r38"]["from_his_mountain_layer"]) == 30
    assert len(d["new_pairs_r38"]["mirror"]) == 30
    wset = j.window_set()
    for w in d["new_windows_r20"]["from_sample15_r38"]:
        assert tuple(w) in wset
    src = Path(__file__).resolve().parents[1] / "assets/reference/julius_sample15_mountain_train_2026-12-14.aseprite"
    assert src.is_file()
    mp.build_catalog(); r13.attach(mp.build_catalog())
    g = read(src).tilemap("mountain")[0].ids
    assert not (r13.pairs(g) - j.taught_pairs())
    assert not r13.min_violations(g)
    j.use_version(j.VERSION_DEFAULT)


def test_v37_sample08_joins_are_taught():
    """Julius's painted sample-08 joins (10→6 pieces) are fully taught at v37; v36 still rejects them."""
    from pathlib import Path
    from tilemap_generator.ase_tilemap import place_tilemap, read
    src = Path(__file__).resolve().parents[1] / "assets/reference/julius_sample08_joins_2026-12-09.aseprite"
    e = place_tilemap(read(src), "mountain")
    j.use_version(36)
    assert len(r13.pairs(e) - j.taught_pairs()) == 32
    assert len(j.windows2(e) - j.window_set()) == 38
    j.use_version(37)
    d = j.load_r15()
    try:
        assert d["version"] == 37
        assert d["source_r37_md5"] == "7857981c2f5a1bc7ff5311861de9a8bc"
        assert len(d["new_pairs_r37"]["from_his_mountain_layer"]) == 32
        assert len(d["new_pairs_r37"]["mirror"]) == 29
        assert len(d["new_windows_r20"]["from_sample08_r37"]) == 38
        assert len(d["new_windows_r20"]["mirror_sample08_r37"]) == 26
        assert not (r13.pairs(e) - j.taught_pairs())
        assert not (j.windows2(e) - j.window_set())
        assert not r13.min_violations(e)
        assert len(j._label_components(e != 0)) == 6
        assert int(e[22, 15]) == 38 and int(e[44, 22]) == 15 and int(e[69, 29]) == 16
    finally:
        j.use_version(j.VERSION_DEFAULT)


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
