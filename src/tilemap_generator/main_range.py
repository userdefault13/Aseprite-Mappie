"""Round 10: one mid-size mountain range on a big map (e.g. 700x700 tiles).

Additive. Uses main_topo.generate_range_topo for the layout and only the generator's
existing taught building blocks for tiles:
  L1 rim/plateau  : stamp_l1_mask + _apply_l1_unotch + _paint_walkable(15/16/101) + apply_l1_patches
  L2 caps         : make_l2_on_l1 (per mountain) + stamp_l2_octagon / stamp_l2_rect + _paint_l2_cap_top
  elevation change: connect_floor_diagonals + apply_l2_patches + foot / bump / south templates
  U blocks        : Catalog.u_templates (Julius's U-slot L2 blocks, stamped verbatim, no mirror)
  diag/south combo: Catalog.diag_elev_templates / south_templates placed only where their
                    anchor tiles match the map exactly; otherwise logged as a gap.
generate() is not touched. Writes ground (ts0) / L1 (ts0) / L2 (ts1) tilemap layers.
"""
from __future__ import annotations

import json
import random
import struct
from collections import Counter
from pathlib import Path

import numpy as np

from . import main_connectors as mcon
from . import main_parts as mp
from . import main_topo as mt
from . import main_t193 as mt193
from . import main_r13 as mr13

GROUND_ID = 102          # catalog tileset 0 id 102: plain grass (65,111,56), already in the tileset
U_STANDALONE = ("N", "S", "W")   # east templates are 18x9 continuation strips, not blocks
NEW_TS0_FIRST = 102      # combo ids >= 102 refer to Julius's 132-tile tileset 0


def _erode(m: np.ndarray, r: int) -> np.ndarray:
    out = m.copy()
    H, W = m.shape
    P = np.pad(m, r, constant_values=False)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out &= P[r + dy:r + dy + H, r + dx:r + dx + W]
    return out


U_SOUTH_CLEAR = 3   # round 12 (Julius's t193 edit): the L2 south face ends >= 1 flat plateau row above the L1 south face


def south_clear(occ: np.ndarray, extra: int = U_SOUTH_CLEAR) -> np.ndarray:
    """occ minus its southmost `extra` rows per column (anchor cell must also be inside occ `extra` rows lower)."""
    out = occ.copy()
    for k in range(1, extra + 1):
        sh = np.zeros_like(occ)
        sh[:-k] = occ[k:]
        out &= sh
    return out


def _fit_u(occ: np.ndarray, foot: np.ndarray, rng: random.Random):
    """Lowest (southmost) placement of footprint inside occ, x nearest the centre."""
    H, W = occ.shape
    h, w = foot.shape
    if h > H or w > W:
        return None
    cx = (W - w) // 2
    xs = sorted(range(0, W - w + 1), key=lambda x: abs(x - cx))
    for y in range(H - h, -1, -1):
        for x in xs:
            if not occ[y:y + h, x:x + w][foot].all():
                continue
            return y, x
    return None


def _match_combo(l1: np.ndarray, ids: np.ndarray):
    """Positions where every template cell with a taught base id (<102) equals the map."""
    anchors = [(r, c, int(v)) for (r, c), v in np.ndenumerate(ids) if 0 < v < NEW_TS0_FIRST]
    h, w = ids.shape
    H, W = l1.shape
    if not anchors:
        return []
    r0, c0, v0 = anchors[0]
    hits = []
    for y, x in zip(*np.where(l1 == v0)):
        y0, x0 = int(y) - r0, int(x) - c0
        if y0 < 0 or x0 < 0 or y0 + h > H or x0 + w > W:
            continue
        if all(l1[y0 + r, x0 + c] == v for r, c, v in anchors):
            hits.append((y0, x0))
    return hits


def fill_range(cat, topo: dict, seed: int, mountains: int = 0, hills: int = 0) -> dict:
    mountains = int(mountains or hills)  # round 14: "hills" renamed "mountains" (old keyword kept)
    W, H = topo["size"]
    rng = random.Random(int(seed) * 31 + 7)
    rng_p = random.Random(int(seed) + 1_000_003)
    l1 = np.zeros((H, W), np.int64)
    l2 = np.zeros((H, W), np.int64)
    missing: Counter = Counter()
    gaps = []
    mask = topo["mask"]
    ox = oy = topo["margin"]
    mp.stamp_l1_mask(l1, cat.pools["l1"], mask, ox, oy, rng_p, missing)
    l1_occ = l1 != 0

    octs, rects, u_placed, caps_all = [], [], [], []
    for m in topo["mountains"]:
        y0, x0, y1, x1 = m["body"]
        y0, x0 = max(0, y0 - 2), max(0, x0 - 2)
        y1, x1 = min(H, y1 + 2), min(W, x1 + 2)
        crop = l1[y0:y1, x0:x1].copy()
        m["l2"] = []
        uslot = next((sl for sl in m["slots"] if sl["kind"] == "U"), None)
        if uslot:
            pref = [n for n in uslot["names"] if n in cat.u_templates]
            rest = [k for k, t in cat.u_templates.items() if t["side"] in U_STANDALONE and k not in pref]
            rng.shuffle(pref)
            rng.shuffle(rest)
            used = {u["name"] for u in u_placed}
            names = sorted(pref, key=lambda k: k in used) + sorted(rest, key=lambda k: k in used)
            occ = _erode(crop != 0, 3)
            occ_s = south_clear(occ)
            for k in names:
                ids = np.asarray(cat.u_templates[k]["ids"], np.int64)
                # "continue" templates carry their own south L1 context (Julius patched that one by hand): keep them as before
                pos = _fit_u(occ if "continue" in k else occ_s, ids != 0, rng)
                if pos:
                    ty, tx = pos[0] + y0, pos[1] + x0
                    u_placed.append(dict(name=k, y=int(ty), x=int(tx), h=int(ids.shape[0]), w=int(ids.shape[1]),
                                         mountain=m["idx"], slot_side=uslot["side"], side=cat.u_templates[k]["side"]))
                    m["l2"].append(dict(kind="U", name=k, y=int(ty), x=int(tx)))
                    break
            else:
                gaps.append(dict(kind="u_template_no_fit", mountain=m["idx"], box=[y0, x0, y1, x1]))
        if m["l2"]:
            continue
        if rng.random() < 0.25:
            continue  # leave some mountains as bare L1 plateau
        caps, _kinds = mp.make_l2_on_l1(crop, rng, margin=4)
        for (tx, ty, n_n, n_mid) in caps[:2]:
            tx, ty = tx + x0, ty + y0
            if n_n >= 1 and n_mid == 0 and mp.stamp_l2_octagon(l2, cat, tx, ty, n_n):
                octs.append((tx, ty - 1, 10 + 4 * n_n))
                kind = "octagon"
            else:
                mp.stamp_l2_rect(l2, cat.pools["l2"], tx, ty, n_n, n_mid, rng_p, missing, ovr=cat.ovr)
                mp._paint_l2_cap_top(l2, tx, ty, n_n, n_mid, cat.walkable_l2)
                rects.append((tx, ty + 3 + 4 * n_mid, 10 + 4 * n_n))
                kind = "rect"
            caps_all.append((tx, ty, n_n, n_mid))
            m["l2"].append(dict(kind=kind, x=int(tx), y=int(ty), n_n=int(n_n), n_mid=int(n_mid)))

    mp._apply_l1_unotch(l1, mask, ox, oy, cat, missing)
    mp._paint_walkable(l1, cat.walkable_l1, only={15, 16, 101})
    n_l1_patches = mp.apply_l1_patches(l1, cat.l1_patches, cat.walkable_l1)
    n_l1_patches += mp.apply_l1_patches(l1, cat.l1_patches_r10, cat.walkable_l1)  # round-10 fix (own pass)
    connectors = mcon.apply_south_bays(l1, topo["ridges"])  # round-10c: straight south face at every ridge bay
    n_l1_patches += len(connectors["done"])
    gaps.extend(connectors["gaps"])
    corners = mcon.inner_corners(topo)
    s_owned = set()
    for rd in topo["ridges"]:
        if len(rd["boxes"]) == 1:
            by0, bx0, by1, bx1 = rd["boxes"][0]
            s_owned |= {(by1 - 2, bx0 - 2), (by1 - 2, bx1)}
    north = mcon.apply_north(l1, corners)  # round-10d: straight north face / bevels at NE, NW inner corners
    sw = mcon.apply_sw(l1, corners, s_owned)  # round-10d: isolated SW staircase
    gaps.extend(north["gaps"])
    gaps.extend(sw["gaps"])
    for c in corners:
        if c["corner"] in ("SE", "SW") and (c["y"], c["x"]) in s_owned and any(
                d for d in connectors["done"] if d["box"][2] - 2 == c["y"]):
            c["resolved_by"] = "r10c_south_straight_face"
    mp._paint_walkable(l2, cat.walkable_l2, only=set(cat.walkable_l2))
    floor = mp.connect_floor_diagonals(l1, l2, octs, cat, rects)
    touched = np.zeros(l2.shape, bool)
    floor["feather_patches"] = mp.apply_l2_patches(l2, cat.l2_patches, cat.walkable_l2, touched)
    floor["feather_l1"] = mp.apply_foot_templates(l1, l2, cat, octs, touched) if cat.foot_templates else {}
    floor["bump"] = mp.apply_bump_templates(l1, l2, cat, octs, rects, seed)
    prior = [(int(d[1]), int(d[2])) for d in floor["feather_l1"].get("done", [])]
    prior += [(int(d[2]), int(d[3])) for d in floor["bump"].get("done", [])]
    floor["south"] = mp.apply_south_templates(l1, l2, cat, octs, rects, prior)
    # U blocks last, verbatim, so no pass rewrites his cells
    for u in u_placed:
        ids = np.asarray(cat.u_templates[u["name"]]["ids"], np.int64)
        win = l2[u["y"]:u["y"] + u["h"], u["x"]:u["x"] + u["w"]]
        win[ids != 0] = ids[ids != 0]

    # taught tileset-0 combos: exact anchor match only (never forced)
    combos = {}
    for fam, tdict in (("diag_elev", cat.diag_elev_templates), ("south", cat.south_templates)):
        for k, t in tdict.items():
            ids = np.asarray(t["ids"], np.int64)
            hits = _match_combo(l1, ids)
            combos[k] = dict(hits=len(hits), placed=0)
            if not hits:
                gaps.append(dict(kind="%s_combo_no_exact_context" % fam, template=k,
                                 note="anchor tiles (<102) never line up in this map; combo not placed",
                                 cells=[]))
            else:
                # ids >=102 belong to the 132-tile tileset 0, absent from the generator's tileset 0
                gaps.append(dict(kind="%s_combo_tiles_not_in_catalog_ts0" % fam, template=k,
                                 cells=[list(map(int, h)) for h in hits[:50]]))
    # candidate sites for those combos, so the gap list carries coordinates
    for o in octs:
        gaps.append(dict(kind="diag_elev_site_unfilled", cap="octagon", x=int(o[0]), y=int(o[1]), w=int(o[2])))
    for m in topo["mountains"]:
        y0, x0, y1, x1 = m["body"]
        gaps.append(dict(kind="south_combo_site_unfilled", mountain=m["idx"], y=int(y1 - 1), x0=int(x0), x1=int(x1)))
    for k, v in missing.items():
        if not k.startswith("l2:octagon"):
            gaps.append(dict(kind="stamp_missing", what=k, count=int(v)))
    t193 = mt193.apply_t193(l1, l2, cat.walkable_l1, cat.walkable_l2)  # round 12: exact replays of his t193 edit
    mins_dropped = mr13.enforce_mins(l1)  # round 13: no L1 piece below his smallest mountain (7 rows x 6 cols); no-op on range maps
    mountains_placed = []
    if mountains:  # round 13/14: opt-in small mountains (taught pieces on bare ground); default 0 leaves every old output unchanged
        mr13.attach(cat)
        mountains_placed = mr13.place_hills(l1, l2, seed, int(mountains))
    lev = np.zeros((H, W), np.uint8)
    lev[l1 != 0] = 1
    lev[l2 != 0] = 2
    return dict(seed=int(seed), l1=l1, l2=l2, ground=np.full((H, W), GROUND_ID, np.int64), levels=lev,
                octs=octs, rects=rects, t193=t193, connectors=connectors, north=north, sw=sw, corners=corners, u_placed=u_placed, caps=caps_all, combos=combos,
                floor=floor, l1_patches=int(n_l1_patches), missing=dict(missing), gaps=gaps,
                l1_occ_before=int(l1_occ.sum()), mins_dropped=mins_dropped, mountains=mountains_placed, hills=mountains_placed)


def write_ase3(path, cat, ground, l1, l2) -> None:
    """ground (ts0) / mountain (= L1, ts0) / L2 (ts1) tilemap layers; embeds the catalog tilesets. l2=None writes ground + mountain only."""
    from .main_gen import _tileset_chunk, _layer_chunk, _cel_chunk
    ts0, ts1 = cat.ase.tilesets[0], cat.ase.tilesets[1]
    H, W = l1.shape
    chunks = (_tileset_chunk(ts0) + _tileset_chunk(ts1)
              + _layer_chunk("ground", 0) + _layer_chunk("mountain", 0) + (_layer_chunk("L2", 1) if l2 is not None else b"")
              + _cel_chunk(0, ground, 0, 0) + _cel_chunk(1, l1, 0, 0) + (_cel_chunk(2, l2, 0, 0) if l2 is not None else b""))
    n = 8 if l2 is not None else 6
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, n, 100, 0, n) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, W * ts0.tile_w, H * ts0.tile_h, 32)
    struct.pack_into("<I", header, 14, 1)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes(header) + frame)


def render_png(cat, ground, l1, l2, max_px: int = 2048):
    from PIL import Image
    H, W = l1.shape
    tw = cat.ase.tilesets[0].tile_w
    # per-tile mean colour is too coarse; render at 1 px per 2x2 tile-pixels then resize
    img = np.zeros((H * tw, W * tw, 4), np.uint8)
    for grid, ts in ((ground, cat.ase.tilesets[0]), (l1, cat.ase.tilesets[0]), (l2, cat.ase.tilesets[1])):
        T = ts.tiles[grid].transpose(0, 2, 1, 3, 4).reshape(H * tw, W * tw, 4)
        a = T[..., 3:4].astype(np.float32) / 255
        img[..., :3] = (T[..., :3] * a + img[..., :3] * (1 - a)).astype(np.uint8)
        img[..., 3] = np.maximum(img[..., 3], T[..., 3])
    im = Image.fromarray(img, "RGBA")
    s = max_px / max(im.size)
    if s < 1:
        im = im.resize((int(im.size[0] * s), int(im.size[1] * s)), Image.LANCZOS)
    return im


def main(argv=None) -> None:
    import argparse
    ap = argparse.ArgumentParser(description="mid mountain range map (ground/L1/L2 tilemap layers)")
    ap.add_argument("--seed", type=int, default=1001)
    ap.add_argument("--size", type=int, nargs=2, default=(700, 700))
    ap.add_argument("--out", required=True)
    ap.add_argument("--forest-lakes", action="store_true",
                    help="also plan lakes + forests around the range, painted with the repo 16px terrain painter (needs Aseprite)")
    ap.add_argument("--mountains", "--hills", dest="mountains", type=int, default=0,
                    help="drop N small mountains (his diamonds / diagonal rectangles / kits) on bare ground (--hills = old name)")
    ap.add_argument("--small-mountains", action="store_true", help="round 13 test map: every smallest-mountain template, mirrored and not (ground + L1 only)")
    ap.add_argument("--joins", action="store_true", help="round 15: small map adds his L/U join formation and joined test masks")
    ap.add_argument("--terrain-root", default=None, help="repo root holding examples/ for the painter (default: this checkout)")
    a = ap.parse_args(argv)
    cat = mp.build_catalog()
    if a.small_mountains:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        ground, l1, placed = mr13.small_map(cat)
        stem = "small_mountains_l1_diagonals_mins"
        if a.joins:
            from . import main_l1_join as mj
            ground, l1, placed = mj.small_map(cat)
            stem = "small_mountains_l1_LU_joins"
        write_ase3(out / (stem + ".aseprite"), cat, ground, l1, None)
        render_png(cat, ground, l1, np.zeros_like(l1)).save(out / (stem + "_preview.png"))
        np.savez_compressed(out / (stem + "_layers.npz"), ground=ground, l1=l1)
        (out / (stem + "_placed.json")).write_text(json.dumps(dict(placed=placed, min_violations=mr13.min_violations(l1)), indent=1, default=int))
        print(stem, "placed", len(placed), "violations", len(mr13.min_violations(l1)))
        return
    topo = mt.generate_range_topo(a.seed, tuple(a.size))
    r = fill_range(cat, topo, a.seed, mountains=a.mountains)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = "range_%dx%d_seed%d" % (a.size[0], a.size[1], a.seed)
    if a.forest_lakes:
        from . import main_world as mw
        root = Path(a.terrain_root) if a.terrain_root else Path(__file__).resolve().parents[2]
        plan = mw.plan_terrain(r["l1"], r["l2"], a.seed)
        terr = mw.paint_terrain(plan["grid"], a.seed, root, r["l1"].shape)
        stem = "range_forest_lakes_%dx%d_seed%d" % (a.size[0], a.size[1], a.seed)
        layers = mw.write_world_ase(out / (stem + ".aseprite"), cat, r["ground"], r["l1"], r["l2"], terr)
        mw.render_world_png(cat, r["ground"], r["l1"], r["l2"], terr).save(out / (stem + "_preview.png"))
        (out / (stem + "_world.json")).write_text(json.dumps(dict(
            seed=a.seed, layers=layers, plan=plan["counts"], lakes=plan["lakes"], terrain_tiles=int(terr["tiles"].shape[0]),
            painted_crops=terr["painted_crops"], clearance_terrain_tiles=mw.clearance(plan["grid"], plan["occ"]),
            clearance_cells=mw.cell_clearance(r["l1"], r["l2"], terr["grids"])), indent=1, default=int))
        print(stem, "layers", layers, plan["counts"])
        return
    write_ase3(out / (stem + ".aseprite"), cat, r["ground"], r["l1"], r["l2"])
    render_png(cat, r["ground"], r["l1"], r["l2"]).save(out / (stem + "_preview.png"))
    np.save(out / (stem + "_levels.npy"), r["levels"])
    np.savez_compressed(out / (stem + "_layers.npz"), ground=r["ground"], l1=r["l1"], l2=r["l2"])
    topo_j = {k: v for k, v in topo.items() if k != "mask"}
    (out / (stem + "_gaps.json")).write_text(json.dumps(dict(
        seed=a.seed, size=list(a.size), topo=topo_j, u_placed=r["u_placed"], caps=r["caps"],
        combos=r["combos"], missing=r["missing"], gaps=r["gaps"]), indent=1, default=int))
    print(stem, "mountains", len(topo["mountains"]), "ridges", len(topo["ridges"]),
          "L2 caps", len(r["caps"]), "U blocks", len(r["u_placed"]), "gaps", len(r["gaps"]))


if __name__ == "__main__":
    main()
