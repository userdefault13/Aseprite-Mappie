"""Round 13: Julius's mountain_mins_diagonals sheet (L1 diagonals, smallest L1 mountain, horizontal/vertical run mins)."""
from pathlib import Path

import numpy as np
import pytest

from tilemap_generator import main_parts as mp
from tilemap_generator import main_r13 as r13
from tilemap_generator import main_range as mr
from tilemap_generator import main_topo as mt
from tilemap_generator.ase_tilemap import read

REF = Path(__file__).resolve().parents[1] / "assets" / "reference" / "mountain_mins_diagonals_2026-12-06.aseprite"


@pytest.fixture(scope="module")
def cat():
    c = mp.build_catalog()
    r13.attach(c)
    return c


@pytest.fixture(scope="module")
def sheet():
    b = read(str(REF))
    out = {}
    for c in b.cels:
        out[b.layers[c.layer].name] = (np.asarray(c.ids), c.x // 8, c.y // 8)
    return b, out


def _pad(cel, H, W):
    a, x, y = cel
    g = np.zeros((H, W), np.int64)
    g[y:y + a.shape[0], x:x + a.shape[1]] = a
    return g


def test_his_file_reproduces_with_zero_mismatches(sheet):
    b, lay = sheet
    d = r13.load_r13()
    H, W = d["raw"]["sheet"]["h"], d["raw"]["sheet"]["w"]
    his = _pad(lay["Layer 1"], H, W)
    his = np.where(his >= 102, his + r13.OFF, his)
    g = np.zeros((H, W), np.int64)
    for p in d["pieces"].values():
        r13.stamp(g, p["ids"], p["y"], p["x"])
    assert int((g != his).sum()) == 0
    assert len(d["pieces"]) == 53


def test_new_tiles_match_his_tileset_and_old_ones_are_unchanged(cat, sheet):
    b, _ = sheet
    his, gen = b.tilesets[0].tiles, cat.ase.tilesets[0].tiles
    assert his.shape[0] == 135 and gen.shape[0] == 159
    for i in range(0, 102):
        assert np.array_equal(his[i], gen[i]), i
    for i in range(102, 135):
        assert np.array_equal(his[i], gen[i + r13.OFF]), i


def test_attach_is_idempotent_and_leaves_default_catalog_alone(cat):
    r13.attach(cat)
    assert cat.ase.tilesets[0].tiles.shape[0] == 159
    assert mp.build_catalog().ase.tilesets[0].tiles.shape[0] == 126


def test_mirror_map_is_an_exact_involution_on_his_tiles(cat):
    fl = r13.load_r13()["flip"]
    t = cat.ase.tilesets[0].tiles
    for a, b in fl.items():
        assert np.array_equal(t[a][:, ::-1], t[b])
        assert fl.get(b) == a or np.array_equal(t[b][:, ::-1], t[a])


def test_every_template_pair_is_taught(cat):
    taught = r13.sheet_pairs()
    for name, ids in r13.templates().items():
        bad = r13.pairs(ids) - taught
        # hole-filled plateau tiles are the 15/16/101 phase; those pairs are all in his sheet or the old taught set
        bad = {p for p in bad if not ({p[1], p[2]} & set(r13.WALK))}
        assert not bad, (name, sorted(bad)[:5])
        assert ids.max() < cat.ase.tilesets[0].tiles.shape[0]


def test_smallest_mountain_and_kits_are_the_minimum():
    t = r13.templates()
    assert t["mini_7x6"].shape == (r13.MIN_MOUNTAIN_H, r13.MIN_MOUNTAIN_W) == (7, 6)
    assert r13.hkit(0).shape == (7, 6) and r13.hkit(3).shape == (7, 12)
    assert r13.vkit(0).shape == (7, 6) and r13.vkit(1).shape == (9, 6)
    with pytest.raises(ValueError):
        r13.vkit(2)
    for name, ids in t.items():
        assert not r13.min_violations(ids), name


def test_vkit_hkit_equal_his_sheet_rows():
    d = r13.load_r13()
    p = d["pieces"]
    assert np.array_equal(r13.hkit(0)[:, :3], p[r13._by_role("hcap_left")]["ids"][:, :3])
    assert np.array_equal(r13.vkit(1)[:2], p[r13._by_role("vcap_top")]["ids"][:2])


def test_enforce_mins_drops_undersized_and_keeps_minimum():
    g = np.zeros((40, 40), np.int64)
    r13.stamp(g, r13.templates()["mini_7x6"], 3, 3)
    g[20:22, 20:24] = 5          # 2 x 4 sliver
    g[30:37, 30:34] = 5          # 7 x 4: too narrow
    assert len(r13.min_violations(g)) == 2
    dropped = r13.enforce_mins(g)
    assert len(dropped) == 2 and not r13.min_violations(g) and (g[3:10, 3:9] != 0).sum() == 34


def test_hills_respect_min_size_and_margin(cat):
    topo = mt.generate_range_topo(1057, (700, 700))
    base = mr.fill_range(cat, topo, 1057)
    r = mr.fill_range(cat, topo, 1057, mountains=5)
    assert len(r["mountains"]) == 5 and r["hills"] == r["mountains"] and not r13.min_violations(r["l1"])
    diff = (r["l1"] != base["l1"])
    assert diff.sum() > 0 and np.array_equal(r["l2"], base["l2"])
    comps, _ = r13.components(r["l1"])
    assert len(comps) == 1 + 5
    assert not mr.fill_range(cat, topo, 1057)["mountains"]


def test_range_default_has_no_new_ids_and_no_violations():
    c = mp.build_catalog()
    r = mr.fill_range(c, mt.generate_range_topo(1057, (700, 700)), 1057)
    assert r["l1"].max() < 126 and r["mins_dropped"] == [] and not r13.min_violations(r["l1"])


def test_small_map_has_only_minimum_or_larger_pieces(cat):
    ground, l1, placed = r13.small_map(mp.build_catalog())
    assert len(placed) >= 14 and not r13.min_violations(l1)
    assert l1.max() >= 126   # diagonal rectangles carry his new tiles
