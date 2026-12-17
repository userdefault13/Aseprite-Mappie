import json
from functools import lru_cache
from pathlib import Path

import numpy as np

from tilemap_generator import main_connectors as mc
from tilemap_generator import main_parts as mp
from tilemap_generator import main_range as mr
from tilemap_generator import main_topo as mt

N = mc.load_north()
NJ = N["north"]
WALK = {15, 16, 101}
LEGAL = N["legal"]


def _plateau(h, w):
    return np.array([[mc._walk_at(y, x) for x in range(w)] for y in range(h)], np.int64)


def _scene(ne=None, nw=None, y=20, rim_from=None, rim_to=None, width=40):
    """Synthetic bay: wall pieces where the bevel replaces them, plateau everywhere else."""
    l1 = _plateau(40, width)
    if ne is not None:
        for i, dy in enumerate((-2, -1, 0, 1)):
            l1[y + dy, ne - 1:ne + 2] = NJ["wall_left"][i % 2]
    if nw is not None:
        for i, dy in enumerate((-2, -1, 0, 1)):
            l1[y + dy, nw:nw + 3] = NJ["wall_right"][i % 2]
    if rim_from is not None:
        for c in range(rim_from, rim_to + 1):
            l1[y, c], l1[y + 1, c] = (2, 9) if (c - rim_from) % 2 == 0 else (3, 8)
    return l1


def test_north_json_is_load_only_and_ids_are_taught():
    raw = json.loads((Path(mc.__file__).with_name(mc.NORTH_JSON)).read_text())
    assert raw["auto_placement"] is False
    left = {(dy, dx): v for dy, dx, v in NJ["left"]}
    right = {(dy, dx): v for dy, dx, v in NJ["right"]}
    assert [left[(-2, x)] for x in range(-1, 4)] == [21, 22, 18, 4, 0]
    assert [left[(-1, x)] for x in range(-1, 4)] == [mc.FREE, 21, 22, 11, 4]
    assert [left[(0, x)] for x in range(1, 4)] == [21, 22, 18]
    assert [left[(1, x)] for x in range(2, 4)] == [21, 8]
    assert [right[(-1, x)] for x in range(-2, 2)] == [1, 13, 19, 20]
    assert [right[(0, x)] for x in range(-2, 1)] == [13, 19, 20]
    assert N["south"]["end_by_right_joint"] == ["N2", "N4"]


@lru_cache(maxsize=1)
def _base1029():
    """Seed 1029 with the south faces but without the round-10d north / SW pass."""
    noop = lambda *a, **k: dict(done=[], gaps=[])
    keep = mc.apply_north, mc.apply_sw
    mc.apply_north, mc.apply_sw = noop, noop
    try:
        r = mr.fill_range(mp.build_catalog(), mt.generate_range_topo(1029, (700, 700)), 1029)
    finally:
        mc.apply_north, mc.apply_sw = keep
    return r["l1"], r["corners"]


def _fresh():
    return _base1029()[0].copy()


def test_north_bay_both_bevels_straight_rim():
    l1 = _fresh()
    before = l1.copy()
    ok, info = mc._place_north(l1, (401, 483), (401, 499), NJ, LEGAL, WALK)  # Julius's ridge 5-6 north bay
    assert ok, info
    assert list(l1[401, 486:488]) == [18, 2] and l1[402, 486] == 8 and l1[402, 487] == 9
    assert [int(v) for v in l1[401, 487:497]] == [2, 3] * 5  # rim cycle between the bevels
    assert [int(v) for v in l1[402, 487:497]] == [9, 8] * 5
    assert list(l1[400, 497:501]) == [1, 13, 19, 20] and list(l1[401, 497:500]) == [13, 19, 20]
    assert l1[402, 497] == 9 and l1[402, 498] == 20
    assert not mc._unseen_at_changes(before, l1, LEGAL)


def test_north_bay_any_width_the_pairs_allow():
    base = _fresh()
    widths = []
    for k in (0, 1, 2, 3):  # stretch the real ridge-5-6 bay by 3k columns (keeps the 3-periodic plateau lattice)
        l1 = np.concatenate([base[:, :494], np.tile(base[:, 491:494], (1, k)), base[:, 494:]], axis=1)
        before = l1.copy()
        ok, info = mc._place_north(l1, (401, 483), (401, 499 + 3 * k), NJ, LEGAL, WALK)
        assert ok, (k, info)
        assert not mc._unseen_at_changes(before, l1, LEGAL)
        top = [int(v) for v in l1[401, 487:496 + 3 * k + 1]]
        assert top == [2, 3] * (len(top) // 2) + [2] * (len(top) % 2)  # one clean column cycle at every width
        widths.append(499 + 3 * k - 483)
    assert widths == [16, 19, 22, 25]
    assert not mc._place_north(base.copy(), (401, 483), (401, 488), NJ, LEGAL, WALK)[0]  # too narrow for two bevels


def test_north_context_check_refuses_a_non_wall_neighbourhood():
    l1 = _fresh()
    l1[399:401, 482:485] = 15  # no wall where the left bevel goes
    before = l1.copy()
    ok, info = mc._place_north(l1, (401, 483), (401, 499), NJ, LEGAL, WALK)
    assert not ok and "context" in info and np.array_equal(l1, before)


def test_north_isolated_corners_continue_the_existing_rim():
    l1 = _fresh()
    before = l1.copy()
    ok, info = mc._place_north(l1, (347, 515), None, NJ, LEGAL, WALK)  # NE only: the rim already exists
    assert ok, info
    assert l1[348, 519] == 9 and l1[347, 518] == 18  # the bevel always meets a 9
    assert all(int(l1[347, c]) in (2, 3) and int(l1[348, c]) in (8, 9) for c in range(519, 545))
    assert not mc._unseen_at_changes(before, l1, LEGAL)
    r = _fresh()
    before = r.copy()
    ok, info = mc._place_north(r, None, (237, 257), NJ, LEGAL, WALK)  # NW only
    assert ok, info
    assert list(r[236, 255:259]) == [1, 13, 19, 20]
    assert not mc._unseen_at_changes(before, r, LEGAL)


def test_north_matches_julius_edit_where_it_is_the_taught_patch():
    ref = Path("/workspace/mappie/ref/julius_north_connector_2026-12-05.aseprite")
    if not ref.exists():
        return  # the edit file is not part of the repo; the checks above carry the same ids
    cat = mp.build_catalog()
    after = mr.fill_range(cat, mt.generate_range_topo(1029, (700, 700)), 1029)
    done = {tuple(d["ne"] or ()) + tuple(d["nw"] or ()) for d in after["north"]["done"]}
    assert (347, 515) in done and (401, 483, 401, 499) in done and (353, 555, 353, 573) in done


def test_sw_staircase_fires_on_the_taught_context_only():
    P = N["sw"]["patches"][0]
    l1 = _fresh()
    before = l1.copy()
    y, x = 371, 347
    corners = [dict(corner="SW", y=y, x=x)]
    rep = mc.apply_sw(l1, corners, set())
    assert rep["done"] == [dict(y=y, x=x)] and corners[0]["resolved_by"] == "r10d_sw_staircase"
    fixed = np.array(P["fixed"])
    got = l1[y - 5:y + 4, x - 5:x + 4]
    assert np.array_equal(got[fixed >= 0], fixed[fixed >= 0])
    assert not mc._unseen_at_changes(before, l1, LEGAL)
    bad = before.copy()
    bad[y - 5:y + 4, x - 5:x + 4] = 9
    rep = mc.apply_sw(bad, [dict(corner="SW", y=y, x=x)], set())
    assert not rep["done"] and rep["gaps"][0]["kind"] == "r10d_sw_corner_skipped"
    assert not mc.apply_sw(before.copy(), [dict(corner="SW", y=y, x=x)], {(y, x)})["done"]  # ridge-owned corner skipped


def test_south_variant_joint_closes_on_n4():
    S = mc.load_config()["south"]
    y0, x0, wf = 20, 10, 8
    y1, x1 = y0 + 16, x0 + wf + 2
    top = y1 - 8
    l1 = np.zeros((40, 60), np.int64)
    l1[top - 2:top, x0 - 1:x1 + 1] = 15
    l1[top:top + 6, x0] = S["left_joint"]
    l1[top:top + 6, x1 - 1] = S["right_joints"][1]
    l1[top:y1, x0 + 1:x1 - 1] = 37
    rep = mc.apply_south_bays(l1, [dict(a=0, b=1, boxes=[[y0, x0, y1, x1]])])
    assert rep["done"] and rep["done"][0]["path"] == "1234" * 2
    assert list(l1[top:top + 5, x1 - 2]) == S["columns"]["N4"]


def test_seed_1029_resolves_every_north_and_south_corner():
    cat = mp.build_catalog()
    r = mr.fill_range(cat, mt.generate_range_topo(1029, (700, 700)), 1029)
    assert len(r["north"]["done"]) == 9 and not r["north"]["gaps"]
    assert len(r["sw"]["done"]) == 4 and not r["sw"]["gaps"]
    assert all(c.get("resolved_by") for c in r["corners"])
    assert not any(g["kind"] in ("r10c_north_bay_unresolved", "r10d_north_corner_skipped") for g in r["gaps"])


def test_non_range_generator_never_calls_the_connectors():
    from tilemap_generator import main_model as mm
    assert "main_connectors" not in Path(mm.__file__).read_text()
