import shutil
from pathlib import Path

import numpy as np
import pytest

from tilemap_generator import ase_tilemap as at
from tilemap_generator import main_parts as mp
from tilemap_generator import main_range as mr
from tilemap_generator import main_topo as mt
from tilemap_generator import main_world as mw


def _synthetic(h=700, w=700):
    """One big cliff block mid-map (L1 plateau + a few L2 cells)."""
    l1 = np.zeros((h, w), np.int64)
    l2 = np.zeros((h, w), np.int64)
    l1[300:420, 180:520] = 15
    l2[330:360, 250:300] = 7
    return l1, l2


def _nb8(m):
    p = np.pad(m, 1)
    return [p[1 + dy:1 + dy + m.shape[0], 1 + dx:1 + dx + m.shape[1]] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]


def test_plan_is_seeded_and_keeps_grass_margin_to_every_cliff_cell():
    l1, l2 = _synthetic()
    a = mw.plan_terrain(l1, l2, 5)
    b = mw.plan_terrain(l1, l2, 5)
    c = mw.plan_terrain(l1, l2, 6)
    assert np.array_equal(a["grid"], b["grid"]) and not np.array_equal(a["grid"], c["grid"])
    g = a["grid"]
    assert (g != "G").sum() > 1000
    assert mw.clearance(g, a["occ"]) >= mw.M_FOREST + 1  # no tree nearer than the margin
    lake = np.isin(g, list("L~`"))
    assert lake.any() and not (mw.dilate(a["occ"], mw.M_LAKE) & lake).any()  # bank + water keep the wider margin
    forest = np.isin(g, list("FT"))
    assert forest.any() and not (mw.dilate(a["occ"], mw.M_FOREST) & forest).any()
    assert not (mw.dilate(lake, mw.FOREST_LAKE) & forest).any()  # trees never touch the bank
    assert not np.isin(g[:mw.EDGE], list("L~`FT")).any() and not np.isin(g[:, :mw.EDGE], list("L~`FT")).any()


def test_lakes_are_organic_with_a_bank_ring_and_no_water_touching_grass():
    l1, l2 = _synthetic()
    p = mw.plan_terrain(l1, l2, 11)
    g = p["grid"]
    lake = np.isin(g, list("L~`"))
    lab, n = mw._label(lake, eight=False)
    assert n == p["counts"]["lakes"] >= 5
    for i in range(1, n + 1):
        ys, xs = np.nonzero(lab == i)
        fill = len(ys) / ((ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1))
        assert 0.35 < fill < 0.86  # a box or a plain ellipse-of-boxes would sit at 1.0 / 0.78+; these are lobed
    water = np.isin(g, list("~`"))
    grass_nb = sum(((n == "G") for n in _nb8(g)))
    assert not (water & (grass_nb > 0)).any()  # water is always inside a bank ring


def test_forest_has_clusters_belts_and_foothill_patches():
    l1, l2 = _synthetic()
    p = mw.plan_terrain(l1, l2, 11)
    assert p["counts"]["forest_patches"] >= 8 and p["counts"]["forest_cells"] > 2000
    assert p["counts"]["foothill_forest_patches"] >= 1
    f = np.isin(p["grid"], list("FT"))
    assert (p["grid"] == "F").sum() > (p["grid"] == "T").sum() > 0
    ys, xs = np.nonzero(mw.dilate(p["occ"], mw.M_FOREST + 3) & f)
    assert len(ys)  # something stands in the foothill band


def test_seed_1057_range_plan_clear_of_cliffs():
    cat = mp.build_catalog()
    r = mr.fill_range(cat, mt.generate_range_topo(1057, (700, 700)), 1057)
    p = mw.plan_terrain(r["l1"], r["l2"], 1057)
    assert p["counts"]["lakes"] >= 6 and p["counts"]["forest_patches"] >= 10
    assert mw.clearance(p["grid"], p["occ"]) >= mw.M_FOREST + 1


def test_write_world_ase_roundtrip_has_three_tilesets_and_no_empty_layer(tmp_path):
    cat = mp.build_catalog()
    H = W = 12
    l1 = np.zeros((H, W), np.int64)
    l1[2:5, 2:5] = 15
    l2 = np.zeros((H, W), np.int64)
    l2[3, 3] = 9
    tiles = np.zeros((4, 8, 8, 4), np.uint8)
    tiles[1:, ..., 3] = 255
    tiles[2, ..., 0] = 200
    grids = {n: np.zeros((H, W), np.int64) for n, _ in mw.LAYER_SOURCES}
    grids["lake"][8:10, 8:10] = 1
    grids["forest"][8, 2] = 2  # 'lake bank' stays empty -> must not be written
    terrain = dict(tiles=tiles, grids=grids)
    out = tmp_path / "w.aseprite"
    layers = mw.write_world_ase(out, cat, np.full((H, W), 102, np.int64), l1, l2, terrain)
    assert layers == ["ground", "lake", "forest", "mountain", "L2"]
    b = at.read(str(out))
    assert [l.name for l in b.layers] == layers and sorted(b.tilesets) == [0, 1, 2]
    assert b.tilesets[2].tiles.shape == (4, 8, 8, 4)
    got = {b.layers[c.layer].name: np.asarray(c.ids) for c in b.cels}
    assert all(v.any() for v in got.values())
    assert np.array_equal(got["lake"], grids["lake"]) and np.array_equal(got["mountain"], l1)
    assert {l.name: l.tileset_id for l in b.layers}["lake"] == 2


def _aseprite():
    return shutil.which("aseprite") or (str(Path.home() / ".local/bin/aseprite") if (Path.home() / ".local/bin/aseprite").exists() else None)


@pytest.mark.skipif(_aseprite() is None or not (Path(mw.__file__).resolve().parents[2] / "examples" / "trees.aseprite").exists(),
                    reason="needs Aseprite + the repo terrain sheets")
def test_painter_output_is_cut_into_8px_quarter_tiles_and_stays_inside_the_plan():
    root = Path(mw.__file__).resolve().parents[2]
    grid = np.full((40, 50), "G", dtype="<U1")
    yy, xx = np.mgrid[0:40, 0:50]
    d = ((yy - 20) / 7.0) ** 2 + ((xx - 14) / 9.0) ** 2
    grid[d < 1.3] = "L"
    grid[d < 0.85] = "~"
    grid[d < 0.35] = "`"
    grid[(yy > 6) & (yy < 16) & (xx > 38) & (xx < 48)] = "F"
    t = mw.paint_terrain(grid, 3, root, (80, 100))
    assert t["tiles"].shape[1:] == (8, 8, 4) and not t["tiles"][0].any() and t["painted_crops"] == 2
    for name, g in t["grids"].items():
        assert g.any(), name
        ys, xs = np.nonzero(g)
        inside = grid[ys // 2, xs // 2] != "G"
        assert inside.all(), name  # nothing is painted on a grass cell
    assert mw.cell_clearance(np.zeros((80, 100), np.int64), np.zeros((80, 100), np.int64), t["grids"]) == 99
    forest_cells = np.nonzero(t["grids"]["forest"])
    assert (grid[forest_cells[0] // 2, forest_cells[1] // 2] == "F").all()


def test_fill_range_does_not_know_about_the_world_mode():
    assert "main_world" not in Path(mr.__file__).read_text().split("def main(")[0]
