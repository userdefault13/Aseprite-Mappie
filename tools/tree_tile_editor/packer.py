"""Authored trees_master stamp packer for MAP mode.

Matches KEEP hexes on a world Trees layer to sheet stamps (1-3-3, 1N+3S,
1/2/1 mixed GF/GB, 2x2, triples, …) and blits sheet tile ids. South stamps
paint last so north trunks never sit on a south canopy.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"

DEFAULT_MASTER = Path.home() / "Desktop/trees_master_tilemap.aseprite"
DEFAULT_MAP_ASE = (
    Path.home()
    / "Desktop/mappie-eval-main/round38_v38_1n2m1s_seed1213"
    / "world500_win120x120_y220_x100_seed1213_v381n2m1s.aseprite"
)

# Atlas origins + KEEP offsets vs stamp top-left (GAP_BACK dy=5 baseline).
STAMP_DEFS: List[Dict[str, Any]] = [
    dict(name="1_2_3", label="1 / 2 / 3", gx=50, gy=28, gw=20, gh=20, row=3,
         keeps=[(0, 6), (5, 3), (5, 9), (10, 0), (10, 6), (10, 12)],
         desc="row1: 1 · row2: 2 · row3: 3"),
    dict(name="1_2_1", label="1 / 2 / 1", gx=1, gy=28, gw=14, gh=20, row=3,
         keeps=[(0, 3), (5, 0), (5, 6), (10, 3)],
         desc="row1: 1 · row2: 2 · row3: 1"),
    dict(name="tri_se", label="triples SE (TL→BR)", gx=19, gy=28, gw=14, gh=20, row=3,
         keeps=[(0, 0), (5, 3), (10, 6)],
         desc="triples diagonal TL to BR"),
    dict(name="tri_sw", label="triples SW (TR→BL)", gx=35, gy=28, gw=14, gh=20, row=3,
         keeps=[(0, 6), (5, 3), (10, 0)],
         desc="triples diagonal TR to BL"),
    dict(name="2x2_se", label="2×2 SE (TL→BR)", gx=16, gy=12, gw=17, gh=15, row=2,
         keeps=[(0, 0), (0, 6), (5, 3), (5, 9)],
         desc="2×2 TL TR BL BR diagonal TL to BR"),
    dict(name="2x2_sw", label="2×2 SW (TR→BL)", gx=35, gy=12, gw=17, gh=15, row=2,
         keeps=[(0, 3), (0, 9), (5, 0), (5, 6)],
         desc="2×2 TL TR BL BR diagonal TR to BL"),
    dict(name="1n_2s", label="1N / 2S", gx=0, gy=12, gw=14, gh=15, row=2,
         keeps=[(0, 3), (5, 0), (5, 6)],
         desc="row1: 1 · row2: 2 BL BR"),
    dict(name="2n_1s", label="2N / 1S", gx=54, gy=12, gw=14, gh=15, row=2,
         keeps=[(0, 0), (0, 6), (5, 3)],
         desc="row1: 2 TL TR · row2: 1"),
    dict(name="triple", label="triple same-row", gx=27, gy=0, gw=20, gh=10, row=1,
         keeps=[(0, 0), (0, 6), (0, 12)],
         desc="3 trees same row"),
    dict(name="double", label="double same-row", gx=11, gy=0, gw=14, gh=10, row=1,
         keeps=[(0, 0), (0, 6)],
         desc="2 trees side by side"),
    dict(name="single", label="single", gx=1, gy=0, gw=8, gh=10, row=1,
         keeps=[(0, 0)],
         desc="1 tree"),
]

LAYER_ORDER = [
    "WaterDeep", "WaterShallow", "WaterLake", "WaterRiver",
    "Grass", "LakeBank", "mountain", "Dirt", "Trees", "POI",
]

Keep = Tuple[int, int]
Blit = Tuple[int, int, str, int, int, List[Keep], str]  # z, seq, name, oy, ox, keeps, note


def stamp_catalog_meta() -> List[Dict[str, Any]]:
    """JSON-serializable stamp catalog (no numpy ids)."""
    out = []
    for s in STAMP_DEFS:
        out.append({
            "name": s["name"],
            "label": s["label"],
            "gx": s["gx"],
            "gy": s["gy"],
            "gw": s["gw"],
            "gh": s["gh"],
            "row": s["row"],
            "desc": s["desc"],
            "keeps": [list(k) for k in s["keeps"]],
            "size_tiles": [s["gw"], s["gh"]],
        })
    return out


def load_stamp_ids(master_path: Path) -> Dict[str, Dict[str, Any]]:
    from tilemap_generator import ase_tilemap as atm

    master = atm.read(master_path)
    # Prefer layer tileset_id (ts1); tilesets[0] can match IDs with wrong pixels.
    layer_ts = None
    for lay in master.layers:
        if getattr(lay, "tileset_id", None) is not None and lay.name:
            if "tree" in lay.name.lower() or lay.name == "TreesMaster":
                layer_ts = lay.tileset_id
                break
    if layer_ts is None:
        layer_ts = 1 if 1 in master.tilesets else next(iter(master.tilesets))
    mg = atm.tilemap_grid(master)
    stamps = {}
    for s in STAMP_DEFS:
        entry = dict(s)
        entry["ids"] = mg[s["gy"]: s["gy"] + s["gh"], s["gx"]: s["gx"] + s["gw"]].copy()
        entry["tileset_id"] = int(layer_ts)
        stamps[s["name"]] = entry
    bank = [np.asarray(t) for t in master.tilesets[layer_ts].tiles]
    return stamps, bank, master


def find_alive_keeps(
    trees: np.ndarray,
    blocked: np.ndarray,
    pad: int = 4,
) -> Set[Keep]:
    from tilemap_generator.main_mountain_world import CROWN_OCC, _hex_stamp_origins

    H, W = trees.shape
    tr_nz = trees != 0
    alive: Set[Keep] = set()
    for wy, wx in _hex_stamp_origins(H, W, pad=pad):
        n_tree = 0
        oob = False
        hit = False
        for oy, ox in zip(*np.nonzero(CROWN_OCC)):
            ty, tx = wy + int(oy), wx + int(ox)
            if not (0 <= ty < H and 0 <= tx < W):
                oob = True
                continue
            if tr_nz[ty, tx]:
                n_tree += 1
            if blocked[ty, tx]:
                hit = True
        if n_tree >= 50 and not oob and not hit:
            alive.add((int(wy), int(wx)))
    return alive


def _layer_nz(world, name: str, H: int, W: int) -> np.ndarray:
    from tilemap_generator import ase_tilemap as atm

    try:
        return atm.place_tilemap(world, name) != 0
    except Exception:
        return np.zeros((H, W), dtype=bool)


def pack_keeps(
    alive: Set[Keep],
    stamps: Dict[str, Dict[str, Any]],
) -> Tuple[List[Blit], Dict[str, int], Set[Keep]]:
    """Match formations → blit list (unsorted). Returns blits, counts, used."""
    used: Set[Keep] = set()
    blits: List[Blit] = []
    seq = 0

    def add_blit(name: str, oy: int, ox: int, wks: Sequence[Keep], note: str = "") -> None:
        nonlocal seq
        z = max(k[0] for k in wks)
        blits.append((z, seq, name, int(oy), int(ox), list(wks), note or name))
        seq += 1
        for wk in wks:
            used.add(wk)

    def match(name: str, keeps: Sequence[Keep], shift_n: int = 0, note: Optional[str] = None) -> int:
        n = 0
        for wy, wx in sorted(alive):
            if (wy, wx) in used:
                continue
            for ky, kx in keeps:
                oy0, ox0 = wy - ky, wx - kx
                wks = [(oy0 + a, ox0 + b) for a, b in keeps]
                if any(wk not in alive or wk in used for wk in wks):
                    continue
                add_blit(name, oy0 + shift_n, ox0, wks, note or name)
                n += 1
                break
        return n

    by: Dict[int, List[int]] = defaultdict(list)
    for y, x in sorted(alive):
        by[y].append(x)

    def row_triples(xs: List[int]) -> List[Tuple[int, int, int]]:
        xs = sorted(xs)
        out = []
        i = 0
        while i + 2 < len(xs):
            if xs[i + 1] - xs[i] == 6 and xs[i + 2] - xs[i + 1] == 6:
                out.append((xs[i], xs[i + 1], xs[i + 2]))
                i += 3
            else:
                i += 1
        return out

    # 1-3-3 before 1n_3s so R2 triple is not stolen as 1N+3S north.
    n133 = 0
    for y1 in sorted(by):
        for x1 in by[y1]:
            if (y1, x1) in used:
                continue
            matched = False
            for dy12 in (5, 6):
                se = (y1 + dy12, x1 + 3)
                if se not in alive or se in used:
                    continue
                y2 = se[0]
                t2 = next((t for t in row_triples(by[y2]) if se[1] in t), None)
                if not t2:
                    continue
                for dy23 in (5, 6):
                    r3 = [(y2 + dy23, x - 3) for x in t2]
                    if not all(p in alive and p not in used for p in r3):
                        continue
                    if not (r3[1][1] - r3[0][1] == 6 and r3[2][1] - r3[1][1] == 6):
                        continue
                    wks = [(y1, x1)] + [(y2, x) for x in t2] + r3
                    if any(wk in used for wk in wks):
                        continue
                    y3, x3 = r3[0]
                    add_blit("single", y1, x1, [(y1, x1)], "133_r1")
                    sh = 1 if dy12 == 6 else 0
                    add_blit("2x2_se", y1 + sh, x1, [(y1, x1), se], "133_se")
                    add_blit("triple", y2, t2[0], [(y2, x) for x in t2], "133_r2")
                    sh2 = 1 if dy23 == 6 else 0
                    add_blit(
                        "2x2_sw", y2 + sh2, t2[0] - 3,
                        [(y2, t2[0]), (y2, t2[1]), r3[0], r3[1]], "133_sw_a",
                    )
                    add_blit(
                        "2x2_sw", y2 + sh2, t2[1] - 3,
                        [(y2, t2[1]), (y2, t2[2]), r3[1], r3[2]], "133_sw_b",
                    )
                    add_blit("triple", y3, x3, r3, "133_r3")
                    n133 += 1
                    matched = True
                    break
                if matched:
                    break

    # 1/2/1 — GB then mixed GF/GB (shift north so front KEEP stays).
    match("1_2_1", [(0, 3), (5, 0), (5, 6), (10, 3)], 0, "1_2_1")
    match("1_2_1", [(0, 3), (6, 0), (6, 6), (11, 3)], 1, "1_2_1_gfgb")
    match("1_2_1", [(0, 3), (5, 0), (5, 6), (11, 3)], 1, "1_2_1_gbgf")
    match("1_2_1", [(0, 3), (6, 0), (6, 6), (12, 3)], 2, "1_2_1_gfgf")

    # 1N+3S before plain 1n_2s.
    n13 = 0
    for y, x in sorted(alive):
        if (y, x) in used:
            continue
        for dy, sh, tag in ((5, 0, "1n_3s"), (6, 1, "1n_3s_gf")):
            sl, sr = (y + dy, x - 3), (y + dy, x + 3)
            if sl not in alive or sr not in alive:
                continue
            if sl in used or sr in used:
                continue
            east, west = (y + dy, x + 9), (y + dy, x - 9)
            third = None
            if east in alive and east not in used:
                third = east
            elif west in alive and west not in used:
                third = west
            if not third:
                continue
            souths = sorted([sl, sr, third], key=lambda p: p[1])
            add_blit("1n_2s", y + sh, x - 3, [(y, x), sl, sr, third], tag)
            add_blit("triple", souths[0][0], souths[0][1], souths, tag + "_trip")
            n13 += 1
            break

    for n in ("1_2_3", "tri_se", "tri_sw"):
        match(n, stamps[n]["keeps"])
    for n in ("2x2_se", "2x2_sw", "1n_2s", "2n_1s"):
        match(n, stamps[n]["keeps"])
    # GF variants before same-row triple so south triple does not consume GF 1n_2s.
    match("1n_2s", [(0, 3), (6, 0), (6, 6)], 1, "1n_2s_gf")
    match("2n_1s", [(0, 0), (0, 6), (6, 3)], 1, "2n_1s_gf")
    match("2x2_se", [(0, 0), (0, 6), (6, 3), (6, 9)], 1, "2x2_se_gf")
    match("2x2_sw", [(0, 3), (0, 9), (6, 0), (6, 6)], 1, "2x2_sw_gf")
    for n in ("triple", "double"):
        match(n, stamps[n]["keeps"])

    for wy, wx in sorted(alive - used):
        add_blit("single", wy, wx, [(wy, wx)], "single")

    counts: Dict[str, int] = defaultdict(int)
    for *_rest, note in blits:
        counts[note] += 1
    counts["1-3-3"] = n133
    counts["1n_3s_total"] = n13
    return blits, dict(counts), used


def blit_stamps(
    blits: List[Blit],
    stamps: Dict[str, Dict[str, Any]],
    H: int,
    W: int,
) -> np.ndarray:
    out = np.zeros((H, W), dtype=np.int64)

    def blit(name: str, oy0: int, ox0: int) -> None:
        ids = stamps[name]["ids"]
        gh, gw = ids.shape
        for iy in range(gh):
            yy = oy0 + iy
            if yy < 0 or yy >= H:
                continue
            for ix in range(gw):
                tid = int(ids[iy, ix])
                if tid <= 0:
                    continue
                xx = ox0 + ix
                if 0 <= xx < W:
                    out[yy, xx] = tid

    for _z, _seq, name, oy, ox, _wks, _note in sorted(blits, key=lambda t: (t[0], t[1])):
        blit(name, oy, ox)
    return out


def apply_overrides(grid: np.ndarray, overrides: Dict[str, int]) -> np.ndarray:
    H, W = grid.shape
    out = grid.copy()
    for key, tid in overrides.items():
        gy, gx = map(int, key.split(","))
        if 0 <= gy < H and 0 <= gx < W:
            out[gy, gx] = int(tid)
    return out


def composite_map_preview(
    world,
    trees_grid: np.ndarray,
    bank: Sequence[np.ndarray],
) -> np.ndarray:
    """RGBA→RGB terrain+trees preview (navy empty)."""
    from tilemap_generator import ase_tilemap as atm
    from PIL import Image

    H, W = trees_grid.shape
    canvas = np.zeros((world.height, world.width, 4), dtype=np.float32)

    def over(dst, src_u8, y0=0, x0=0):
        src = src_u8.astype(np.float32)
        h, w = src.shape[:2]
        y1, x1 = min(dst.shape[0], y0 + h), min(dst.shape[1], x0 + w)
        if y1 <= max(0, y0) or x1 <= max(0, x0):
            return
        sy0, sx0 = max(0, -y0), max(0, -x0)
        dy0, dx0 = max(0, y0), max(0, x0)
        s = src[sy0: sy0 + (y1 - dy0), sx0: sx0 + (x1 - dx0)]
        d = dst[dy0:y1, dx0:x1]
        a = s[..., 3:4] / 255.0
        d[..., :3] = s[..., :3] * a + d[..., :3] * (1 - a)
        d[..., 3] = s[..., 3] + d[..., 3] * (1 - a[..., 0])
        dst[dy0:y1, dx0:x1] = d

    nbank = len(bank)
    for name in LAYER_ORDER:
        if name == "Trees":
            img = np.zeros((H * 8, W * 8, 4), dtype=np.uint8)
            for y in range(H):
                for x in range(W):
                    i = int(trees_grid[y, x])
                    if i and i < nbank:
                        img[y * 8: (y + 1) * 8, x * 8: (x + 1) * 8] = bank[i]
            over(canvas, img, 0, 0)
            continue
        try:
            cel, _, _ = world.tilemap(name)
        except Exception:
            continue
        over(canvas, atm.render_tilemap(world, name), cel.y, cel.x)

    rgb = np.clip(canvas[..., :3], 0, 255).astype(np.uint8)
    rgb[canvas[..., 3] < 1] = (24, 21, 70)
    return rgb


def render_stamp_png(
    stamp: Dict[str, Any],
    bank: Sequence[np.ndarray],
    scale: int = 4,
    show_ids: bool = True,
) -> "Image.Image":
    from PIL import Image, ImageDraw, ImageFont

    ids = stamp["ids"]
    gh, gw = ids.shape
    TW = 8
    canvas = np.zeros((gh * TW, gw * TW, 4), dtype=np.uint8)
    canvas[:] = (20, 24, 48, 255)
    nbank = len(bank)
    for y in range(gh):
        for x in range(gw):
            tid = int(ids[y, x])
            if tid <= 0 or tid >= nbank:
                continue
            tile = np.asarray(bank[tid], dtype=np.float32)
            a = tile[..., 3:4] / 255.0
            py, px = y * TW, x * TW
            dst = canvas[py: py + TW, px: px + TW].astype(np.float32)
            out = tile * a + dst * (1.0 - a)
            out[..., 3] = np.maximum(tile[..., 3], dst[..., 3])
            canvas[py: py + TW, px: px + TW] = out.astype(np.uint8)

    img = Image.fromarray(canvas, "RGBA").convert("RGB")
    img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    draw = ImageDraw.Draw(img)
    s = TW * scale
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", max(9, scale + 5))
    except Exception:
        font = ImageFont.load_default()
    for r in range(gh + 1):
        draw.line([(0, r * s), (gw * s, r * s)], fill=(255, 255, 255), width=1)
    for c in range(gw + 1):
        draw.line([(c * s, 0), (c * s, gh * s)], fill=(255, 255, 255), width=1)
    # KEEP boxes
    for ky, kx in stamp["keeps"]:
        x0, y0 = kx * s, ky * s
        draw.rectangle([x0, y0, x0 + 8 * s - 1, y0 + 10 * s - 1], outline=(0, 255, 120))
    if show_ids:
        for y in range(gh):
            for x in range(gw):
                tid = int(ids[y, x])
                if tid <= 0:
                    continue
                text = str(tid)
                px, py = x * s + 1, y * s + 1
                for ddx, ddy in ((-1, 0), (1, 0), (0, -1), (0, 1), (0, 0)):
                    draw.text(
                        (px + ddx, py + ddy),
                        text,
                        fill=(0, 0, 0) if (ddx or ddy) else (255, 220, 80),
                        font=font,
                    )
    return img


def ensure_stamp_assets(
    master_path: Path = DEFAULT_MASTER,
    out_dir: Optional[Path] = None,
    scale: int = 4,
) -> Dict[str, Any]:
    """Write stamp PNGs + stamps_catalog.json under static/stamps/."""
    out_dir = out_dir or (STATIC / "stamps")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamps, bank, _master = load_stamp_ids(master_path)
    catalog = []
    for sdef in STAMP_DEFS:
        s = stamps[sdef["name"]]
        png = out_dir / f"{s['name']}.png"
        render_stamp_png(s, bank, scale=scale).save(png)
        meta = {
            "name": s["name"],
            "label": s["label"],
            "gx": s["gx"],
            "gy": s["gy"],
            "gw": s["gw"],
            "gh": s["gh"],
            "row": s["row"],
            "desc": s["desc"],
            "keeps": [list(k) for k in s["keeps"]],
            "size_tiles": [s["gw"], s["gh"]],
            "n_nonzero": int((s["ids"] > 0).sum()),
            "png": f"stamps/{s['name']}.png",
            "grid": s["ids"].tolist(),
        }
        catalog.append(meta)
        (out_dir / f"{s['name']}_grid.json").write_text(
            json.dumps({"name": s["name"], "grid": s["ids"].tolist(), "keeps": meta["keeps"]}, indent=2) + "\n"
        )
    cat_path = STATIC / "stamps_catalog.json"
    cat_path.write_text(json.dumps(catalog, indent=2) + "\n")
    return {"n": len(catalog), "dir": str(out_dir), "catalog": str(cat_path)}


def repack(
    map_ase: Optional[Path] = None,
    master_path: Optional[Path] = None,
    overrides: Optional[Dict[str, int]] = None,
    grid_out: Optional[Path] = None,
    preview_out: Optional[Path] = None,
    apply_user_overrides: bool = True,
    label: Optional[str] = None,
) -> Dict[str, Any]:
    """Rebuild Trees grid from KEEP hexes + authored stamps; write map_grid.json."""
    from tilemap_generator import ase_tilemap as atm
    from PIL import Image

    master_path = Path(master_path) if master_path else DEFAULT_MASTER
    map_ase = Path(map_ase) if map_ase else DEFAULT_MAP_ASE
    grid_out = Path(grid_out) if grid_out else (STATIC / "map_grid.json")
    preview_out = Path(preview_out) if preview_out else (ROOT / "out" / "map_preview.png")
    preview_out.parent.mkdir(parents=True, exist_ok=True)

    stamps, bank, _ = load_stamp_ids(master_path)
    world = atm.read(map_ase)
    H, W = world.height // 8, world.width // 8
    trees = atm.place_tilemap(world, "Trees")
    blocked = _layer_nz(world, "mountain", H, W) | _layer_nz(world, "Dirt", H, W)
    alive = find_alive_keeps(trees, blocked)
    blits, counts, used = pack_keeps(alive, stamps)
    grid = blit_stamps(blits, stamps, H, W)

    ov = overrides or {}
    if apply_user_overrides and ov:
        grid = apply_overrides(grid, ov)

    payload = {
        "rows": H,
        "cols": W,
        "grid": grid.tolist(),
        "source": str(map_ase),
        "master": str(master_path),
        "label": label or "seed1213 · master stamps (1-3-3 / 1N+3S / 1-2-1)",
        "counts": counts,
        "alive": len(alive),
        "used": len(used),
        "nz": int((grid > 0).sum()),
        "keeps": sorted([[y, x] for y, x in alive]),
        "notes": [
            "Prefer authored sheet stamps over ISO+overlay hacks.",
            "1/2/1 mixed GF+GB shifts north +1 so front KEEP stays.",
            "1N+3S = 1n_2s north join + authored triple south; before plain 1n_2s.",
            "1-3-3 = single → SE → R2 triple → SW → R3 triple last; before 1n_3s.",
            "Blits sorted by southmost KEEP y (south canopy in front).",
        ],
        "placements": [
            {
                "stamp": name,
                "note": note,
                "origin": [oy, ox],
                "keeps": [list(k) for k in wks],
            }
            for _z, _seq, name, oy, ox, wks, note in sorted(blits, key=lambda t: (t[0], t[1]))
        ],
    }
    grid_out.write_text(json.dumps(payload, indent=2) + "\n")

    rgb = composite_map_preview(world, grid, bank)
    Image.fromarray(rgb, "RGB").save(preview_out)

    return {
        "ok": True,
        "rows": H,
        "cols": W,
        "alive": len(alive),
        "nz": payload["nz"],
        "counts": counts,
        "grid_path": str(grid_out),
        "preview_path": str(preview_out),
        "source": str(map_ase),
        "master": str(master_path),
        "overrides_applied": len(ov) if apply_user_overrides else 0,
        "keeps": sorted([[y, x] for y, x in alive]),
        "notes": [
            "Prefer authored sheet stamps over ISO+overlay hacks.",
            "1/2/1 mixed GF+GB shifts north +1 so front KEEP stays.",
            "1N+3S = 1n_2s north join + authored triple south; before plain 1n_2s.",
            "1-3-3 = single → SE → R2 triple → SW → R3 triple last; before 1n_3s.",
            "Blits sorted by southmost KEEP y (south canopy in front).",
        ],
    }


def rebuild_preview_from_grid(
    map_ase: Optional[Path] = None,
    master_path: Optional[Path] = None,
    grid: Optional[np.ndarray] = None,
    preview_out: Optional[Path] = None,
) -> Path:
    """Composite terrain+trees preview from an existing tile-id grid."""
    from tilemap_generator import ase_tilemap as atm
    from PIL import Image

    master_path = Path(master_path) if master_path else DEFAULT_MASTER
    map_ase = Path(map_ase) if map_ase else DEFAULT_MAP_ASE
    preview_out = Path(preview_out) if preview_out else (ROOT / "out" / "map_preview.png")
    preview_out.parent.mkdir(parents=True, exist_ok=True)

    _stamps, bank, _ = load_stamp_ids(master_path)
    world = atm.read(map_ase)
    if grid is None:
        data = json.loads((STATIC / "map_grid.json").read_text())
        grid = np.asarray(data["grid"], dtype=np.int64)
    rgb = composite_map_preview(world, grid, bank)
    Image.fromarray(rgb, "RGB").save(preview_out)
    return preview_out


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(ROOT.parents[1] / "src"))
    info = ensure_stamp_assets()
    print("stamps", info)
    ov_path = ROOT / "overrides_MAP.json"
    ov = json.loads(ov_path.read_text()) if ov_path.exists() else {}
    result = repack(overrides=ov)
    print({k: result[k] for k in ("alive", "nz", "counts", "preview_path", "overrides_applied")})
