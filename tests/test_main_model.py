import numpy as np

from tilemap_generator import main_model as mm
from tilemap_generator import main_parts as mp
from pathlib import Path

MODEL = Path(mp.__file__).with_name(mm.MODEL_NAME)


def test_model_pass_is_legal_and_deterministic():
    P = mm.load_model(MODEL)
    P["tau"] = 0.5  # permissive on purpose: rules must still hold
    cat = mp.build_catalog()
    for seed in (5000, 5001, 5002):
        a = mp.generate(cat, seed)
        b = mp.generate(cat, seed, model=P)
        c = mp.generate(cat, seed, model=P)
        assert np.array_equal(b["l1"], c["l1"])
        diff = a["l1"] != b["l1"]
        assert int(diff.sum()) == b["l1_model_changes"]
        # walkable cells that survive keep the 3-wide phase
        ys, xs = np.where(np.isin(b["l1"], mm.WALK))
        for y, x in zip(ys, xs):
            assert b["l1"][y, x] == mm.WALK[(x + y) % 3] or a["l1"][y, x] == b["l1"][y, x]
        # only swaps he made in the training fixes
        gn, on = mm.norm_ids(a["l1"]), mm.norm_ids(b["l1"])
        assert P["allow"][gn[diff], on[diff]].all()
        # no new walkable slivers thinner than 3
        assert mm._thin(np.isin(b["l1"], mm.WALK)).sum() <= mm._thin(np.isin(a["l1"], mm.WALK)).sum()


def test_numpy_forward_is_a_distribution():
    P = mm.load_model(MODEL)
    ids = np.zeros((10, 12), dtype=np.int64)
    ids[3:7, 3:9] = 15
    p = mm.forward_np(P, ids)
    assert p.shape == (mm.NV, 10, 12)
    assert np.allclose(p.sum(axis=0), 1.0, atol=1e-4)
