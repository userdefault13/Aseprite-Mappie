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
