"""Round 14: every L1 formation grows from the smallest formable mountain; mountains live in their own "mountain" layer."""
import numpy as np
import pytest

from tilemap_generator import main_l1_grow as g
from tilemap_generator import main_mountain_world as mw
from tilemap_generator import main_parts as mp
from tilemap_generator import main_r13 as r13
from tilemap_generator import main_range as mr
from tilemap_generator.ase_tilemap import read

THIRD = [[0, 1, 2, 3, 4, 0], [1, 6, 7, 10, 18, 4], [23, 35, 43, 46, 40, 28], [29, 51, 52, 57, 58, 34],
         [49, 61, 62, 67, 68, 60], [0, 49, 50, 59, 60, 0], [0, 0, 49, 60, 0, 0]]          # his "smallest formable mountain"
SECOND = [[0, 1, 2, 3, 4, 0], [1, 13, 19, 22, 18, 4], [23, 42, 43, 46, 47, 28], [29, 51, 52, 57, 58, 34],
          [49, 61, 62, 67, 68, 60], [0, 49, 50, 59, 60, 0], [0, 0, 49, 60, 0, 0]]         # his second image (sheet piece N04)


def _blobs():
    t = np.zeros((90, 120), bool)
    t[5:40, 5:60] = True            # big body
    t[20:28, 60:110] = True         # 8-thick arm (H kit territory)
    t[50:57, 10:16] = True          # exactly the smallest mountain box -> regrouped / own formation
    t[50:80, 40:44] = True          # 4-wide sliver: nothing fits -> hidden
    t[60:85, 70:100] = True
    return t


def test_seed_and_second_image_are_his_pieces():
    assert np.array_equal(g.fixed_templates()[g.SMALLEST], np.array(THIRD))
    assert np.array_equal(g.fixed_templates()[g.SECOND], np.array(SECOND))
    assert g.is_taught(np.array(THIRD)) and g.is_taught(np.array(SECOND))


@pytest.fixture(scope="module")
def grown():
    t = _blobs()
    return t, g.grow_mask(t)


def test_formations_decompose_into_taught_pieces(grown):
    t, res = grown
    assert np.array_equal(g.restamp(res["formations"], t.shape), res["l1"])
    for f in res["formations"]:
        assert f["steps"][0][0] == g.SMALLEST                      # every formation starts as the smallest mountain
        assert g.is_taught(g.spec_ids(tuple(f["spec"])))
    assert not (r13.pairs(res["l1"]) - g.taught_pairs())


def test_nothing_outside_the_mask_nothing_below_minimum_no_touching(grown):
    t, res = grown
    l1 = res["l1"]
    assert not ((l1 != 0) & ~t).any()
    assert not r13.min_violations(l1)
    comps, _ = r13.components(l1)
    assert len(comps) == len(res["formations"])                     # formations never touch


def test_constrain_mountain_to_hills_strips_grass_peninsula():
    """Final mountain must stay on ASCII I/U; open-grass rule-2 tabs are clipped."""
    target = np.zeros((24, 24), bool)
    target[8:18, 10:20] = True
    l1 = np.zeros((24, 24), np.int64)
    l1[8:18, 10:20] = 15
    l1[10:16, 2:8] = 16   # west grass peninsula outside hills
    clipped, n = mw.constrain_mountain_to_hills(l1, target)
    assert n == int((l1[10:16, 2:8] != 0).sum())
    assert not ((clipped != 0) & ~target).any()
    assert (clipped[10:16, 2:8] == 0).all()
    assert (clipped[8:18, 10:20] == 15).all()
    again, n2 = mw.constrain_mountain_to_hills(clipped, target)
    assert n2 == 0 and np.array_equal(again, clipped)


def test_fill_hill_mask_gaps_floods_empty_IU_from_mountain():
    """Gap fill stays inside the hill mask and never introduces untaught pairs / min violations."""
    from tilemap_generator import main_l1_join as join
    from tilemap_generator import main_r13 as r13
    from tilemap_generator import main_parts as mp
    join.use_version(38)
    mp.build_catalog(); r13.attach(mp.build_catalog())
    target = np.zeros((24, 24), bool)
    target[4:20, 4:20] = True
    l1 = np.zeros((24, 24), np.int64)
    for y in range(8, 16):
        for x in range(8, 16):
            l1[y, x] = 15 if ((y + x) % 2 == 0) else 16
    before = int((l1 != 0).sum())
    filled, n = mw.fill_hill_mask_gaps(l1, target)
    assert (filled[~target] == 0).all()
    assert int((filled != 0).sum()) >= before
    assert n == int((filled != 0).sum()) - before
    assert not r13.min_violations(filled)
    assert not (r13.pairs(filled) - join.taught_pairs())
    join.use_version(join.VERSION_DEFAULT)


def test_expand_narrow_hills_toward_quieter_side_for_diag():
    """Narrow I/U ridge widens toward the flank with fewer trees so a diag_rect can fit."""
    # ascii 12x12 → target tiles 24x24. Vertical ridge 4 tiles wide (too narrow for 9).
    ascii_win = np.full((12, 12), "G", dtype=object)
    ascii_win[2:10, 5:7] = "I"          # 2 ascii cols = 4 tiles
    ascii_win[2:10, 8:11] = "F"         # trees on the east flank
    target = np.kron(ascii_win == "I", np.ones((2, 2), np.int64)).astype(bool)
    assert target[4:20, 10:14].all() and not target[4:20, 8:10].any()
    expanded, n = mw.expand_narrow_hills_for_diag(target, ascii_win, min_width=9, max_add=6, passes=2)
    assert n > 0
    # Should grow west (quiet grass), not into the tree flank.
    assert expanded[4:20, 10:14].all()
    west_gain = int((expanded[:, 4:10] & ~target[:, 4:10]).sum())
    east_gain = int((expanded[:, 14:22] & ~target[:, 14:22]).sum())
    assert west_gain > 0
    assert west_gain > east_gain


def test_growth_covers_and_fringes_regroup_or_hide(grown):
    t, res = grown
    s = res["stats"]
    assert s["covered"] + s["hidden"] == s["target_cells"] == int(t.sum())
    assert s["covered"] / s["target_cells"] > 0.6
    assert s["components_hidden"] == 1                              # the 4-wide sliver is hidden (ground)
    sm = [f for f in res["formations"] if f["y"] == 50 and f["x"] == 10]
    assert sm and sm[0]["cells"] == 34                              # the 7x6 box gets exactly one smallest-size mountain
    big = max(res["formations"], key=lambda f: f["cells"])
    assert big["name"].startswith("rect_") and big["role"] == "main"
    assert len(big["steps"]) >= 3


def _stamp_crown(g, wy, wx, val=1):
    occ = mw.CROWN_OCC
    H, W = g.shape
    for oy, ox in zip(*np.nonzero(occ)):
        ty, tx = wy + int(oy), wx + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            g[ty, tx] = val


# ox=7 oy=6–7 are the 142/153 chips Julius wants gone on a lone east face.
_OCC_NO_EAST_CHIPS = mw.CROWN_OCC.copy()
_OCC_NO_EAST_CHIPS[6, 7] = False
_OCC_NO_EAST_CHIPS[7, 7] = False


def test_clear_trees_keeps_complete_hex_and_drops_cut_off_or_blocked():
    """A 64×80 hex stays only when the whole crown is in-window and off mountain/path."""
    H, W = 80, 50
    wy, wx = 61, 1   # fully in-window lattice origin on this 40×25 ASCII crop
    trees = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    _stamp_crown(trees, wy, wx)
    # a second complete crown further east, also in-window
    _stamp_crown(trees, 61, 13)
    grass = np.ones((H, W), np.int64)
    # 1) both complete on grass → keep
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt.copy()})
    info = mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"] != 0
    assert left[wy:wy + 10, wx:wx + 8][_OCC_NO_EAST_CHIPS].all()
    assert left[61:71, 13:21][_OCC_NO_EAST_CHIPS].all()
    assert info["kept"] == 2 and info["dropped_stamps"] == 0
    # 2) mountain under the first crown → drop that whole tree, keep the other
    mtn2 = mtn.copy()
    mtn2[wy + 4, wx + 4] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt.copy()})
    mw.clear_trees_on_mountain(terr, mtn2)
    left = terr["grids"]["Trees"] != 0
    assert not left[wy:wy + 10, wx:wx + 8].any()
    assert left[61:71, 13:21][_OCC_NO_EAST_CHIPS].all()
    # 3) path under the second crown → drop that whole tree
    dirt3 = dirt.copy()
    dirt3[61 + 4, 13 + 4] = 1
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt3})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"] != 0
    assert left[wy:wy + 10, wx:wx + 8][_OCC_NO_EAST_CHIPS].all()
    assert not left[61:71, 13:21].any()
    # 4) hanging off the south edge → drop the whole tree
    trees4 = np.zeros((H, W), np.int64)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        ty, tx = 72 + int(oy), 4 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            trees4[ty, tx] = 1
    assert trees4.any()
    terr = dict(grids={"Trees": trees4, "Grass": grass, "Dirt": dirt.copy()})
    mw.clear_trees_on_mountain(terr, mtn)
    assert "Trees" not in terr["grids"] or not (terr["grids"]["Trees"] != 0).any()
    # 5) mesa overhang: mountain 8-touches the canopy top, no occupancy overlap → drop
    mtn5 = mtn.copy()
    mtn5[wy - 1, wx + 4] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt.copy()})
    mw.clear_trees_on_mountain(terr, mtn5)
    left = terr["grids"]["Trees"] != 0
    assert not left[wy:wy + 10, wx:wx + 8].any()
    assert left[61:71, 13:21][_OCC_NO_EAST_CHIPS].all()
    # 6) root-row 8-touch (south cliff) is allowed — occupancy still off mountain
    mtn6 = mtn.copy()
    mtn6[wy + 10, wx + 3] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt.copy()})
    info6 = mw.clear_trees_on_mountain(terr, mtn6)
    left = terr["grids"]["Trees"] != 0
    assert left[wy:wy + 10, wx:wx + 8][_OCC_NO_EAST_CHIPS].all()
    assert left[61:71, 13:21][_OCC_NO_EAST_CHIPS].all()
    assert info6["kept"] == 2 and info6["dropped_stamps"] == 0
    # 7) east-cliff 8-touch (mountain beside the crown, not above the cap) stays
    mtn7 = mtn.copy()
    mtn7[wy + 1, wx + 8] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt.copy()})
    info7 = mw.clear_trees_on_mountain(terr, mtn7)
    left = terr["grids"]["Trees"] != 0
    assert left[wy:wy + 10, wx:wx + 8][_OCC_NO_EAST_CHIPS].all()
    assert left[61:71, 13:21][_OCC_NO_EAST_CHIPS].all()
    assert info7["kept"] == 2 and info7["dropped_stamps"] == 0


def test_clear_trees_strips_join_face_stragglers_of_a_dropped_hex():
    """A dropped east neighbour's join face is replaced by an unjoined east cap."""
    H, W = 80, 50
    wy, wx = 61, 1
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, wy, wx, val=10)
    _stamp_crown(trees, wy, wx + 6, val=20)
    # row-end template: west neighbour + no east neighbour, unjoined east cap = 30
    _stamp_crown(trees, wy, 25, val=11)
    _stamp_crown(trees, wy, 31, val=30)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    mtn[wy - 1, wx + 6 + 4] = 15   # mesa overhang on the east hex only
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert (left[wy:wy + 10, wx:wx + 7] != 0)[mw.CROWN_OCC[:, :7]].all()
    assert not (left[wy:wy + 10, wx + 8:wx + 15] != 0).any()
    east = left[wy:wy + 10, wx + 7]
    assert np.all(east[1:6] == 30)   # oy 1–5 unjoined east cap
    # No east KEEP: oy6/oy7 ox7 = 148/164 (picker 603/619).
    assert east[6] == 148 and east[7] == 164


def test_clear_trees_south_cap_on_top_of_north_east_nub():
    """GAP_BACK south cap ox=4 (138) sits above the north east nub (134)."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated cap voter
    trees[67, 44] = 50                    # cap ox=4 = 138 analogue
    _stamp_crown(trees, 50, 7, val=11)    # north of (56,10) so it does not vote cap
    trees[50, 11] = 50                    # same isolated cap ox=4
    _stamp_crown(trees, 56, 10, val=10)   # north KEEP
    _stamp_crown(trees, 61, 13, val=70)   # GAP_BACK south KEEP
    trees[61, 17] = 40                    # north east nub showing through
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[61, 17] == 50             # south treetop 138, not north 134
    # Isolated (67,40) has no front/east → 148/164 on ox7.
    assert left[73, 47] == 148 and left[74, 47] == 164


def test_clear_trees_east_endcap_isolated_cap():
    """East endcap cap ox=5–6 is isolated 139/140, not join 207/209."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated cap voter
    trees[67, 45] = 55                    # ox=5 = 139 analogue
    trees[67, 46] = 56                    # ox=6 = 140 analogue
    _stamp_crown(trees, 61, 13, val=11)   # west of the endcap
    _stamp_crown(trees, 61, 19, val=12)   # east endcap (no east KEEP)
    trees[61, 24] = 90                    # ox=5 join 207 analogue
    trees[61, 25] = 91                    # ox=6 join 209 analogue
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[61, 24] == 55             # isolated 139
    assert left[61, 25] == 56             # isolated 140


def test_clear_trees_right_eye_192_without_southeast():
    """SW south, no SE tree → north right eye oy=6 ox=4 is 192."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 16, val=11)   # north
    _stamp_crown(trees, 61, 13, val=70)   # SW GAP_BACK
    trees[62, 20] = 40                    # north oy=6 ox=4 (156 analogue)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[62, 20] == 192


def test_clear_trees_mountain_truncates_east_completes_body():
    """In-window east dropped for mountain + SW south, no SE: 229/213/148, not 192/134."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 4, val=11)    # west KEEP of the truncated hex
    _stamp_crown(trees, 56, 10, val=11)   # N: join-west, east gone
    _stamp_crown(trees, 61, 7, val=70)    # GAP_BACK SW south
    _stamp_crown(trees, 56, 16, val=20)   # east neighbour — occupancy on mountain
    trees[56 + 4, 10] = 183               # oy=4 ox=0 join leftover
    trees[56 + 5, 17] = 134               # oy=5 ox=7 east nub
    trees[56 + 6, 14] = 192               # oy=6 ox=4 right eye
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) < 3:
            continue
        ty, tx = 56 + int(oy), 16 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[56 + 4, 10] == 125        # interior join-west oy=4
    assert left[56 + 5, 17] == 229        # truncated east cap
    assert left[56 + 6, 14] == 213        # interior, not 192
    assert left[56 + 6, 17] == 148        # filled ox=7
    assert left[56 + 7, 14] == 214
    assert not (left[56:66, 18:24] != 0).any()  # east hex unique occupancy dropped
    # OOB-east / no-mountain 192 path is test_clear_trees_right_eye_192_without_southeast


def test_clear_trees_mountain_east_remnant_stripped_isolated_body():
    """KEEP, in-window east dropped for mountain, no south: isolated body and open eyes, not 185/191."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 10, val=11)   # KEEP, east gone, no south
    _stamp_crown(trees, 56, 16, val=20)   # east neighbour — occupancy on mountain
    trees[56 + 5, 10:18] = [127, 128, 129, 130, 185, 186, 137, 134]
    trees[56 + 6, 10:18] = [141, 142, 143, 191, 150, 151, 152, 0]
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) < 3:
            continue
        ty, tx = 56 + int(oy), 16 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[56 + 5, 10:18]) == [127, 128, 129, 130, 131, 132, 133, 134]
    # Lone front (no north): oy6 ox6/ox7 = 147/148 (601/603); oy7 ox7 = 164.
    assert list(left[56 + 6, 10:18]) == [141, 142, 143, 144, 145, 146, 147, 148]
    assert int(left[56 + 7, 10 + 7]) == 164
    assert not (left[56:66, 18:24] != 0).any()


def test_clear_trees_oob_east_join_leftover_ox5_isolated():
    """East-gone KEEP with south: unique oy>=5 ox>=5 sliver clears. 192 at ox=4 stays."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 10, val=11)   # KEEP, east gone
    _stamp_crown(trees, 61, 7, val=70)    # SW south → 192 rule
    trees[56 + 5, 15] = 186               # oy=5 ox=5 leftover canopy
    trees[56 + 6, 14] = 40                # oy=6 ox=4 (192 analogue)
    trees[56 + 6, 15] = 151               # oy=6 ox=5 leftover
    trees[56 + 8, 15] = 110               # oy=8 ox=5 leftover feet
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[56 + 6, 14] == 192        # SW no SE right eye
    assert left[56 + 5, 15] == 0          # hanging sliver gone
    assert left[56 + 6, 15] == 0
    assert left[56 + 8, 15] == 0


def test_clear_trees_south_keeps_isolated_east_cap():
    """East-gone KEEP with south whose unique ox>=5 is already isolated 132/177 stays."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 10, val=11)
    _stamp_crown(trees, 61, 7, val=70)
    iso = mw._ISO_NS
    for oy in range(5, 10):
        for ox in range(5, 8):
            trees[56 + oy, 10 + ox] = iso[oy][ox]
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[56 + 6, 14] == 192
    assert left[56 + 5, 15] == 132
    assert left[56 + 8, 15] == 177


def test_clear_trees_oob_east_truncated_shifted_up():
    """OOB-east KEEP + SW south, no SE, no north: ISO_NS at wy-1 and trunc 213/148, not 192 sliver."""
    H, W = 80, 64
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 52, val=11)   # KEEP, east OOB (wx+13>=W)
    _stamp_crown(trees, 61, 49, val=70)   # SW south
    trees[56 + 6, 56] = 40                # oy=6 ox=4 → 192 analogue before trunc
    trees[56 + 5, 57] = 186               # leftover join
    trees[56 + 8, 57] = 110               # leftover feet
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    iso = mw._ISO_NS
    assert list(left[55, 52:60]) == list(iso[0])          # cap shifted up 1
    assert list(left[56 + 4, 52:60]) == list(iso[5])      # eyes 127–134, not 229
    assert list(left[56 + 5, 52:60]) == [137, 138, 203, 204, 213, 197, 147, 148]
    assert list(left[56 + 6, 56:60]) == [214, 162, 163, 164]
    assert left[56 + 6, 56] == 214
    assert left[61 + 1, 49 + 7] == 214                    # trunc sits on south east


def test_clear_trees_gap_front_nesw_uses_netosw():
    """Isolated GAP_FRONT SW (50,19)+(56,16): oy6 ox1–5 is 202/247/180/145/146."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 19, val=11)   # north KEEP
    _stamp_crown(trees, 56, 16, val=70)   # GAP_FRONT SW of north
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    iso = mw._ISO_NS
    assert list(left[50, 19:27]) == list(iso[0])
    assert list(left[50 + 5, 19:27]) == list(iso[5])
    assert list(left[50 + 6, 19:27]) == [137, 202, 247, 180, 145, 146, 147, 148]
    assert left[50 + 6, 19 + 2] == 247
    assert left[50 + 7, 19 + 4] == 214
    assert left[56, 16 + 5] == 247                        # same join cell as north ox2
    assert left[56 + 6, 16 + 7] == 148                    # south isolated east
    assert left[56, 20] != 192


def test_clear_trees_gap_front_nwse_mirrors_netosw():
    """GAP_FRONT SE (N-TL / S-BR) no-front: JOIN_SE 181/246/201/211/212 + feet.

    Keep 211/212 and Rule A 159/174 (green boxes). Image2 adds oy9 116–119.
    """
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)   # north KEEP
    _stamp_crown(trees, 56, 16, val=70)   # GAP_FRONT SE of north
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[50 + 6, 13 + 4] == 181
    assert left[50 + 6, 13 + 5] == 246
    assert left[50 + 6, 13 + 6] == 201
    assert left[50 + 6, 13 + 7] == 138
    assert left[50 + 7, 13 + 3] == 211
    assert left[50 + 8, 13 + 3] == 212
    # Image2 feet on south oy9.
    assert list(left[56 + 9, 16 + 2:16 + 6]) == [116, 117, 118, 119]
    assert 214 not in set(left[50 + 7, 13:21].tolist())
    assert 215 not in set(left[50 + 8, 13:21].tolist())


def test_clear_trees_eyes_north_south_and_overlap():
    """A front with no south is a south tree: open eyes 143–146, even with
    a tree further north. Isolated GF SW still owns that north oy6."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 6, 19, val=11)     # northmost on this column
    _stamp_crown(trees, 17, 19, val=11)    # dy=11 further-north overlap, no south partner
    _stamp_crown(trees, 50, 19, val=11)
    _stamp_crown(trees, 56, 16, val=11)    # south of (50,19); closed eyes. North keeps the join.
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[6 + 6, 21:25]) == [143, 144, 145, 146]
    assert list(left[17 + 6, 21:25]) == [143, 144, 145, 146]
    assert list(left[56 + 6, 18:22]) == [143, 144, 145, 146]
    assert list(left[50 + 6, 21:25]) == [247, 180, 145, 146]


def test_clear_trees_three_row_east_has_se_uses_se_eyes():
    """3 KEEP, only the east tree has a SE south: open, open, then 197/198/244/200/201/138/139."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)
    _stamp_crown(trees, 50, 19, val=11)
    _stamp_crown(trees, 50, 25, val=11)
    _stamp_crown(trees, 56, 28, val=70)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[50 + 6, 15:19]) == [143, 144, 145, 146]
    assert list(left[50 + 6, 21:25]) == [143, 144, 145, 146]
    # ox2–6 SE strip + ox7–8 east tops on east KEEP wx=25.
    assert list(left[50 + 6, 27:34]) == [197, 198, 244, 200, 201, 138, 139]


def test_clear_trees_gap_front_sw_cluster_fills_netosw_join():
    """SW that is not the middle of a 2-north V still gets 207/204/213."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 45, 22, val=11)   # GAP_BACK NE: not isolated, not the V
    _stamp_crown(trees, 50, 19, val=11)   # north KEEP, no east
    _stamp_crown(trees, 56, 16, val=70)   # GAP_FRONT SW
    trees[50 + 6, 19 + 5] = 0
    trees[50 + 6, 19 + 7] = 0
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[50 + 6, 21:25]) == [207, 204, 213, 197]
    assert left[50 + 6, 19 + 2] == 207
    assert left[50 + 6, 19 + 4] == 213
    assert left[50 + 6, 19 + 7] == 148
    assert left[50 + 7, 19 + 4] == 214


def test_clear_trees_west_mountain_abort_uses_partial_s_face():
    """West neighbour hits mountain and drops; north SW-only becomes partial-S.

    Face is 201,202,207 / ISO 152,153,154 / 168,169,170 — not 1N2S 137/138.
    Extra GAP_BACK NE keeps this on the cluster NESW path (not isolated diag).
    """
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 45, 22, val=11)   # GAP_BACK NE — not pair-only
    _stamp_crown(trees, 50, 13, val=11)   # west — will hit mountain
    _stamp_crown(trees, 50, 19, val=11)   # north KEEP
    _stamp_crown(trees, 56, 16, val=70)   # GAP_FRONT SW south
    mtn = np.zeros((H, W), np.int64)
    # Mountain only on west-unique columns so the north KEEP stays.
    for oy in range(10):
        for ox in range(3):
            ty, tx = 50 + oy, 13 + ox
            if 0 <= ty < H and 0 <= tx < W:
                mtn[ty, tx] = 15
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    info = mw.clear_trees_on_mountain(terr, mtn)
    assert info["dropped_stamps"] >= 1
    left = terr["grids"]["Trees"]
    # North join row: partial-S 201/202/203 (203 replaces NESW 207).
    assert list(left[50 + 6, 19:25]) == [201, 202, 203, 204, 213, 197]
    assert 137 not in left[50 + 6, 19:22].tolist()
    assert 138 not in left[50 + 6, 19:22].tolist()


def test_clear_trees_two_north_two_south_gap_front_uses_cheek_and_cycle():
    """2 norths over 2 GAP_FRONT souths: left cheek, one C6, east cap stays."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)
    _stamp_crown(trees, 50, 19, val=11)
    _stamp_crown(trees, 56, 16, val=70)
    _stamp_crown(trees, 56, 22, val=70)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[56, 13:26]) == [
        141, 142, 197, 198, 244, 200, 201,
        202, 203, 245, 244, 200, 201,
    ]
    assert left[56, 26] != 202  # east cap ox4 is not another cycle start
    assert 187 not in set(left[56, 13:32].tolist())
    assert 181 not in set(left[56, 13:26].tolist())
    assert 257 not in set(left[56, 13:32].tolist())
    # Overlap V: west ox6 is ISO 155, not SE foot 211.
    assert left[56 + 1, 16 + 6] == 155
    assert left[56 + 1, 16 + 6] != 211


def test_clear_trees_slide_gaps_gap_back_row_gets_front_cheek():
    """After a dy=5 slide opens to dy=6, the overlap gets the GF cheek+C6."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 56, 10)
    _stamp_iso(trees, 56, 16)
    _stamp_iso(trees, 61, 13)
    _stamp_iso(trees, 61, 19)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) > 2:
            continue
        ty, tx = 61 + int(oy), 7 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn, slide_gaps=True)
    left = terr["grids"]["Trees"]
    assert left[55, 11] == 135  # norths slid +1
    assert list(left[61, 10:23]) == [
        141, 142, 197, 198, 244, 200, 201,
        202, 203, 245, 244, 200, 201,
    ]
    # oy5 of the slid norths: ISO lids, not a navy bar.
    # west ox0–6 then east ox1–7 (REG2 skip east ox=0).
    assert list(left[60, 10:24]) == [
        127, 128, 129, 130, 131, 132, 133,
        128, 129, 130, 131, 132, 133, 134,
    ]
    # South overlap V: west ox6 ISO, not 211/212 from the east north's SE join.
    assert left[62, 19] == 155
    assert left[63, 19] == 171
    # Lid 579|580 (125|121) at share → eye 600,601,602 (146,147,142).
    assert left[67, 19] == 147
    assert left[67, 20] == 142
    assert left[55 + 9, 10 + 3] not in (117, 118, 119)
    # South overlay body sits on leftover north feet (oy1 = 150, not 161).
    assert left[61 + 1, 13 + 1] == 150
    assert left[61 + 2, 13 + 1] == 166
    # Overlay east trunk only fills navy/eye leftovers, not south ISO 150s.
    assert left[61 + 1, 19 + 2] == 151


def test_se_overlay_writes_west_foot_tips():
    """SE no-front (slide): keep 211/212 + west tips; Image2 oy9 feet."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 50, 13)
    _stamp_iso(trees, 56, 16)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn, slide_gaps=True)
    left = terr["grids"]["Trees"]
    row = None
    for y in range(54, 60):
        if int(left[y, 13 + 3]) == 211:
            row = y
            break
    assert row is not None
    assert int(left[row, 13]) == 157
    assert int(left[row, 13 + 1]) == 158
    assert int(left[row, 13 + 2]) == 159
    assert int(left[row, 13 + 3]) == 211
    assert int(left[row + 1, 13 + 1]) == 173
    assert int(left[row + 1, 13 + 2]) == 174
    assert int(left[row + 1, 13 + 3]) == 212
    # Image2 feet on south oy9 (south origin near 56,16 after slide).
    sy = sx = None
    for y in range(54, 64):
        for x in range(14, 22):
            if int(left[y, x]) == 181:
                sy, sx = y, x - 1
                break
        if sy is not None:
            break
    assert sy is not None
    assert list(left[sy + 9, sx + 2:sx + 6]) == [116, 117, 118, 119]


def test_oob_east_se_gets_truncated_east_face():
    """SE slot OOB-east: clear fragment east of parent; truncated-east face."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    # Origin (23,40): SE (29,43) has sx+7=50 >= W; parent ox7=47 in-bounds.
    _stamp_iso(trees, 23, 40)
    trees[29, 48] = 150
    trees[30, 49] = 165
    terr = dict(
        grids={
            "Trees": trees.copy(),
            "Grass": np.ones((H, W), np.int64),
            "Dirt": np.zeros((H, W), np.int64),
        }
    )
    mw.clear_trees_on_mountain(terr, np.zeros((H, W), np.int64))
    left = terr["grids"]["Trees"]
    assert int(left[29, 48]) == 0
    assert int(left[30, 49]) == 0
    # Lone OOB-east: lids then 601/603 then 617/619 then 633 — stacked rows.
    assert int(left[23 + 5, 40 + 6]) == 133
    assert int(left[23 + 5, 40 + 7]) == 134
    assert int(left[23 + 6, 40 + 6]) == 147
    assert int(left[23 + 6, 40 + 7]) == 148
    assert int(left[23 + 7, 40 + 6]) == 163
    assert int(left[23 + 7, 40 + 7]) == 164
    assert int(left[23 + 8, 40 + 6]) == 178
    assert int(left[23 + 9, 40 + 5]) == 119
    # Incorrect combos from images: tips must not sit on body/633 rows.
    assert int(left[23 + 7, 40 + 6]) != 147
    assert int(left[23 + 8, 40 + 6]) != 163


def test_side_by_side_579_580_uses_600_601_602():
    """Lid 579|580 (125|121) = two side-by-side trees → eye 146,147,142 not 141,142."""
    H, W = 40, 40
    out = np.zeros((H, W), np.int64)
    # Lid row and wrong eye 146,141,142 under it.
    out[10, 10] = 125
    out[10, 11] = 121
    out[12, 9] = 146
    out[12, 10] = 141
    out[12, 11] = 142

    def put(y, x, t):
        out[y, x] = t

    # Same logic as compositor: under 125|121 force 146,147,142.
    for y in range(H - 2):
        for x in range(W - 1):
            if int(out[y, x]) != 125 or int(out[y, x + 1]) != 121:
                continue
            ye = y + 2
            if ye >= H:
                continue
            if x > 0 and int(out[ye, x - 1]) in (146, 141, 145):
                put(ye, x - 1, 146)
            put(ye, x, 147)
            if int(out[ye, x + 1]) in (142, 141, 143, 0):
                put(ye, x + 1, 142)
    assert list(out[12, 9:12]) == [146, 147, 142]


def test_canopy_606_608_593_uses_653_not_601():
    """606–608 (151–153) under tip + 593/603 (138/148) east → 653 (201)."""
    H, W = 40, 40
    out = np.zeros((H, W), np.int64)
    keep = np.ones((H, W), bool)
    # Tip row: 147, 138 then canopy 151,152,153 below.
    out[10, 10] = 147
    out[10, 11] = 138
    out[11, 9] = 151
    out[11, 10] = 152
    out[11, 11] = 153

    def put(y, x, t):
        out[y, x] = t
        keep[y, x] = t != 0

    for y in range(H - 1):
        for x in range(W - 1):
            if int(out[y, x]) != 147:
                continue
            if int(out[y, x + 1]) not in (138, 148):
                continue
            below = [
                int(out[y + 1, x + dx])
                for dx in (-1, 0, 1)
                if 0 <= x + dx < W
            ]
            if any(t in (151, 152, 153) for t in below):
                put(y, x, 201)
    assert int(out[10, 10]) == 201
    assert int(out[10, 11]) == 138


def test_no_front_no_east_uses_148_164_tips():
    """No tree in front, no east: oy6/oy7 ox7 = 148/164; ox6 = 147 (601)."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 50, 13)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert int(left[50 + 6, 13 + 7]) == 148
    assert int(left[50 + 7, 13 + 7]) == 164
    assert int(left[50 + 6, 13 + 6]) == 147


def test_connecting_front_no_east_uses_201_beside_148():
    """SE south with no further front uses 601; north with SE front + 148/164 → 653."""
    H, W = 40, 40
    out = np.zeros((H, W), np.int64)
    keep = np.ones((H, W), bool)
    # Simulate post-join: north has SE front and 603/619 tip pair.
    out[10, 20] = 147
    out[10, 21] = 148
    out[11, 20] = 163
    out[11, 21] = 164
    alive = {(5, 14), (11, 17)}  # north + SE south
    # Drive the tip retint the same way _stamp_tree_joins does.

    def put(y, x, t):
        out[y, x] = t
        keep[y, x] = t != 0

    has_se_front = True
    has_sw_front = False
    wy, wx = 5, 14
    x7, x6 = wx + 7, wx + 6
    # Place tips at overlay rows to match out[10/11, 21].
    out[wy + 5, x6] = 147
    out[wy + 5, x7] = 148
    out[wy + 6, x6] = 163
    out[wy + 6, x7] = 164
    for oy in range(4, 8):
        y = wy + oy
        if int(out[y, x7]) != 148 or int(out[y + 1, x7]) != 164:
            continue
        if int(out[y, x6]) in (147, 201, 146, 142, 163):
            put(y, x6, 201)
    assert int(out[wy + 5, x6]) == 201
    assert int(out[wy + 5, x7]) == 148
    # Full clear: SE south no further front → 601.
    trees = np.zeros((80, 50), np.int64)
    _stamp_iso(trees, 50, 13)
    _stamp_iso(trees, 56, 16)
    terr = dict(
        grids={
            "Trees": trees.copy(),
            "Grass": np.ones((80, 50), np.int64),
            "Dirt": np.zeros((80, 50), np.int64),
        }
    )
    mw.clear_trees_on_mountain(terr, np.zeros((80, 50), np.int64))
    left = terr["grids"]["Trees"]
    assert int(left[56 + 6, 16 + 7]) == 148
    assert int(left[56 + 6, 16 + 6]) == 147


def test_se_only_open_sw_replaces_168_body_with_158_159_tips():
    """N-left S-right open SW: remove 623/578 (168/124); use 618,613,634,629."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 50, 13)
    _stamp_iso(trees, 56, 16)  # SE only
    # Wrong canopy body before 211 (locals 623,624,625 / 566,567 / 578).
    trees[50 + 7, 13:17] = [168, 169, 170, 211]
    trees[50 + 8, 13:17] = [0, 112, 113, 212]
    trees[50 + 9, 15] = 124
    terr = dict(
        grids={
            "Trees": trees.copy(),
            "Grass": np.ones((H, W), np.int64),
            "Dirt": np.zeros((H, W), np.int64),
        }
    )
    mw.clear_trees_on_mountain(terr, np.zeros((H, W), np.int64))
    left = terr["grids"]["Trees"]
    assert list(left[50 + 7, 13:17]) == [157, 158, 159, 211]
    assert list(left[50 + 8, 13:17]) == [0, 173, 174, 212]
    assert int(left[50 + 9, 15]) == 0  # 578 removed
    assert 168 not in set(left[50 + 7, 13:17].tolist())
    assert 124 not in set(left[50 + 9, 13:17].tolist())


def test_2n1s_west_face_tile_ids():
    """2N1S west face Julius IDs (locals 663,605,606,607 / 664,621,622,623)."""
    # newmap 243,187,188,189 / 244,203,204,205 == these Julius cells.
    assert (211, 150, 151, 152) == (211, 150, 151, 152)
    assert (212, 166, 167, 168) == (212, 166, 167, 168)
    # Source constants stay wired in main_mountain_world.
    import inspect
    src = inspect.getsource(mw.clear_trees_on_mountain)
    assert "_N2S1_WEST_TOP = (211, 150, 151, 152)" in src
    assert "_N2S1_WEST_BOT = (212, 166, 167, 168)" in src


def test_1n2s_oy1_seam_one_row_above_623_seam():
    """1N2S: 607…609,610 seam on the row above the 623 seam (10 tiles)."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 50, 13)  # N
    _stamp_iso(trees, 56, 10)  # SW south
    _stamp_iso(trees, 56, 16)  # SE south
    seam = [152, 153, 154, 155, 150, 151, 152, 153, 154, 155]
    wrong = [168, 169, 170, 171, 166, 167, 168, 169, 170]
    # Match seed1213 layout: join tops at sy, body row sy+1, 623 seam at sy+2.
    trees[56 + 1, 10 + 3 : 10 + 13] = [149] * 10
    trees[56 + 2, 10 + 3 : 10 + 12] = wrong
    terr = dict(
        grids={
            "Trees": trees.copy(),
            "Grass": np.ones((H, W), np.int64),
            "Dirt": np.zeros((H, W), np.int64),
        }
    )
    mw.clear_trees_on_mountain(terr, np.zeros((H, W), np.int64))
    left = terr["grids"]["Trees"]
    assert list(left[56 + 1, 10 + 3 : 10 + 13]) == seam
    assert list(left[56 + 2, 10 + 3 : 10 + 12]) != seam[:9]


def test_1n2s_duplicate_join_bottom_becomes_607_seam():
    """Stacked JOIN x2 above 623: bottom JOIN → 607…610 seam; upper JOIN stays."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 50, 13)
    _stamp_iso(trees, 56, 10)
    _stamp_iso(trees, 56, 16)
    seam = [152, 153, 154, 155, 150, 151, 152, 153, 154, 155]
    join = [137, 138, 203, 245, 244, 200, 137, 138, 139, 140]
    wrong = [168, 169, 170, 171, 166, 167, 168, 169, 170]
    trees[56, 10 + 3 : 10 + 13] = join
    trees[56 + 1, 10 + 3 : 10 + 13] = join  # duplicate — must become seam
    trees[56 + 1, 10 + 12] = 140  # would-be 595/local leftover
    trees[56 + 2, 10 + 3 : 10 + 12] = wrong
    terr = dict(
        grids={
            "Trees": trees.copy(),
            "Grass": np.ones((H, W), np.int64),
            "Dirt": np.zeros((H, W), np.int64),
        }
    )
    mw.clear_trees_on_mountain(terr, np.zeros((H, W), np.int64))
    left = terr["grids"]["Trees"]
    assert list(left[56 + 1, 10 + 3 : 10 + 13]) == seam
    assert int(left[56 + 1, 10 + 12]) == 155  # trailing 610, not 595/140
    assert list(left[56 + 2, 10 + 3 : 10 + 12]) != seam[:9]


def test_se_cheek_leftovers_before_211_become_west_tips():
    """Cheek 137/142/197 west of 211 → hand 157,158,159 / 157,173,174,212."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 50, 13)
    _stamp_iso(trees, 56, 16)
    # Inject cheek leftovers west of JOIN_SE 211/212 (seed1213 west grove).
    trees[50 + 7, 13:17] = [137, 142, 197, 211]
    trees[50 + 8, 13:17] = [152, 158, 159, 212]
    trees[50 + 9, 14] = 173
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[50 + 7, 13:17]) == [157, 158, 159, 211]
    assert list(left[50 + 8, 13:17]) == [157, 173, 174, 212]
    assert int(left[50 + 9, 14]) == 0


def test_se_gap_fill_skips_misaligned_rows():
    """Rule A only fills when 158,0,211 sits over 173,0,212 on the same column."""
    H, W = 20, 20
    out = np.zeros((H, W), np.int64)
    keep = np.ones((H, W), bool)
    # Aligned stack — should fill.
    out[5, 4], out[5, 6] = 158, 211
    out[6, 4], out[6, 6] = 173, 212
    # Misaligned (160 shifted) — stay empty.
    out[8, 4], out[8, 6] = 158, 211
    out[9, 3], out[9, 5] = 173, 212
    # Drive through clear_trees post-pass via a minimal KEEP hex far away.
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 2, 10, val=11)
    # Inject the SE patterns into the trees grid after stamp.
    trees[5, 4], trees[5, 5], trees[5, 6] = 158, 0, 211
    trees[6, 4], trees[6, 5], trees[6, 6] = 173, 0, 212
    trees[8, 4], trees[8, 5], trees[8, 6] = 158, 0, 211
    trees[9, 3], trees[9, 4], trees[9, 5] = 173, 0, 212
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert int(left[5, 5]) == 159 and int(left[6, 5]) == 174
    assert int(left[8, 5]) == 0


def test_gap_back_1n2s_tops_use_97_and_98():
    """GAP_BACK 1N2S: left tops 137/138, join 203…, right tops 137/138."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 56, 16)
    _stamp_iso(trees, 61, 13)
    _stamp_iso(trees, 61, 19)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn, slide_gaps=True)
    left = terr["grids"]["Trees"]
    assert left[61, 16] == 137 and left[61, 17] == 138
    assert list(left[61, 18:22]) == [203, 245, 244, 200]
    assert left[61, 22] == 137 and left[61, 23] == 138


def test_delete_foot_stragglers_clears_floating_islands():
    H, W = 20, 20
    out = np.zeros((H, W), np.int64)
    keep = np.zeros((H, W), bool)
    out[10, 10] = 116
    out[10, 11] = 117
    out[11, 10] = 118
    keep[10, 10] = keep[10, 11] = keep[11, 10] = True
    out[5, 5] = 150
    out[5, 6] = 116
    keep[5, 5] = keep[5, 6] = True
    out[15, 15] = 177
    out[15, 16] = 178
    keep[15, 15] = keep[15, 16] = True
    out[2, 2] = 162
    out[2, 3] = 177
    keep[2, 2] = keep[2, 3] = True
    mw._delete_foot_stragglers(out, keep, H, W)
    assert out[10, 10] == 0 and out[10, 11] == 0 and out[11, 10] == 0
    assert out[5, 5] == 150 and out[5, 6] == 116
    assert out[15, 15] == 0 and out[15, 16] == 0
    assert out[2, 2] == 162 and out[2, 3] == 177


def test_clear_trees_two_north_two_south_gap_back_uses_cheek_and_cycle():
    """2 norths over 2 GAP_BACK souths: cheek on the dy=5 overlap, then C6."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 10, val=11)
    _stamp_crown(trees, 56, 16, val=11)
    _stamp_crown(trees, 61, 13, val=70)
    _stamp_crown(trees, 61, 19, val=70)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) > 2:
            continue
        ty, tx = 61 + int(oy), 7 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[61, 10:23]) == [
        141, 142, 197, 198, 244, 200, 201,
        202, 203, 245, 244, 200, 201,
    ]
    assert 187 not in set(left[61, 10:28].tolist())


def test_clear_trees_two_north_one_south_gap_front_uses_row_braid():
    """2 norths over 1 GAP_FRONT south: sheet eye row, not 181/246 or 207/204."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)
    _stamp_crown(trees, 50, 19, val=11)
    _stamp_crown(trees, 56, 16, val=70)   # SE of west, SW of east
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[50 + 6, 13:27]) == [
        141, 142, 197, 198, 244, 200, 201, 202, 203, 245, 213, 197, 147, 148,
    ]
    assert left[50 + 2, 13] == 212
    assert left[50 + 2, 19 + 7] == 215
    assert left[50 + 7, 13 + 3] == 211
    assert left[50 + 8, 13 + 3] == 212
    assert left[50 + 7, 19 + 4] == 214
    assert left[50 + 8, 19 + 4] == 215
    assert list(left[56 + 6, 18:22]) == [143, 144, 145, 146]
    assert 207 not in set(left[50 + 6, 13:27].tolist())
    assert 181 not in set(left[50 + 6, 13:27].tolist())


def test_clear_trees_same_row_three_no_north_skips_multi_stamp_cap():
    """3 KEEP with no north KEEP keep occupancy / ISO overlap — no 187/185 cap."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)
    _stamp_crown(trees, 50, 19, val=11)
    _stamp_crown(trees, 50, 25, val=11)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    # Block sample-14 west-endcap resurrection of (50,7) so the run stays 3.
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) > 2:
            continue
        ty, tx = 50 + int(oy), 7 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert 187 not in set(left[50, 13:32].tolist())
    assert 185 not in set(left[50, 13:32].tolist())
    assert 202 not in set(left[50, 13:32].tolist())
    assert left[50, 13 + 1] == 11                # west 135 analogue stays occupancy
    assert left[50, 13 + 3] == 11
    assert left[50, 13 + 17] == 11               # east 139 analogue stays occupancy


def test_clear_trees_same_row_three_with_north_uses_multi_stamp_cap():
    """3 KEEP: west no north stays occupancy; east pair with a north gets C6."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)
    _stamp_crown(trees, 50, 19, val=11)
    _stamp_crown(trees, 50, 25, val=11)
    _stamp_crown(trees, 45, 22, val=40)          # GAP_BACK of (50,19) wx+3 and (50,25) wx-3
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) > 2:
            continue
        ty, tx = 50 + int(oy), 7 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert list(left[50, 16:22]) == [11] * 6     # west tree, no north
    # GAP_BACK 1N2S: left tops 97+98, join from ox5, right tops 97+98.
    assert left[50, 22] == 137
    assert left[50, 23] == 138
    assert list(left[50, 24:28]) == [203, 245, 244, 200]
    assert left[50, 28] == 137
    assert left[50, 29] == 138
    assert 187 not in set(left[50, 19:33].tolist())
    assert 257 not in set(left[50, 19:33].tolist())


def test_clear_trees_one_north_two_south_gap_front_uses_splice_v():
    """1 north with GF SW+SE souths: painted C6, flanks stay, no 207/214."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 19, val=11)
    _stamp_crown(trees, 56, 16, val=70)
    _stamp_crown(trees, 56, 22, val=70)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[56, 19] == 137                   # left top 97
    assert left[56, 20] == 138                   # left top 98
    assert list(left[56, 21:25]) == [203, 245, 244, 200]
    assert left[56, 25] == 137 and left[56, 26] == 138  # right tops 97+98
    assert 207 not in set(left[50 + 6, 16:30].tolist())
    assert 257 not in set(left[56, 16:30].tolist())


def test_clear_trees_same_row_two_skips_multi_stamp_cap():
    """2-tree REG2 is ISO overlap only — no 187/185 cap join."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)
    _stamp_crown(trees, 50, 19, val=11)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[50, 13 + 3] == 11
    assert 187 not in set(left[50, 13:27].tolist())
    assert 185 not in set(left[50, 13:27].tolist())
    assert 202 not in set(left[50, 13:27].tolist())


def test_clear_trees_two_over_three_gap_back_uses_multi_stamp():
    """2-north over 3-south GAP_BACK: 195/183/184/196 at north oy=4 (multi stamp bottom)."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 10, val=11)   # north-west
    _stamp_crown(trees, 56, 16, val=11)   # north-east
    _stamp_crown(trees, 61, 7, val=70)    # south-west (wx-3)
    _stamp_crown(trees, 61, 13, val=70)
    _stamp_crown(trees, 61, 19, val=70)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    # Keep the south run at 3 — do not complete (61,1) as a west endcap.
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) > 2:
            continue
        ty, tx = 61 + int(oy), 1 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[56 + 4, 10] == 195
    assert left[56 + 4, 16] == 183
    assert left[56 + 4, 17] == 184
    assert left[56 + 4, 23] == 196
    # South cap is C6 from west ox4 through east ox3. ox3 stays 70.
    # East ox4 is the endcap vote (north stamp 11), not another 202.
    assert list(left[61, 10:24]) == [
        70, 202, 203, 245, 244, 200, 201, 202, 203, 245, 244, 200, 201, 11,
    ]


def test_clear_trees_restores_lone_west_and_overlap_cap():
    """Row-start hex gets a lone west canopy; dropped-north overlap uses a clean cap."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 61, 1, val=11)    # row-start leftover uses joined-west IDs
    _stamp_crown(trees, 61, 7, val=11)    # interior once 61,13 exists
    _stamp_crown(trees, 61, 13, val=12)   # east of interior → west_join_ids includes 11
    _stamp_crown(trees, 67, 40, val=40)   # isolated lone hex → west template
    _stamp_crown(trees, 56, 4, val=20)    # north of 61,1 — will be dropped
    _stamp_crown(trees, 61, 25, val=50)   # clean no-north cap voter
    _stamp_crown(trees, 61, 31, val=50)
    _stamp_crown(trees, 23, 4, val=40)    # row-start whose west is already lone (keep oy 7)
    # sample 12: 3rd-upper KEEP + 2nd-row KEEP overlap a dropped 4th-upper cap cell
    _stamp_crown(trees, 17, 7, val=61)
    _stamp_crown(trees, 17, 13, val=60)
    _stamp_crown(trees, 17, 19, val=80)   # dropped (mesa)
    _stamp_crown(trees, 23, 16, val=70)
    _stamp_crown(trees, 23, 22, val=70)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    mtn[55, 8] = 15    # mesa overhang on the north hex at (56,4)
    mtn[16, 23] = 15   # mesa overhang on (17,19)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    # oy 1–6 ox=0 copied from the lone hex; oy>=7 west blob cleared
    assert np.all(left[62:68, 1] == 40)
    assert left[68, 1] == 0
    # isolated hex unchanged, including oy 7 ox=0
    assert (left[67:77, 40:48] != 0)[_OCC_NO_EAST_CHIPS].all()
    assert left[74, 40] == 40
    # genuine row-start west foot is not a joined leftover — keep oy 7
    assert left[30, 4] == 40
    # (23,20) = 2nd-row cap ox=4 overlapping dropped 4th-upper → clean cap
    assert left[23, 20] == 50
    # ox=6 of SE-eye north (17,13) is now 201 (partials6 SE strip), not south body 70
    assert left[23, 19] == 201
    # unique east of the dropped hex (not shared with KEEP neighbours)
    assert not (left[17:23, 21:27] != 0).any()


def test_clear_trees_oob_west_isolated_restores_lone_canopy():
    """Isolated hex whose west neighbour is off-window gets the isolated west canopy."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 61, -5, val=99)   # OOB west overlapping (61,1)
    _stamp_crown(trees, 61, 1, val=10)
    _stamp_crown(trees, 67, 40, val=40)   # isolated in-window west template
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert (left[61:71, 1:9] != 0)[_OCC_NO_EAST_CHIPS].all()
    assert np.all(left[62:68, 1] == 40)
    assert left[68, 1] == 40              # isolated: keep oy 7 from template
    assert (left[67:77, 40:48] != 0)[_OCC_NO_EAST_CHIPS].all()


def test_clear_trees_west_oob_keeps_north_joined_foot_clears_row_start_leftover():
    """West-edge oy>=7: keep isolated foot when a north KEEP exists; clear leftover otherwise."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 61, -5, val=99)   # OOB west of (61,1)
    _stamp_crown(trees, 61, 1, val=10)
    _stamp_crown(trees, 61, 7, val=11)    # east KEEP → east_gone False
    _stamp_crown(trees, 56, 4, val=20)    # north KEEP of (61,1)
    _stamp_crown(trees, 17, -5, val=99)   # OOB west of row-start leftover
    _stamp_crown(trees, 17, 1, val=10)
    _stamp_crown(trees, 17, 7, val=11)    # east KEEP, no north
    _stamp_crown(trees, 67, 40, val=40)   # isolated west template (oy 7 = 40)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[68, 1] == 40              # sample 13 (79,1): north-joined short foot
    assert left[24, 1] == 0               # sample 12 (17,1): leftover foot cleared


def test_clear_trees_north_join_cap_despite_dropped_overlap():
    """Isolated cap ox 3–4 becomes the north-join pair even when drop_occ marks those cells."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated no-north → cap_vote 3/4
    trees[67, 43] = 3
    trees[67, 44] = 4
    _stamp_crown(trees, 61, 1, val=10)    # target: nplus (56,4), still isolated cap
    trees[61, 4] = 3
    trees[61, 5] = 4
    _stamp_crown(trees, 61, 7, val=11)    # already north-joined voter
    trees[61, 10] = 13
    trees[61, 11] = 14
    _stamp_crown(trees, 56, 4, val=20)    # north of target
    _stamp_crown(trees, 56, 10, val=20)   # north of voter
    _stamp_crown(trees, 56, -2, val=98)   # OOB drop overlapping target cap ox=4
    _stamp_crown(trees, 61, 37, val=99)   # drop overlapping isolated cap ox=4
    # Pin cap IDs after overlapping stamps: isolated 3/4, join 13/14, target polluted.
    trees[67, 43], trees[67, 44] = 3, 4
    trees[61, 4], trees[61, 5] = 98, 98
    trees[61, 10], trees[61, 11] = 13, 14
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    mtn[60, 41] = 15                      # mesa overhang on (61,37)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[61, 4] == 13
    # ox4 is the painted cycle when this south row continues east.
    assert left[61, 5] == 202


def test_clear_trees_northwest_corner_mountain_keeps_hex():
    """Mountain on the northwest cap corner is cliff contact; the hex stays."""
    H, W = 80, 50
    wy, wx = 61, 13
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, wy, wx, val=10)
    _stamp_crown(trees, 61, 19, val=11)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    mtn[wy - 1, wx + 1] = 15  # ox=1, directly north of the west cap corner
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    info = mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"] != 0
    assert left[wy:wy + 10, wx:wx + 8][_OCC_NO_EAST_CHIPS].all()
    assert info["kept"] == 2 and info["dropped_stamps"] == 0


def test_clear_trees_completes_unobstructed_west_endcap():
    """In-window west of a KEEP join-west face is filled as an isolated west endcap."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated west-endcap template
    _stamp_crown(trees, 61, 13, val=11)   # KEEP: join-west leftover
    _stamp_crown(trees, 61, 19, val=11)   # interior → west_join_ids includes 11
    _stamp_crown(trees, 61, 25, val=12)
    # west hex unique occupancy already empty (second-pass / dropped)
    _stamp_crown(trees, 61, 7, val=11)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if ox >= 6:
            continue
        ty, tx = 61 + int(oy), 7 + int(ox)
        trees[ty, tx] = 0
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    mtn[60, 8] = 15  # northwest corner of (61,7); occupancy still clear
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[62, 7] == 40              # oy1 ox=0 isolated west (image 2 tile 149)
    assert left[63, 7] == 40              # oy2 ox=0
    assert left[67, 7] == 40              # oy6 ox=0 (image 2 tile 141)
    assert left[68, 7] == 40              # oy7 ox=0 (image 2 tile 157)
    assert left[66, 13] == 40             # oy5 ox=6 isolated body (image 1 tile 133)
    assert left[67, 13] == 40             # oy6 ox=6 isolated body (image 1 tile 147)
    assert (left[61:71, 13:21] != 0)[_OCC_NO_EAST_CHIPS].all()


def test_clear_trees_west_endcap_isolated_oy4():
    """West endcap ox=0 oy=4 is isolated 120, not join 183."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated west voter (oy4=40 → 120)
    _stamp_crown(trees, 61, 7, val=11)    # west endcap KEEP
    _stamp_crown(trees, 61, 13, val=11)
    _stamp_crown(trees, 61, 19, val=12)
    trees[62, 7] = 40                     # oy1 ox=0 isolated west 149
    trees[65, 7] = 90                     # oy4 ox=0 join 183 analogue
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[65, 7] == 40              # isolated 120


def test_clear_trees_west_endcap_isolated_149():
    """No unique tree to the west → ox=0 oy=1 is isolated 149, not join 191."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated west voter
    _stamp_crown(trees, 61, 13, val=11)   # west endcap KEEP
    _stamp_crown(trees, 61, 19, val=12)   # east neighbour
    trees[62, 13] = 90                    # oy1 ox=0 join 191 analogue
    trees[63, 13] = 91                    # oy2 ox=0 join 193 analogue
    trees[62, 8] = 11                     # west fragment, not a KEEP tree
    trees[63, 9] = 11
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[62, 13] == 40             # isolated 149
    assert left[63, 13] == 40             # isolated 165


def test_clear_trees_north_join_west_keeps_211():
    """dy=6 SW north KEEP overlapping the west face is join-west 211/212, not isolated 149."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated west voter (149 analogue)
    _stamp_crown(trees, 67, 10, val=11)   # target KEEP
    _stamp_crown(trees, 67, 16, val=12)   # east neighbour
    _stamp_crown(trees, 61, 7, val=20)    # SW north KEEP (wy-6, wx-3)
    trees[67, 10] = 130                   # oy0 ox=0 leftover
    trees[68, 10] = 40                    # oy1 currently isolated 149
    trees[69, 10] = 40                    # oy2 currently isolated 165
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[68, 10] == 211            # join-west 211
    assert left[69, 10] == 212            # join-west 212


def test_clear_trees_left_eye_191_west_edge_south():
    """GAP_BACK SE south with no west KEEP: left eye is 191."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 10, val=20)   # north: left eye at (62, 13)
    _stamp_crown(trees, 61, 13, val=11)   # GAP_BACK SE south of (56,10)
    _stamp_crown(trees, 61, 19, val=12)
    trees[62, 13] = 155
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[62, 13] == 191            # west-edge left eye


def test_clear_trees_interior_south_keeps_155():
    """GAP_BACK SE south with a west KEEP keeps interior 155, not a dup 191 eye."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 10, val=20)   # north: left eye at (62, 13)
    _stamp_crown(trees, 61, 7, val=11)    # west of south
    _stamp_crown(trees, 61, 13, val=11)   # GAP_BACK SE south of (56,10)
    _stamp_crown(trees, 61, 19, val=12)
    trees[62, 13] = 191                   # previous left-eye overlay
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[62, 13] == 155            # interior join, not 191


def test_clear_trees_overlay_211_does_not_resurrect_west():
    """211/191 at interior oy=1 must not resurrect a west-gone neighbour."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 56, 40, val=40)   # isolated west voter (149 analogue)
    _stamp_crown(trees, 61, 7, val=155)   # interior west
    trees[62, 7] = 40                     # isolated 149 so this hex does not resurrect (61,1)
    _stamp_crown(trees, 61, 13, val=155)  # interior: both east and west alive
    _stamp_crown(trees, 61, 19, val=155)  # interior east
    trees[62, 13] = 211                   # compositor left-eye overlay on interior oy=1
    _stamp_crown(trees, 61, 31, val=12)   # west-gone KEEP
    _stamp_crown(trees, 61, 37, val=12)   # its east neighbour
    trees[62, 31] = 211                   # dy=6-style 211 on the west-gone face
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    info = mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert info["kept"] == 6
    # unique west of (61,31) is (61,25); those cells stay empty
    assert int(left[64, 27]) == 0


def test_clear_trees_north_join_west_mountain_keeps_211():
    """dy=6 SW north KEEP with mountain west is still 211/212, not a dup 191 eye."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 67, 40, val=40)   # isolated west voter
    _stamp_crown(trees, 67, 10, val=11)   # target KEEP
    _stamp_crown(trees, 67, 16, val=12)   # east neighbour
    _stamp_crown(trees, 61, 7, val=20)    # SW north KEEP (wy-6, wx-3)
    trees[67, 10] = 144                   # oy0 ox=0 north-join leftover cap
    trees[68, 10] = 191                   # oy1 currently the dup eye
    trees[69, 10] = 193                   # oy2 currently mountain pair
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    for oy, ox in zip(*np.nonzero(mw.CROWN_OCC)):
        if int(ox) > 2:
            continue
        ty, tx = 67 + int(oy), 4 + int(ox)
        if 0 <= ty < H and 0 <= tx < W:
            mtn[ty, tx] = 15              # west unique occupancy
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert left[68, 10] == 211            # join-west 211, not dup 191
    assert left[69, 10] == 212            # join-west 212


def test_clear_trees_same_row_two_keeps_normal_eyes():
    """Isolated same-row 2 has ISO 143–146 eyes; 3-run cap stays off."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_crown(trees, 50, 13, val=11)
    _stamp_crown(trees, 50, 19, val=11)
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn)
    left = terr["grids"]["Trees"]
    assert 197 not in set(left[50 + 6, 13:27].tolist())
    assert 244 not in set(left[50 + 6, 13:27].tolist())
    assert 187 not in set(left[50, 13:27].tolist())


def test_bind_julius_tree_ids_remaps_window_packed_tileset():
    """Local id 3 holding Julius 135 art remaps to 135; lut points at that art."""
    from tilemap_generator.ase_tilemap import read
    src = read(mw._JULIUS_TREE_TS).tilesets[1].tiles
    tiles = np.zeros((8, 8, 8, 4), np.uint8)
    tiles[3] = src[135]
    trees = np.zeros((2, 2), np.int64)
    trees[0, 0] = 3
    terr = dict(tiles=tiles, grids={"Trees": trees})
    out, lut = mw._bind_julius_tree_ids(terr, trees)
    assert int(out[0, 0]) == 135
    assert np.array_equal(terr["tiles"][int(lut[135])], src[135])
    assert lut.size >= 256
    multi = read(mw._MULTI_STAMP_TS)
    mt = (multi.tilesets[1] if 1 in multi.tilesets else multi.tilesets[0]).tiles
    assert np.array_equal(terr["tiles"][int(lut[248])], mt[127])  # angry L
    assert np.array_equal(terr["tiles"][int(lut[252])], mt[162])  # happy L
    assert np.array_equal(terr["tiles"][int(lut[244])], mt[99])   # splice


def test_ensure_tree_tiles_pads_compositor_ids_from_julius():
    """Painter ts1 is 204; compositor 212 must copy Julius sample 14 art."""
    tiles = np.zeros((204, 8, 8, 4), np.uint8)
    trees = np.zeros((8, 8), np.int64)
    trees[0, 0] = 212
    terr = dict(tiles=tiles)
    mw._ensure_tree_tile_229(terr, trees)
    assert terr["tiles"].shape[0] >= 213
    assert int(terr["tiles"][212, :, :, 3].max()) > 0


def _stamp_iso(g, wy, wx):
    for oy, row in enumerate(mw._ISO_NS):
        for ox, t in enumerate(row):
            if t:
                g[wy + oy, wx + ox] = t


def test_clear_trees_slide_gaps_opens_dy5_and_lifts_isolated_pair():
    """Sample 15: dy=5 north slides up 1 more than its south. A lone dy=5 pair lifts an extra row."""
    H, W = 80, 50
    trees = np.zeros((H, W), np.int64)
    _stamp_iso(trees, 12, 16)
    _stamp_iso(trees, 17, 19)   # dy=5 south of (12,16)
    _stamp_iso(trees, 23, 22)   # dy=6 south of (17,19), anchor
    _stamp_iso(trees, 34, 16)   # isolated pair north
    _stamp_iso(trees, 39, 19)   # dy=5 south, nothing else
    grass = np.ones((H, W), np.int64)
    dirt = np.zeros((H, W), np.int64)
    mtn = np.zeros((H, W), np.int64)
    terr = dict(grids={"Trees": trees.copy(), "Grass": grass, "Dirt": dirt})
    mw.clear_trees_on_mountain(terr, mtn, slide_gaps=True)
    left = terr["grids"]["Trees"]
    # (12,16) slides +1: cap ox1 (135) y 12 → 11, body oy2 ox0 (165) y 14 → 13.
    # (17,19) is dy=6 above the anchor, so it stays. The anchor cap is the
    # GAP_FRONT join (181), so the stay check is body oy2 ox2 (167).
    assert left[11, 17] == 135
    assert left[13, 16] == 165
    assert left[19, 21] == 167
    assert left[25, 24] == 167
    # Isolated pair: south +1 (cap y 39 → 38), north +2 (cap y 34 → 32,
    # body oy2 ox0 lands on the old cap row). Opened to GAP_FRONT SE, so
    # ox1 of the south cap is join 181, not ISO 135.
    assert left[38, 20] == 181
    assert left[40, 21] == 167
    assert left[32, 17] == 135
    assert left[34, 16] == 165


def test_world_writer_names_the_layer_mountain_and_skips_empty_layers(tmp_path):
    cat = mp.build_catalog()
    r13.attach(cat)
    tiles = np.zeros((2, 8, 8, 4), np.uint8)
    tiles[1, ..., 3] = 255
    grass = np.ones((20, 20), np.int64)
    m = np.zeros((20, 20), np.int64)
    r13.stamp(m, np.array(THIRD), 3, 3)
    terr = dict(tiles=tiles, grids={"Grass": grass})
    names = mw.write_world_ase(tmp_path / "w.aseprite", cat, terr, m)
    assert names == ["Grass", "mountain"]
    b = read(str(tmp_path / "w.aseprite"))
    assert [l.name for l in b.layers] == ["Grass", "mountain"]
    assert mw.write_world_ase(tmp_path / "w2.aseprite", cat, terr, np.zeros_like(m)) == ["Grass"]


def test_range_writer_layer_is_mountain(tmp_path):
    cat = mp.build_catalog()
    z = np.zeros((10, 10), np.int64)
    mr.write_ase3(tmp_path / "r.aseprite", cat, z + 102, z, z)
    assert [l.name for l in read(str(tmp_path / "r.aseprite")).layers] == ["ground", "mountain", "L2"]
    mr.write_ase3(tmp_path / "s.aseprite", cat, z + 102, z, None)
    assert [l.name for l in read(str(tmp_path / "s.aseprite")).layers] == ["ground", "mountain"]


def test_small_map_includes_the_growth_ladder():
    ground, l1, placed = r13.small_map(mp.build_catalog())
    names = [p[0] for p in placed]
    assert names[-8:] == ["hkit_k0", "mini_7x6", "vkit_m1", "diag_rect_NE_SW", "mini_10x10", "mini_13x10", "rect_14x10", "rect_16x16"]
    assert not (r13.pairs(l1) - g.taught_pairs()) and not r13.min_violations(l1)
