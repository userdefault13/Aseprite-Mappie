"""Round 12: Julius's t193 hand edit of the seed-1057 forest + lake range map."""
import numpy as np
import pytest

from tilemap_generator import main_parts as mp
from tilemap_generator import main_range as mr
from tilemap_generator import main_t193 as m193
from tilemap_generator import main_topo as mt

FLAT = {15, 16, 101}


@pytest.fixture(scope="module")
def cat():
    return mp.build_catalog()


@pytest.fixture(scope="module")
def r1057(cat):
    return mr.fill_range(cat, mt.generate_range_topo(1057, (700, 700)), 1057)


def test_loader_is_load_only_and_ids_exist(cat):
    d = m193.load_t193()
    n1, n2 = cat.ase.tilesets[0].tiles.shape[0], cat.ase.tilesets[1].tiles.shape[0]
    for layer, n in (("L1", n1), ("L2", n2)):
        assert d["patches"][layer]
        for q in d["patches"][layer]:
            assert q["fixed"].max() < n and q["ctx"].max() < n
            assert q["chg"].sum() == q["n"] > 0
        assert all(0 <= a < n and 0 <= b < n and k in "HVDA" for (k, a, b) in d["pairs"][layer])
    assert d["not_learned"]


def test_south_clear_lifts_u_blocks_off_the_l1_south_face(r1057):
    # Julius lifted both "u_west_NS_right_out" blocks of seed 1057 by 3 rows (263 -> 260, 297 -> 294)
    ys = {(u["name"], u["x"]): u["y"] for u in r1057["u_placed"]}
    assert ys[("u_west_NS_right_out", 166)] == 260 and ys[("u_west_NS_right_out", 572)] == 294
    l1, l2 = r1057["l1"], r1057["l2"]
    for u in r1057["u_placed"]:
        if "continue" in u["name"]:
            continue
        y0, x0, h, w = u["y"], u["x"], u["h"], u["w"]
        for x in range(x0, x0 + w):
            col2 = np.nonzero(l2[y0:y0 + h, x])[0]
            if not len(col2):
                continue
            bottom = y0 + int(col2.max())
            # the L2 south face bottom is never on or directly above an L1 south-face row
            face = np.nonzero(~np.isin(l1[bottom:, x], list(FLAT)) & (l1[bottom:, x] != 0))[0]
            if len(face) and l1[bottom, x] != 0:
                assert face[0] >= 2, (u["name"], x, bottom)


def test_south_clear_helper_shortens_only_the_south_side():
    occ = np.zeros((12, 5), bool)
    occ[2:10] = True
    out = mr.south_clear(occ, 3)
    assert out[2:7].all() and not out[7:].any() and not out[:2].any()


def test_patches_replay_exactly_on_seed_1057_only(cat, r1057):
    done = r1057["t193"]
    assert sorted(p["id"] for p in done["L1"]) == ["r3_nw_bevel_shift_filled", "r5_south_face_extension", "r6_oct_east_l1", "r6_oct_west_l1"]
    assert sorted(p["id"] for p in done["L2"]) == ["r2_east_wall_jog", "r4_nw_chamfer", "r6_oct_cap"]
    other = mr.fill_range(cat, mt.generate_range_topo(1058, (700, 700)), 1058)
    assert other["t193"] == {"L1": [], "L2": []}
    # a pinned patch never fires on the periodic walls elsewhere in the same map
    assert len({(p["y"], p["x"]) for p in done["L1"] + done["L2"]}) == 7


def test_edited_cells_match_his_file_ids_and_stay_off_l1_inside_l2_mixing(r1057):
    # the replayed L1 windows hold only tileset-0 ids and the L2 windows only tileset-1 ids (no cross-layer mixing)
    d = m193.load_t193()
    l1, l2 = r1057["l1"], r1057["l2"]
    for p in r1057["t193"]["L1"]:
        q = next(q for q in d["patches"]["L1"] if q["id"] == p["id"])
        h, w = q["chg"].shape
        win = l1[p["y"]:p["y"] + h, p["x"]:p["x"] + w]
        assert (win[q["chg"]] == q["fixed"][q["chg"]]).all()
    for p in r1057["t193"]["L2"]:
        q = next(q for q in d["patches"]["L2"] if q["id"] == p["id"])
        h, w = q["chg"].shape
        win = l2[p["y"]:p["y"] + h, p["x"]:p["x"] + w]
        assert (win[q["chg"]] == q["fixed"][q["chg"]]).all()


def test_region3_holes_are_filled_with_phase_and_legal_stub_fix(r1057):
    """Julius moved the NW bevel (intended) and left 12 empty cells; we fill them and the leftover stubs."""
    l1 = r1057["l1"]
    trio = (15, 16, 101)
    holes = [(y, x) for y in range(373, 376) for x in range(542, 546)]
    assert all(l1[y, x] == trio[(x + y) % 3] for y, x in holes)
    assert (l1[373, 546], l1[374, 546], l1[375, 546], l1[375, 547]) == (16, 101, 15, 38)
    assert "r3_nw_bevel_shift_filled" in [p["id"] for p in r1057["t193"]["L1"]]
    # the plateau in that window has no grass holes
    assert (l1[373:376, 542:546] != 0).all()
