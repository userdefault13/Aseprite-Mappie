"""Learn Julius's round-6 L2 feathering (seed 6018) as stored-id patches + pixel-exact new tiles.

Inputs : round6 generated per-seed .aseprite + his saved sheet (split into round6/fixed).
Output : main_learned_r6.json  (new file; never overwrites his sheet or the r4 json)

Ids: L2 ids < 1000 are generator-space L2 tileset ids. Ids >= 2000 index `new_tiles`
(pixel-exact tiles he drew/edited).  Pixels are used ONLY to canonicalise his re-indexed
tileset (Aseprite shifted ids) and to carry his new tiles; all rules are stored ids.
"""
import argparse, base64, json, sys
from pathlib import Path
import numpy as np
from . import ase_tilemap as at

WALK_L2 = (202, 203, 204)
NEW_BASE = 2000

# per-seed groups: name -> (changed-cell predicate, ring rows/cols around the group's bbox,
# extra interior columns kept as context so the patch only fires on the same wall geometry)
GROUPS_6018 = [
    ("capA_west_diag",  lambda y, x: x <= 30 and y <= 34),
    ("capA_east_wall",  lambda y, x: 46 <= x <= 53 and y <= 34),
    ("capA_south_row",  lambda y, x: y == 35),
    ("capB_whole",      lambda y, x: x >= 56),
]


def canon_maps(sheet, o_ts):
    f_ts = sheet.tilesets[1].tiles
    o2sig = {}
    for i in range(o_ts.shape[0]):
        o2sig.setdefault(o_ts[i].tobytes(), i)
    canon, new = {0: 0}, {}
    for j in range(1, f_ts.shape[0]):
        if f_ts[j][..., 3].max() == 0:
            canon[j] = 0
        elif f_ts[j].tobytes() in o2sig:
            canon[j] = o2sig[f_ts[j].tobytes()]
        else:
            if f_ts[j].tobytes() not in new:
                new[f_ts[j].tobytes()] = (NEW_BASE + len(new), j)
            canon[j] = new[f_ts[j].tobytes()][0]
    return canon, new


def norm(a):
    n = a.copy()
    n[np.isin(n, WALK_L2)] = WALK_L2[0]
    return n


def learn(rdir: Path, sheet_path: Path, seed: int, groups, out: Path):
    sheet = at.read(sheet_path)
    o = at.read(rdir / f"seed{seed}.aseprite")
    f = at.read(rdir / "fixed" / f"seed{seed}.aseprite")
    canon, new = canon_maps(sheet, o.tilesets[1].tiles)
    o2 = at.place_tilemap(o, "Layer 2").astype(np.int64)
    f2raw = at.place_tilemap(f, "Layer 2")
    f2 = np.vectorize(lambda v: canon.get(int(v), -1))(f2raw).astype(np.int64)
    assert (f2 >= 0).all()
    chg = o2 != f2
    on = norm(o2)
    patches, taken = [], np.zeros_like(chg)
    for name, pred in groups:
        m = np.zeros_like(chg)
        for y, x in zip(*np.where(chg)):
            if pred(int(y), int(x)) and not taken[y, x]:
                m[y, x] = True
        if not m.any():
            continue
        taken |= m
        ys, xs = np.where(m)
        y0, y1, x0, x1 = ys.min() - 1, ys.max() + 2, xs.min() - 1, xs.max() + 2
        if name == "capA_west_diag":
            x1 += 2                      # two interior columns: pins the wall geometry
        if name == "capA_east_wall":
            x0 -= 2
        if name == "capA_south_row":
            pass
        y0, x0 = max(0, y0), max(0, x0)
        ctx = on[y0:y1, x0:x1]
        fx = np.where(m[y0:y1, x0:x1], f2[y0:y1, x0:x1], -1)
        patches.append(dict(id=name, seed=seed, y0=int(y0), x0=int(x0), h=int(y1 - y0), w=int(x1 - x0),
                            n_changed=int(m.sum()), ctx=ctx.tolist(), fixed=fx.tolist()))
    assert (taken == chg).all(), "ungrouped changed cells"
    f_ts = sheet.tilesets[1].tiles
    new_tiles = [dict(id=cid, sheet_index=int(j),
                      rgba_b64=base64.b64encode(f_ts[j].tobytes()).decode())
                 for _, (cid, j) in sorted(new.items(), key=lambda kv: kv[1][0])]
    used = sorted({int(v) for v in f2[chg] if v >= NEW_BASE})
    d = dict(version=1, source_round=str(rdir), seeds=[seed],
             notes=("L2 ids < 1000 are L2 tileset ids; >= 2000 index new_tiles by id (pixel-exact, he drew them). "
                    "Patches replay on walkable-normalised ctx (202/203/204 -> 202), changed cells only (-1 = keep)."),
             new_tiles=new_tiles, unused_new_tiles=[t["id"] for t in new_tiles if t["id"] not in used],
             l2_patches=patches,
             suspect_cells=[dict(seed=seed, y=29, x=57, id=152,
                                 note="isolated tile left of cap B's west flare; looks like a stray, replayed as-is")])
    out.write_text(json.dumps(d))
    print(f"seed {seed}: {int(chg.sum())} changed L2 cells, {len(patches)} patches, "
          f"{len(new_tiles)} new tiles ({len(used)} used, {len(new_tiles)-len(used)} unused)")
    return d


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--round-dir", type=Path, required=True)
    ap.add_argument("--sheet", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=6018)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    learn(a.round_dir, a.sheet, a.seed, GROUPS_6018, a.out)


if __name__ == "__main__":
    main()
