import numpy as np

from tilemap_generator import main_parts as mp
from tilemap_generator import main_range as mr
from tilemap_generator import main_topo as mt


def test_range_topo_one_piece_and_counts():
    t = mt.generate_range_topo(1003, (700, 700))
    _lab, k = mt._components(t["mask"])
    assert k == 1
    assert 5 <= len(t["mountains"]) <= 8
    assert len(t["ridges"]) == len(t["mountains"]) - 1


def test_range_fill_layers_and_families(tmp_path):
    cat = mp.build_catalog()
    t = mt.generate_range_topo(1003, (700, 700))
    r = mr.fill_range(cat, t, 1003)
    assert r["l1"].shape == (700, 700)
    assert (r["l1"] != 0).sum() > 10000 and (r["l2"] != 0).sum() > 0
    assert r["l1"].max() < cat.ase.tilesets[0].tiles.shape[0]
    assert r["l2"].max() < cat.ase.tilesets[1].tiles.shape[0]
    for u in r["u_placed"]:  # U blocks are verbatim
        ids = np.asarray(cat.u_templates[u["name"]]["ids"])
        win = r["l2"][u["y"]:u["y"] + u["h"], u["x"]:u["x"] + u["w"]]
        assert np.array_equal(win[ids != 0], ids[ids != 0])
    p = tmp_path / "r.aseprite"
    mr.write_ase3(p, cat, r["ground"], r["l1"], r["l2"])
    assert p.stat().st_size > 1000
