"""Mine Julius's hand fixes of a generated round into data the assembler can replay.

Learns only from stored tile ids (L2 ids are compared by tile pixels only to undo the
re-indexing Aseprite does when a tileset grows). Writes ``main_learned_r4.json``:

* ``l1_patches``  rewrite rules: (ring-1 context of generated ids, walkable-normalised)
                  -> his replacement ids for the cells he changed.
* ``oct``         grammar of the chamfered ("octagon") L2 cap he rebuilt by hand.
* ``new_tiles``   pixel-exact copies of tiles he introduced in the L2 tileset.
"""
import argparse
import base64
import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

from . import ase_tilemap as at

WALK_L1 = (15, 16, 101)
WALK_L2 = (202, 203, 204)  # pixel-exact copies of 15/16/101 appended to the L2 tileset
RING = 1


def _norm(a: np.ndarray) -> np.ndarray:
    b = a.copy()
    b[np.isin(b, WALK_L1)] = 15
    return b


def _components(mask: np.ndarray, reach: int = 2):
    H, W = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    for y in range(H):
        for x in range(W):
            if mask[y, x] and not seen[y, x]:
                st = [(y, x)]
                seen[y, x] = True
                cs = []
                while st:
                    cy, cx = st.pop()
                    cs.append((cy, cx))
                    for dy in range(-reach, reach + 1):
                        for dx in range(-reach, reach + 1):
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not seen[ny, nx]:
                                seen[ny, nx] = True
                                st.append((ny, nx))
                ys = [c[0] for c in cs]
                xs = [c[1] for c in cs]
                out.append((min(ys), max(ys), min(xs), max(xs)))
    return out


def _enc(a: np.ndarray) -> List[List[int]]:
    return [[int(v) for v in row] for row in a]


def l2_canonicalizer(ref_tiles: np.ndarray):
    """pixels -> canonical id: ref L2 id, or 1000+k for tiles that are new."""
    sig: Dict[bytes, int] = {}
    for i in range(ref_tiles.shape[0]):
        if ref_tiles[i][..., 3].max() == 0:
            continue
        sig.setdefault(ref_tiles[i].tobytes(), i)
    for k, w in zip((202, 203, 204), WALK_L2):
        if w < ref_tiles.shape[0]:
            sig[ref_tiles[w].tobytes()] = w
    new_sigs: Dict[bytes, int] = {}
    new_pix: List[np.ndarray] = []

    def canon(tile: np.ndarray, fixed_id: int) -> int:
        if fixed_id == 0 or tile[..., 3].max() == 0:
            return 0
        s = tile.tobytes()
        if s in sig:
            return sig[s]
        if s not in new_sigs:
            new_sigs[s] = 1000 + len(new_pix)
            new_pix.append(tile.copy())
        return new_sigs[s]

    return canon, new_pix


def learn(round_dir: Path, fixed_dir: Path, out_json: Path,
          left_seed: int, right_seed: int) -> dict:
    round_dir, fixed_dir = Path(round_dir), Path(fixed_dir)
    scores = json.loads((round_dir / "scores.json").read_text())
    seeds = [m["seed"] for m in sorted(scores, key=lambda m: m["rank"])]
    ref = at.read(round_dir / "seed{}.aseprite".format(seeds[0]))
    ref_l2 = ref.tilesets[1].tiles
    canon, new_pix = l2_canonicalizer(ref_l2)

    patches: Dict[tuple, dict] = {}
    l2_fixed: Dict[int, np.ndarray] = {}
    l2_orig: Dict[int, np.ndarray] = {}
    stats = {}
    for s in seeds:
        o = at.read(round_dir / "seed{}.aseprite".format(s))
        f = at.read(fixed_dir / "seed{}.aseprite".format(s))
        o1, f1 = at.place_tilemap(o, "Layer 1"), at.place_tilemap(f, "Layer 1")
        f2raw = at.place_tilemap(f, "Layer 2")
        f_ts = f.tilesets[1].tiles
        f2 = np.zeros_like(f2raw)
        for y, x in zip(*np.where(f2raw != 0)):
            f2[y, x] = canon(f_ts[int(f2raw[y, x])], int(f2raw[y, x]))
        l2_fixed[s] = f2
        l2_orig[s] = at.place_tilemap(o, "Layer 2")
        on, fn = _norm(o1), _norm(f1)
        n_cl = 0
        for (a, b, c, e) in _components(on != fn):
            a0, b0 = max(0, a - RING), min(o1.shape[0] - 1, b + RING)
            c0, e0 = max(0, c - RING), min(o1.shape[1] - 1, e + RING)
            ctx = on[a0:b0 + 1, c0:e0 + 1]
            fx = f1[a0:b0 + 1, c0:e0 + 1]
            chg = on[a0:b0 + 1, c0:e0 + 1] != fn[a0:b0 + 1, c0:e0 + 1]
            key = (ctx.shape, ctx.tobytes(), np.where(chg, _norm(fx), -1).tobytes())
            d = patches.setdefault(key, dict(ctx=_enc(ctx), fixed=_enc(np.where(chg, fx, -1)),
                                             h=int(ctx.shape[0]), w=int(ctx.shape[1]),
                                             n_changed=int(chg.sum()), seeds=[]))
            d["seeds"].append(int(s))
            n_cl += 1
        stats[s] = dict(l1_clusters=n_cl)
    plist = sorted(patches.values(), key=lambda d: (-d["n_changed"], -len(d["seeds"])))
    for i, d in enumerate(plist):
        d["id"] = i

    octg = _octagon_grammar(l2_fixed[left_seed], l2_fixed[right_seed], left_seed, right_seed)

    new_tiles = [dict(id=1000 + k, rgba_b64=base64.b64encode(t.astype(np.uint8).tobytes()).decode())
                 for k, t in enumerate(new_pix)]
    data = dict(
        version=1, source_round=str(round_dir), l2_ref_tiles=int(ref_l2.shape[0]),
        l1_patches=plist, oct=octg, new_tiles=new_tiles,
        deleted_l2_seeds=[int(s) for s in seeds
                          if (l2_orig[s] != 0).any() and not (l2_fixed[s] != 0).any()],
        notes="L1 ids are stored ids in the main L1 tileset. L2 ids <1000 are L2 tileset ids; "
              ">=1000 index new_tiles (pixel-exact tiles he introduced).",
    )
    out_json = Path(out_json)
    out_json.write_text(json.dumps(data))
    return data


def _bbox(a: np.ndarray):
    ys, xs = np.where(a != 0)
    return int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())


def _octagon_grammar(f_left: np.ndarray, f_right: np.ndarray, sl: int, sr: int) -> dict:
    """Per-row grammar: left piece, repeating pair, right piece (15 rows, top to bottom).

    Left piece comes from the widest clean hand-built cap (the one with a long periodic
    middle); the right piece from the other. Both are cut where the periodic middle starts.
    """
    ly0, ly1, lx0, lx1 = _bbox(f_left)
    ry0, ry1, rx0, rx1 = _bbox(f_right)
    nrows = 15
    assert ly1 - ly0 + 1 == nrows and ry1 - ry0 + 1 == nrows, (ly1 - ly0 + 1, ry1 - ry0 + 1)
    rows = []
    xm = (lx0 + lx1) // 2
    xm -= (xm - lx0) % 2
    for r in range(nrows):
        row = f_left[ly0 + r, lx0:lx1 + 1]
        pair = (int(f_left[ly0 + r, xm]), int(f_left[ly0 + r, xm + 1]))
        i = 0
        while i < len(row) and row[i] == 0:
            i += 1
        off = i
        left = []
        while i < len(row) and int(row[i]) not in pair and row[i] != 0:
            left.append(int(row[i]))
            i += 1
        phase = (xm - (lx0 + i)) % 2  # pair index at the first middle column
        pair_start = [pair[phase], pair[1 - phase]]
        # right piece: trailing run from the other exemplar, scanning from the right edge
        rrow = f_right[ry0 + r, rx0:rx1 + 1]
        j = len(rrow) - 1
        while j >= 0 and rrow[j] == 0:
            j -= 1
        roff = len(rrow) - 1 - j  # trailing blanks (inset from the right edge)
        right = []
        while j >= 0 and rrow[j] != 0 and int(rrow[j]) not in pair:
            right.append(int(rrow[j]))
            j -= 1
        right.reverse()
        end_elem = int(rrow[j]) if j >= 0 and rrow[j] != 0 else pair[1]
        rows.append(dict(l_off=int(off), left=left, pair=pair_start,
                         r_off=int(roff), right=right, end=int(end_elem)))
    return dict(left_seed=sl, right_seed=sr, rows=rows, walk=list(WALK_L2),
                note="15 rows; row 0 sits 1 tile above the old rim row, N-band at rows 6-9, S-face at rows 10-14")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="main_learn")
    p.add_argument("--round-dir", type=Path, required=True)
    p.add_argument("--fixed-dir", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--left-seed", type=int, default=4017)
    p.add_argument("--right-seed", type=int, default=4005)
    a = p.parse_args(argv)
    d = learn(a.round_dir, a.fixed_dir, a.out, a.left_seed, a.right_seed)
    print("l1 patches:", len(d["l1_patches"]), "new tiles:", len(d["new_tiles"]),
          "deleted L2:", d["deleted_l2_seeds"])
    for q in d["l1_patches"]:
        print("  patch {:2d} {}x{} changed={} seeds={}".format(q["id"], q["h"], q["w"], q["n_changed"], q["seeds"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
