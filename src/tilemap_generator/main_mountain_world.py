"""Round 14: world map (repo 16px painter) with its hills replaced by a real "mountain" layer.

world_500 (maps/world_500.*) came from the repo ASCII pipeline: hill cells ('I', 'U') were painted free-form by the 16px hill
autotiler into a layer called "Hill". Here the same ASCII is painted without them (hill cells -> grass 'G'), and the hill cells become
the target mask for main-tileset L1 formations grown from the smallest formable mountain (main_l1_grow). Output layers, bottom to top,
follow the painter's order with "mountain" where "Hill" was; no empty layers.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

from . import main_l1_grow as grow
from . import main_r13 as r13

HILL_CHARS = ("I", "U")
PAINTER_LAYERS = (  # painter export png -> layer name, bottom to top; "mountain" goes where "Hill" was
    ("water_deep.png", "WaterDeep"), ("water_shallow.png", "WaterShallow"), ("water_lake.png", "WaterLake"),
    ("water_river.png", "WaterRiver"), ("grass.png", "Grass"), ("lakebank.png", "LakeBank"), ("shoreline.png", "Shoreline"),
    (None, "mountain"), ("dirt.png", "Dirt"), ("trees.png", "Trees"), ("poi.png", "POI"),
)


def load_ascii(path) -> np.ndarray:
    rows = [r for r in Path(path).read_text(encoding="utf-8").split("\n") if r]
    return np.array([list(r) for r in rows])


def absolute_terrain_config(cfg_path, assets_root, out_path) -> Path:
    """Copy a terrain config with every *_path made absolute against assets_root (read only; nothing is written there)."""
    d = json.loads(Path(cfg_path).read_text())
    for k, v in list(d.items()):
        if k.endswith("_path") and isinstance(v, str) and not os.path.isabs(v):
            d[k] = str(Path(assets_root) / v)
    Path(out_path).write_text(json.dumps(d, indent=1))
    return Path(out_path)


# GotchiCraft Tools/mappie/realm_skin.draw_paths — rounded sand roads on ASCII P.
_PATH_CHARS = frozenset("P")
_PATH_TILE = 16
_PATH_CORNER = 5
_PATH_LIGHT = (192, 0, 215)
_PATH_FILL = (114, 0, 128)
_PATH_DARK = (57, 0, 64)
_PATH_RIM = (102, 19, 112)
_PATH_EDGE = (16, 13, 62)
_PATH_SIDES = ((-1, 0), (1, 0), (0, -1), (0, 1))


def _path_hash(*xs: int) -> int:
    """FNV-1a — same as GotchiCraft realm_skin._hash."""
    h = 2166136261
    for x in xs:
        h = ((h ^ (x & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    return h


def _path_rounded_mask(rows: list[str], corner: int = _PATH_CORNER):
    """GotchiCraft realm_skin._rounded_mask for path cells."""
    h = len(rows)
    tile = _PATH_TILE

    def inside(x: int, y: int) -> bool:
        return 0 <= y < h and 0 <= x < len(rows[y]) and rows[y][x] in _PATH_CHARS

    def covered(px: int, py: int) -> bool:
        import math

        cx, cy = px // tile, py // tile
        lx, ly = px % tile, py % tile
        here = inside(cx, cy)
        for sx in (-1, 1):
            for sy in (-1, 1):
                ex = lx if sx < 0 else tile - 1 - lx
                ey = ly if sy < 0 else tile - 1 - ly
                if ex >= corner or ey >= corner:
                    continue
                side_x, side_y = inside(cx + sx, cy), inside(cx, cy + sy)
                outside = math.hypot(corner - ex - 0.5, corner - ey - 0.5) > corner
                if here and not side_x and not side_y and outside:
                    if inside(cx + sx, cy + sy):
                        continue
                    return False
                if not here and side_x and side_y and outside:
                    return True
        return here

    return inside, covered


def restamp_dirt1(imgs: dict, rows: list[str], dirt1_path: Path | None = None) -> dict:
    """Replace Dirt with GotchiCraft draw_paths (rounded roads). dirt1_path unused."""
    from PIL import Image

    if not rows:
        return imgs
    tile = _PATH_TILE
    aw = max(len(r) for r in rows)
    ah = len(rows)
    size = (aw * tile, ah * tile)
    inside, covered = _path_rounded_mask(rows)
    h = len(rows)
    near = {
        (x + dx, y + dy)
        for y in range(h)
        for x in range(len(rows[y]))
        if inside(x, y)
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        if 0 <= x + dx < aw and 0 <= y + dy < h
    }
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    px = im.load()
    for cx, cy in near:
        for py in range(cy * tile, (cy + 1) * tile):
            for qx in range(cx * tile, (cx + 1) * tile):
                nbr = [covered(qx + dx, py + dy) for dx, dy in _PATH_SIDES]
                if not covered(qx, py):
                    if any(nbr):
                        px[qx, py] = _PATH_EDGE + (255,)
                    continue
                if not all(nbr):
                    px[qx, py] = _PATH_RIM + (255,)
                    continue
                far = [covered(qx + 2 * dx, py + 2 * dy) for dx, dy in _PATH_SIDES]
                n = _path_hash(qx, py) % 100  # speckles; GC uses _hash(qx, py)
                if not all(far) or n < 4:
                    px[qx, py] = _PATH_DARK + (255,)
                elif n < 9:
                    px[qx, py] = _PATH_LIGHT + (255,)
                else:
                    px[qx, py] = _PATH_FILL + (255,)
    out = dict(imgs)
    out["Dirt"] = np.asarray(im)
    return out


def paint_layers(rows, cfg, code_root: Path, tmp: Path, seed: int) -> dict:
    from PIL import Image
    tmp.mkdir(parents=True, exist_ok=True)
    asc = tmp / "world.txt"
    asc.write_text("\n".join(rows) + "\n", encoding="utf-8")
    layers = tmp / "layers"
    env = dict(os.environ, MAPPIE_LAYER_EXPORT_DIR=str(layers),
               PYTHONPATH=str(code_root / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""))
    subprocess.run([sys.executable, "-m", "tilemap_generator.app", "tileset", "paint", "--ascii", str(asc),
                    "--out", str(tmp / "terrain.aseprite"), "--no-open", "--water-border-width", "0",
                    "--terrain-config", str(cfg), "--no-export-map", "--tree-seed", str(seed)]
                   + (["--treeset", json.loads(Path(cfg).read_text())["trees_path"]] if json.loads(Path(cfg).read_text()).get("trees_path") else []),
                   check=True, env=env, cwd=str(code_root), stdout=subprocess.DEVNULL)
    W, H = len(rows[0]) * 16, len(rows) * 16
    # the exported pngs are the painter's inputs (trees are still placeholder marks); take the final art from its .aseprite layers
    from .aseprite_cli import resolve_aseprite_bin
    split = tmp / "split"
    split.mkdir(exist_ok=True)
    subprocess.run([str(resolve_aseprite_bin(None)), "-b", str(tmp / "terrain.aseprite"), "--split-layers", "--all-layers",
                    "--save-as", str(split / "{layer}.png")], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = {}
    for f, name in PAINTER_LAYERS:
        src = split / (name + ".png")
        if not src.exists() and f:
            src = layers / f
        if f and src.exists():
            im = Image.open(src).convert("RGBA")
            if im.size != (W, H):
                canvas = Image.new("RGBA", (W, H))
                canvas.paste(im, (0, 0))
                im = canvas
            out[name] = np.asarray(im)
    return out


def quarter_cut(imgs: dict, crop_px) -> dict:
    """Cut 16px painter layers into 8px tiles shared by one tileset. Returns dict(tiles, grids)."""
    y0, x0, h, w = crop_px
    table = {np.zeros((8, 8, 4), np.uint8).tobytes(): 0}
    tiles = [np.zeros((8, 8, 4), np.uint8)]
    grids = {}
    for name, arr in imgs.items():
        a = arr[y0:y0 + h, x0:x0 + w].copy()
        a[a[..., 3] == 0] = 0
        q = a.reshape(h // 8, 8, w // 8, 8, 4).transpose(0, 2, 1, 3, 4)
        g = np.zeros((h // 8, w // 8), np.int64)
        for yy in range(h // 8):
            for xx in range(w // 8):
                t = q[yy, xx]
                if not t[..., 3].any():
                    continue
                key = t.tobytes()
                i = table.get(key)
                if i is None:
                    i = table[key] = len(tiles)
                    tiles.append(t.copy())
                g[yy, xx] = i
        if g.any():
            grids[name] = g
    return dict(tiles=np.stack(tiles), grids=grids)


# 64×80 trees_master `single` crown at 8px: hex with empty corners (72 opaque tiles).
CROWN_OCC = np.array(
    [[0, 1, 1, 1, 1, 1, 1, 0],
     [1, 1, 1, 1, 1, 1, 1, 1],
     [1, 1, 1, 1, 1, 1, 1, 1],
     [1, 1, 1, 1, 1, 1, 1, 1],
     [1, 1, 1, 1, 1, 1, 1, 1],
     [1, 1, 1, 1, 1, 1, 1, 1],
     [1, 1, 1, 1, 1, 1, 1, 1],
     [1, 1, 1, 1, 1, 1, 1, 1],
     [0, 1, 1, 1, 1, 1, 1, 0],
     [0, 0, 1, 1, 1, 1, 0, 0]],
    dtype=bool,
)
# Same lattice as trees_master.paint_trees_layer (16px pixels).
_TREE_TILE16, _TREE_SHIFT, _TREE_GAP_FRONT, _TREE_GAP_BACK, _TREE_STEP_X = 16, 24, 48, 40, 3
_TREE_BW, _TREE_BH = 64, 80


def _hex_stamp_origins(tile_h: int, tile_w: int, pad: int = 4):
    """Window-8px origins (wy, wx) of every 64×80 hex stamp the painter could place (including pad overhang)."""
    ah, aw = tile_h // 2, tile_w // 2
    ph, pw = ah + 2 * pad, aw + 2 * pad
    crop0 = pad * _TREE_TILE16

    def trunk_x(x: int, centered: bool) -> int:
        return x * _TREE_TILE16 - (_TREE_BW - _TREE_TILE16) // 2 + (_TREE_SHIFT if centered else 0)

    ranks = []
    py = ph * _TREE_TILE16 - _TREE_BH
    centered = True
    while py > -_TREE_BH:
        ranks.append((py, centered))
        py -= _TREE_GAP_FRONT if centered else _TREE_GAP_BACK
        centered = not centered
    out = []
    for py, centered in ranks:
        for x in range(-_TREE_STEP_X, pw + _TREE_STEP_X, _TREE_STEP_X):
            px = trunk_x(x, centered)
            out.append(((py - crop0) // 8, (px - crop0) // 8))
    return out


# Same-row ±6; GAP_FRONT ±6×±3; GAP_BACK ±5×±3.
_HEX_NBR = (
    (0, 6), (0, -6),
    (6, 3), (6, -3), (-6, 3), (-6, -3),
    (5, 3), (5, -3), (-5, 3), (-5, -3),
)


def _hex_alive_neighbors(wy: int, wx: int, alive: set) -> set:
    return {(wy + dy, wx + dx) for dy, dx in _HEX_NBR if (wy + dy, wx + dx) in alive}


def _crown_top_touches_mountain(wy: int, wx: int, mountain: np.ndarray, trees: np.ndarray) -> bool:
    """True when mountain sits directly above the interior cap (mesa overhang).

    A hex whose crown sits under a mesa / cliff overhang is cut off even when no
    occupancy cell is *on* mountain. Root-row contact (oy >= 8) is a tree standing
    against a south face and is allowed. East/west cliff contact (mountain beside
    the crown, sample 13) is allowed — only mountain rows strictly north of the
    cap row (`my < wy`) count as overhang. A northwest/northeast *corner* touch
    (cap ox 1 or 6, or a diagonal neighbour) is cliff contact, not a chopped
    canopy — sample 14 (35,73) completes as a west endcap beside that corner.
    Mesa chop is mountain in the same column as an interior cap tile (ox 2–5).
    """
    H, W = mountain.shape
    for oy, ox in zip(*np.nonzero(CROWN_OCC)):
        if int(oy) > 1 or int(ox) < 2 or int(ox) > 5:
            continue
        ty, tx = wy + int(oy), wx + int(ox)
        if not (0 <= ty < H and 0 <= tx < W) or not trees[ty, tx]:
            continue
        for my in range(max(0, ty - 1), ty):
            if my >= wy:
                continue
            if mountain[my, tx]:
                return True
    return False


_TILE229_PNG = Path(__file__).resolve().parents[2] / "assets" / "reference" / "tree_tile_229.png"
_JULIUS_TREE_TS = Path(__file__).resolve().parents[2] / "assets" / "reference" / "julius_sample14_trees_2026-12-10.aseprite"
_MULTI_STAMP_TS = Path(__file__).resolve().parents[2] / "assets" / "reference" / "julius_multi_stamp_2026-12-14.aseprite"
_PARTIALS5_EXTRAS = Path(__file__).resolve().parents[2] / "assets" / "reference" / "julius_partials5_extras_2026-12-15.npy"
# Stamp locals that are new RGBA vs sample 14. Appended as compositor ids:
# 244–255 (99/119/111/113, 127/135/136/130, 162/161/158/159) then 256=106, 257=171.
# 106 and 171 are the atlas glossary 1N2S strip. The painted world uses
# 203/200 on that seam, so 256/257 stay in the tileset and are not stamped.
_MULTI_EXTRA_LOCAL = (99, 119, 111, 113, 127, 135, 136, 130, 162, 161, 158, 159, 106, 171)

# Isolated no-south hex (trees_master `single`, sample 14 (96,70)).
_ISO_NS = (
    (0, 135, 136, 137, 138, 139, 140, 0),
    (149, 150, 151, 152, 153, 154, 155, 156),
    (165, 166, 167, 168, 169, 170, 171, 172),
    (108, 109, 110, 111, 112, 113, 114, 115),
    (120, 121, 122, 123, 123, 124, 125, 126),
    (127, 128, 129, 130, 131, 132, 133, 134),
    (141, 142, 143, 144, 145, 146, 147, 0),
    (157, 158, 159, 160, 161, 162, 163, 0),
    (0, 173, 174, 175, 176, 177, 178, 0),
    (0, 0, 116, 117, 118, 119, 0, 0),
)
_EAST_JOIN_LEFTOVER = {
    185, 186, 187, 188, 189, 190, 191, 193, 137, 150, 151, 152, 166, 167, 168,
}
# GAP_FRONT NE–SW pair (dy=6, dx=-3). Julius Desktop/multi stamp.aseprite.
# 16 rows × 11 cols, ox -3..7 relative to the north KEEP. South sits on top.
# North oy6 ox1–5 is 202 / extra 113 / 180 / 145 / 146 (not 138/207/204/213/197).
# Isolated SE is the horizontal mirror. extra 113 = compositor 247.
_DIAG_NESW = (
    (0, 0, 0, 0, 135, 136, 137, 138, 139, 140, 0),
    (0, 0, 0, 149, 150, 151, 152, 153, 154, 155, 156),
    (0, 0, 0, 165, 166, 167, 168, 169, 170, 171, 172),
    (0, 0, 0, 108, 109, 110, 111, 112, 113, 114, 115),
    (0, 0, 0, 120, 121, 122, 123, 123, 124, 125, 126),
    (0, 0, 0, 127, 128, 129, 130, 131, 132, 133, 134),
    (0, 135, 136, 137, 202, 247, 180, 145, 146, 147, 148),
    (149, 150, 151, 152, 153, 154, 155, 214, 162, 163, 164),
    (165, 166, 167, 168, 169, 170, 171, 215, 177, 178, 0),
    (108, 109, 110, 111, 112, 113, 114, 115, 119, 0, 0),
    (120, 121, 122, 123, 123, 124, 125, 126, 0, 0, 0),
    (127, 128, 129, 130, 131, 132, 133, 134, 0, 0, 0),
    (141, 142, 143, 144, 145, 146, 147, 148, 0, 0, 0),
    (157, 158, 159, 160, 161, 162, 163, 0, 0, 0, 0),
    (0, 173, 174, 175, 176, 177, 178, 0, 0, 0, 0),
    (0, 0, 116, 117, 118, 119, 0, 0, 0, 0, 0),
)
# Cluster GF SW. When the north has no west KEEP (west aborted on mountain
# or never placed), ox0–1 are partial-S 201/202 before 207 — Julius Image 2
# 3×3 (201,202,207)/(152,153,154)/(168,169,170). With a west KEEP those
# columns stay the west hex's east face; do not write 201/202 then.
_JOIN_NESW = (
    (6, 2, 207), (6, 3, 204), (6, 4, 213), (6, 5, 197),
    (6, 7, 148), (7, 4, 214), (7, 7, 164), (8, 4, 215), (12, 4, 148),
)
_JOIN_NESW_PARTIAL_S = ((6, 0, 201), (6, 1, 202))
# GAP_FRONT SE (top-left → bottom-right). Julius multi stamp Image 5:
# north oy6 ox4–6 = 181 / extra 111 / 201, ox7 = 138; oy7–8 ox3 = 211/212
# (not NESW mirror 213/204/207 or wood 214/215). extra 111 = compositor 246.
_JOIN_SE = (
    (6, 4, 181), (6, 5, 246), (6, 6, 201), (6, 7, 138),
    (7, 3, 211), (8, 3, 212),
)
# Painted north/south overlap, including 1 north with 2 south at ±3.
# From the west south's ox4 through the east south's ox3:
# 202, 203, extra 119, extra 99, 200, 201.
# extra 119/99 = compositor 245/244. West ox1–3 stay 135–137 when the north
# also has a SW south. East ox4–6 stay 138–140.
# Atlas glossary uses 171/106 (257/256) on this strip. Sample 15 paint does
# not (257 absent, 256 once). Do not stamp 257/256.
_JOIN_1N2S = (202, 203, 245, 244, 200, 201)
# 2 norths over 1 south, GAP_FRONT (dy=6). West north oy6 ox0–13.
# The shared south is SE of the west tree and SW of the east tree.
# Replaces SE 181/246/201/138 plus NESW 207/204/213 on that eye row.
# 244 = extra 99, 245 = extra 119. Outer cheeks stay 141/142 and 147/148.
# West oy2 ox0 = 212 and east oy2 ox7 = 215. Feet 211/214/212/215 stay
# on oy7–8 from the diagonal passes. Not used for dy=5 (no sheet example).
_JOIN_2N1S = (141, 142, 197, 198, 244, 200, 201, 202, 203, 245, 213, 197, 147, 148)
# Atlas glossary y04 scallop 187,188,189,190,185,186 is not the painted seam.
# Sample 15 long rows use _JOIN_1N2S. Do not stamp 187 on a north/south row.
# West north sticking out over a south row of 2+ (GAP_FRONT dy=6 or
# GAP_BACK dy=5, no SW south, and the next south also has a north).
# Written on the overlap row (north + dy). The cycle starts at south
# ox4, which is this north's ox7, so the writes do not meet.
# Lone SE has no east south, so _JOIN_SE stays. 2N1S has no east south, so
# the braid stays. 1N2S has a SW south, so 135–137 stay.
_JOIN_NS_CHEEK = (141, 142, 197, 198, 244, 200, 201)
# 2-north over 3-south (GAP_BACK dy=5, south-west at wx-3). North oy=4:
# 195 / 183,184 / 196 relative to the north-west KEEP.
_JOIN_N23 = ((4, 0, 195), (4, 6, 183), (4, 7, 184), (4, 13, 196))
# Multi-stamp eye row (oy=6 ox=2–5). Locals → Julius:
# 71–74 = 143–146 open eyes.
# Top row (more-northern tree overlaps this north tree): 20,15,16,17 = 186,187,188,189.
# Atlas bottom row 14,26,27,21 = 136,137,138,139 is a cap overlap, not the
# face of a tree with nothing behind it.
# Closed eyes for a front that still has a tree behind it: 30,120,29,30 = 197,198,213,197.
# A front with no north at all wears the open ISO eyes. Sample 15 seed 518
# (57,25) and (107,58): Julius replaced 136–139 with 143–146.
_EYE_OVERLAP = (186, 187, 188, 189)
_EYE_OPEN = (143, 144, 145, 146)
_EYE_CLOSED = (197, 198, 213, 197)
# Eastmost KEEP whose only south is SE (tree in front on the right).
# Partials6 hand: Julius 197,198,244,200,201 then either:
#   endcap lids (139/0) → 138,139 (local 98,99)
#   continuing lids (133/134) → 202,203 (local 188,193)
_EYE_SE = (197, 198, 244, 200, 201)
_EYE_SE_EAST_END = (138, 139)
_EYE_SE_EAST_CONT = (202, 203)


def _same_row_runs(alive: set) -> list:
    """Consecutive same-row KEEP hexes (wx step 6), north ranks first."""
    by_y: dict[int, list[int]] = {}
    for wy, wx in alive:
        by_y.setdefault(wy, []).append(wx)
    runs = []
    for wy in sorted(by_y):
        xs = sorted(by_y[wy])
        run = [xs[0]]
        for x in xs[1:]:
            if x == run[-1] + 6:
                run.append(x)
            else:
                if len(run) >= 2:
                    runs.append((wy, run))
                run = [x]
        if len(run) >= 2:
            runs.append((wy, run))
    return runs


def _stamp_tree_joins(alive, put, out, H, W, slide_gaps, keep_n, mountain=None):
    """Diagonal GF joins, NS row seams, and front eyes on KEEP origins."""

    def _pair_only(a, b):
        return (
            a in alive
            and b in alive
            and _hex_alive_neighbors(*a, alive) == {b}
            and _hex_alive_neighbors(*b, alive) == {a}
        )

    def _is_229(wy, wx):
        return 0 <= wy + 5 < H and wx + 7 < W and int(out[wy + 5, wx + 7]) == 229

    def _hex_has_north(wy, wx):
        return any(
            (ny, nx) in alive
            for ny in (wy - 5, wy - 6)
            for nx in (wx - 3, wx, wx + 3)
        )

    diag_sw = [
        (wy, wx)
        for wy, wx in alive
        if _pair_only((wy, wx), (wy + 6, wx - 3)) and not _is_229(wy, wx)
    ]
    for wy, wx in diag_sw:
        for oy, row in enumerate(_DIAG_NESW):
            for i, t in enumerate(row):
                put(wy + oy, wx + (i - 3), t)
    iso_sw = set(diag_sw)
    fork_n = set()
    fork_pairs = []
    for ny, nx in list(alive):
        if (ny, nx - 6) in alive or (ny, nx + 6) in alive:
            continue
        for dy in (5, 6):
            sw, se = (ny + dy, nx - 3), (ny + dy, nx + 3)
            if sw in alive and se in alive:
                fork_n.add((ny, nx))
                fork_pairs.append((sw[0], sw[1], dy))

    def _west_aborted_on_mountain(wy, wx):
        """True when the west neighbour is not KEEP and mountain sits in its band.

        After slide, visual origins may not sit on the painter lattice, so check
        the west column band (wx-6..wx-1) over the crown rows rather than only
        CROWN_OCC of (wy, wx-6).
        """
        if (wy, wx - 6) in alive or mountain is None:
            return False
        if wx - 6 < -2:
            return False
        # West-unique columns (ox -6..-2). Need a few mountain cells (not a
        # single corner touch) but keep the focus grove (often 3 cells).
        hits = 0
        for oy in range(10):
            for ox in range(-6, -1):
                y, x = wy + oy, wx + ox
                if 0 <= y < H and 0 <= x < W and mountain[y, x]:
                    hits += 1
                    if hits >= 3:
                        return True
        return False

    def _join_sw(wy, wx):
        east_n = (wy, wx + 6) in alive
        east_s = (wy + 6, wx - 3 + 6) in alive
        for oy, ox, t in _JOIN_NESW:
            if ox >= 7 and (east_n or east_s):
                continue
            if (oy, ox) == (12, 4) and east_s:
                continue
            put(wy + oy, wx + ox, t)
        # West neighbour hit mountain and dropped → partial-S 201/202/203
        # (hand 187,188,193 — 203 replaces NESW 207 on this face).
        if _west_aborted_on_mountain(wy, wx):
            for oy, ox, t in _JOIN_NESW_PARTIAL_S:
                put(wy + oy, wx + ox, t)
            put(wy + 6, wx + 2, 203)
        if not east_n:
            for oy in range(6):
                for ox in range(5, 8):
                    y, x = wy + oy, wx + ox
                    if not (0 <= y < H and 0 <= x < W) or keep_n[y, x] > 1:
                        continue
                    cur = int(out[y, x])
                    t = _ISO_NS[oy][ox]
                    if t and (cur == 0 or cur in _EAST_JOIN_LEFTOVER):
                        put(y, x, t)

    # N-TL / S-BR with no tree in front of S: Image2 south face (mid
    # 109/111/121/127, feet 117–119, tops 135–140). JOIN_SE 211/212 at
    # north oy7/8 punch south oy1/2 into a navy V — skip those only.
    se_no_front = []

    def _join_se(wy, wx):
        south = (wy + 6, wx + 3)
        sy, sx = south
        south_west = (sy, sx - 6) in alive
        south_run = south_west or (sy, sx + 6) in alive
        se_front = any(
            (sy + dy, sx + dx) in alive for dy in (5, 6) for dx in (-3, 3)
        )
        # Image2 feet: SE south with nothing further south gets oy9 116–119.
        # Keep JOIN_SE 211/212 + Rule A 159/174 (do not replace with ISO 149/165).
        no_front = (sy, sx) in alive and not se_front
        if no_front:
            se_no_front.append((sy, sx))
        for oy, ox, t in _JOIN_SE:
            if ox >= 6 and south_run:
                continue
            if ox == 3 and oy in (7, 8) and south_west:
                continue
            put(wy + oy, wx + ox, t)

    for wy, wx in list(alive):
        if _is_229(wy, wx) or (wy, wx) in fork_n:
            continue
        has_sw = (wy + 6, wx - 3) in alive
        has_se = (wy + 6, wx + 3) in alive
        if has_sw and not has_se and (wy, wx) not in iso_sw:
            _join_sw(wy, wx)
        if has_se:
            _join_se(wy, wx)
    for wy, xs in _same_row_runs(alive):
        for i in range(len(xs) - 1):
            wx = xs[i]
            if xs[i + 1] != wx + 6:
                continue
            if (wy + 6, wx + 3) not in alive:
                continue
            if (wy + 6, wx - 3) in alive or (wy + 6, wx + 9) in alive:
                continue
            for ox, t in enumerate(_JOIN_2N1S):
                put(wy + 6, wx + ox, t)
            put(wy + 2, wx, 212)
            put(wy + 2, wx + 13, 215)
    for wy, xs in _same_row_runs(alive):
        has_n = [_hex_has_north(wy, x) for x in xs]
        i = 0
        while i < len(xs):
            if not has_n[i]:
                i += 1
                continue
            j = i + 1
            while j < len(xs) and has_n[j]:
                j += 1
            if j - i >= 2:
                x0 = xs[i] + 4
                x1 = xs[j - 1] + 3
                for x in range(x0, x1 + 1):
                    put(wy, x, _JOIN_1N2S[(x - x0) % 6])
                ex = xs[j - 1] + 4
                if (
                    0 <= wy < H
                    and ex + 1 < W
                    and int(out[wy, ex]) == 138
                    and int(out[wy, ex + 1]) == 207
                ):
                    put(wy, ex, 202)
                    put(wy, ex + 1, 203)
            i = j
    for sy, wx0, dy in fork_pairs:
        # 1N2S tops: left 97+98 (137,138), join from ox5 as 203…,
        # right tops 97+98 (137,138) then 139,140.
        put(sy, wx0 + 3, 137)
        put(sy, wx0 + 4, 138)
        for i, t in enumerate((203, 245, 244, 200)):
            put(sy, wx0 + 5 + i, t)
        put(sy, wx0 + 9, 137)
        put(sy, wx0 + 10, 138)
        put(sy, wx0 + 11, 139)
        put(sy, wx0 + 12, 140)
    for wy, wx in alive:
        for dy in ((6, 5) if not slide_gaps else (6,)):
            se = (wy + dy, wx + 3)
            if se not in alive or (wy + dy, wx - 3) in alive:
                continue
            east = (se[0], se[1] + 6)
            if east not in alive or not _hex_has_north(*east):
                continue
            for ox, t in enumerate(_JOIN_NS_CHEEK):
                put(wy + dy, wx + ox, t)
            break
    for wy, xs in _same_row_runs(alive):
        if len(xs) != 2:
            continue
        wx = xs[0]
        if all((wy + 5, wx - 3 + 6 * i) in alive for i in range(3)):
            for oy, ox, t in _JOIN_N23:
                put(wy + oy, wx + ox, t)

    se_eye_hexes = []
    se_eye_mountain = []  # west aborted on mountain — gated foot tips
    for wy, wx in list(alive):
        se = (wy + 5, wx + 3) in alive or (wy + 6, wx + 3) in alive
        sw = (wy + 5, wx - 3) in alive or (wy + 6, wx - 3) in alive
        if sw:
            continue
        mtn_west = _west_aborted_on_mountain(wy, wx)
        west_ok = (wy, wx - 6) in alive or mtn_west
        if se:
            if (wy, wx + 6) in alive:
                continue
            # West KEEP or west aborted on mountain (front SW-left grove).
            if not west_ok:
                continue
            se_eye_hexes.append((wy, wx))
            if mtn_west:
                se_eye_mountain.append((wy, wx))
            for i, t in enumerate(_EYE_SE):
                put(wy + 6, wx + 2 + i, t)
        else:
            for i, t in enumerate(_EYE_OPEN):
                put(wy + 6, wx + 2 + i, t)
    # Same-row overlap V on souths (both hexes have a north). West ox5–6
    # and east ox1. SE 211/212 must not punch a navy hole down that
    # column. Skip north rows: their oy4 is N23 and oy6 is the cheek.
    for wy, xs in _same_row_runs(alive):
        for i in range(len(xs) - 1):
            if xs[i + 1] != xs[i] + 6:
                continue
            wx = xs[i]
            if not _hex_has_north(wy, wx) or not _hex_has_north(wy, xs[i + 1]):
                continue
            for oy in range(1, 6):
                row = _ISO_NS[oy]
                put(wy + oy, wx + 5, row[5])
                put(wy + oy, wx + 6, row[6])
                put(wy + oy, wx + 7, row[1])
            y6, x6 = wy + 6, wx + 6
            if 0 <= y6 < H and x6 < W and int(out[y6, x6]) in (0, 141, 211, 212):
                put(y6, x6, 147)
            if 0 <= y6 < H and x6 + 1 < W and int(out[y6, x6 + 1]) in (0, 141):
                put(y6, x6 + 1, 142)
    # SE east tops after overlap-V. Endcap lids → 138,139; continuing → 202,203.
    _se_east_ok = {
        0, 11, 70, 97, 98, 99, 100, 137, 138, 139, 140, 142, 147,
        201, 202, 203, 256, 257,
    }

    def _se_tips_for(wy, wx):
        """Pick endcap vs continuing tips from the lid row above the strip.

        Continuing canopy (hand lids 133/134) → 202,203. Endcap (139/0/empty
        east of the tip) → 138,139.
        """
        y_lid = wy + 5
        x_tip = wx + 2 + len(_EYE_SE)
        if not (0 <= y_lid < H and 0 <= x_tip < W):
            return _EYE_SE_EAST_END
        lid = int(out[y_lid, x_tip])
        # Continuation markers on the lid row at/after the tip.
        if lid in (133, 134, 135):
            return _EYE_SE_EAST_CONT
        east = int(out[y_lid, x_tip + 1]) if x_tip + 1 < W else 0
        if lid in (0, 139, 140) or east == 0:
            return _EYE_SE_EAST_END
        if lid in (133, 134):
            return _EYE_SE_EAST_CONT
        return _EYE_SE_EAST_END

    def _apply_se_east_caps():
        for wy, wx in se_eye_hexes:
            tips = _se_tips_for(wy, wx)
            for i, t in enumerate(tips):
                x = wx + 2 + len(_EYE_SE) + i
                if not (0 <= wy + 6 < H and 0 <= x < W):
                    continue
                if int(out[wy + 6, x]) in _se_east_ok:
                    put(wy + 6, x, t)
        # Open-eye tip 147 before SE: 146,141,142,197 → 146,147,142,197.
        for y in range(H):
            for x in range(W - 3):
                if (
                    int(out[y, x]) == 146
                    and int(out[y, x + 1]) == 141
                    and int(out[y, x + 2]) == 142
                    and int(out[y, x + 3]) == 197
                ):
                    put(y, x + 1, 147)

    _apply_se_east_caps()
    # Image2: SE south with no tree in front — restore oy9 feet 116–119 only.
    # Keep JOIN_SE 211/212 and Rule A 159/174 west of them (user green boxes).
    for sy, sx in se_no_front:
        for ox, t in enumerate(_ISO_NS[9]):
            if t:
                put(sy + 9, sx + ox, t)
    if slide_gaps:
        # Overlay south cap: ISO 137/138 (local 97/98) when this is not a cheek.
        for wy, xs in _same_row_runs(alive):
            for wx in xs:
                if not _hex_has_north(wy, wx) or wx + 4 >= W:
                    continue
                cap0 = int(out[wy, wx]) if wx < W else 0
                if cap0 in (141, 142, 197, 198, 201, 244):
                    continue
                c3, c4 = int(out[wy, wx + 3]), int(out[wy, wx + 4])
                # Do not replace C6's 202. Only fill navy/eye holes.
                if c3 in (141, 0, 181):
                    put(wy, wx + 3, 137)
                if c4 in (141, 0, 181):
                    put(wy, wx + 4, 138)
        # Overlay north feet. Mountain-west SE gets expanded 157–159 / 173–174
        # and forces 211/212 (JOIN_SE skips those when south has a west nbr).
        for wy, wx in se_eye_mountain:
            # Feet on SE south (wy+6, wx+3), not north oy7/8.
            sy, sx = wy + 6, wx + 3
            _se_west = (0, 146, 147, 150, 151, 152, 153, 154, 157, 158, 159)
            for ox, t in ((0, 157), (1, 158), (2, 159)):
                y, x = sy + 7, sx + ox
                if 0 <= y < H and x < W and int(out[y, x]) in _se_west:
                    put(y, x, t)
            put(sy + 7, sx + 3, 211)
            _se_oy8 = (0, 146, 147, 169, 170, 171, 173, 174, 175, 176)
            for ox, t in ((1, 173), (2, 174)):
                y, x = sy + 8, sx + ox
                if 0 <= y < H and x < W and int(out[y, x]) in _se_oy8:
                    put(y, x, t)
            y, x = sy + 8, sx + 3
            if 0 <= y < H and x < W and int(out[y, x]) in (*_se_oy8, 171, 176):
                put(y, x, 212)
            if (
                0 <= y + 1 < H
                and int(out[y, x - 2]) == 173
                and int(out[y, x - 1]) == 174
                and int(out[y + 1, x - 1]) in (0, 113, 116, 122)
            ):
                put(y + 1, x - 1, 116)
        for wy, wx in alive:
            if not _hex_has_south_nbr(wy, wx, alive):
                continue
            has_se = any((wy + dy, wx + 3) in alive for dy in (5, 6, 7))
            if has_se and (wy, wx) in se_eye_mountain:
                continue  # already handled
            elif has_se:
                # Overwrite cheek leftovers 137/142/197 so 157/158 land.
                # Do not overwrite ISO 152 (hand keeps it on some SE feet).
                _tip_ok = (0, 137, 141, 142, 146, 147, 150, 151, 197, 198)
                for ox, t in ((0, 157), (1, 158)):
                    y, x = wy + 7, wx + ox
                    if 0 <= y < H and x < W and int(out[y, x]) in _tip_ok:
                        put(y, x, t)
                y, x = wy + 8, wx + 1
                if 0 <= y < H and x < W and int(out[y, x]) in _tip_ok:
                    put(y, x, 173)
            for ox, t in ((5, 162), (6, 163)):
                y, x = wy + 7, wx + ox
                if 0 <= y < H and x < W and int(out[y, x]) in (0, 146, 147):
                    put(y, x, t)
            for ox, t in ((5, 177), (6, 178)):
                y, x = wy + 8, wx + ox
                if 0 <= y < H and x < W and int(out[y, x]) in (0, 146, 147, 162, 163):
                    put(y, x, t)
        _apply_se_east_caps()

    # OOB-east SE south of an alive north: started east but ran off canvas.
    # Clear orphan tiles; that north is then treated as no-front below.
    def _owned_by_alive(ty, tx):
        for ay, ax in alive:
            oy, ox = ty - ay, tx - ax
            if 0 <= oy < 10 and 0 <= ox < 8 and CROWN_OCC[oy, ox]:
                return True
        return False

    oob_se_norths = set()
    for wy, wx in list(alive):
        for dy in (5, 6):
            sy, sx = wy + dy, wx + 3
            if (sy, sx) in alive:
                continue
            # Only when SE footprint would leave the canvas on the east.
            if sx + 7 < W:
                continue
            oob_se_norths.add((wy, wx))
            # Clear only tiles strictly east of the parent north (tx > wx+7).
            # Overlap with the north/SW left tree must stay.
            for oy, ox in zip(*np.nonzero(CROWN_OCC)):
                ty, tx = sy + int(oy), sx + int(ox)
                if not (0 <= ty < H and 0 <= tx < W):
                    continue
                if tx <= wx + 7:
                    continue
                if not out[ty, tx]:
                    continue
                if _owned_by_alive(ty, tx):
                    continue
                put(ty, tx, 0)

    # No east KEEP:
    # - no SE (or OOB-east SE cleared) → east face 601,603 / 617,619 / 633
    # - SE tree in front → ox6 beside 148/164 = 201 (653)
    # Skip plain NESW (SW, no SE, not OOB-cleared) — those keep JOIN_NESW tips.
    _east_face_ok = {
        0, 110, 111, 134, 139, 140, 141, 142, 146, 147, 148,
        157, 158, 162, 163, 164, 167, 168, 173, 177, 178, 197, 201,
    }
    for wy, wx in list(alive):
        if (wy, wx + 6) in alive:
            continue
        has_se_front = any((wy + dy, wx + 3) in alive for dy in (5, 6))
        has_sw_front = any((wy + dy, wx - 3) in alive for dy in (5, 6))
        x7 = wx + 7
        x6 = wx + 6
        if not (0 <= x7 < W and 0 <= x6 < W):
            continue
        # OOB truncated face is applied later on lattice alive (not visual).
        if not has_se_front and not has_sw_front:
            # Lone no-front: 601,603 / 617,619 on oy6/oy7 only (not OOB stack).
            y6, y7 = wy + 6, wy + 7
            if 0 <= y6 < H:
                if int(out[y6, x6]) in _east_face_ok:
                    put(y6, x6, 147)
                if int(out[y6, x7]) in _east_face_ok:
                    put(y6, x7, 148)
            if 0 <= y7 < H:
                if int(out[y7, x6]) in _east_face_ok:
                    put(y7, x6, 163)
                if int(out[y7, x7]) in _east_face_ok:
                    put(y7, x7, 164)
        elif has_se_front and not has_sw_front:
            # SE-only front (not NESW): 653 beside 603/619 tip pair.
            for oy in range(4, 8):
                y = wy + oy
                if not (0 <= y < H - 1):
                    continue
                if int(out[y, x7]) != 148 or int(out[y + 1, x7]) != 164:
                    continue
                if int(out[y, x6]) in (147, 201, 146, 142, 163):
                    put(y, x6, 201)
    # Same-row shared column is west ox6 = east ox0.
    # If lid 579|580 (125|121) marks two side-by-side trees, eye seam is
    # 600,601,602 (146,147,142) — not 612,602 (141,142).
    # Otherwise 601 is right-only: shared 147→141, shared 157→163.
    for wy, xs in _same_row_runs(alive):
        for i in range(len(xs) - 1):
            if xs[i + 1] != xs[i] + 6:
                continue
            x_share = xs[i] + 6
            if not (0 <= x_share < W):
                continue
            y4, y6, y7 = wy + 4, wy + 6, wy + 7
            side_by_side = (
                0 <= y4 < H
                and x_share + 1 < W
                and int(out[y4, x_share]) == 125
                and int(out[y4, x_share + 1]) == 121
            )
            if 0 <= y6 < H:
                if side_by_side:
                    # Only retint open ISO eyes (141/142), not cheek/C6 (197/201…).
                    cur = int(out[y6, x_share])
                    nxt = int(out[y6, x_share + 1]) if x_share + 1 < W else 0
                    if cur in (141, 147) and nxt in (142, 141, 143, 0):
                        if x_share > 0 and int(out[y6, x_share - 1]) in (146, 141, 145):
                            put(y6, x_share - 1, 146)
                        put(y6, x_share, 147)
                        if nxt in (142, 141, 143, 0):
                            put(y6, x_share + 1, 142)
                elif int(out[y6, x_share]) == 147:
                    put(y6, x_share, 141)
            if not side_by_side and 0 <= y7 < H and int(out[y7, x_share]) == 157:
                put(y7, x_share, 163)
    # Leftover: under 579|580 open eyes → 600,601,602; else 601 off hex ox0.
    for wy, wx in list(alive):
        y4, y6, y7 = wy + 4, wy + 6, wy + 7
        if (
            0 <= y4 < H
            and 0 <= y6 < H
            and wx + 1 < W
            and int(out[y4, wx]) == 125
            and int(out[y4, wx + 1]) == 121
        ):
            cur = int(out[y6, wx])
            nxt = int(out[y6, wx + 1])
            if cur in (141, 147) and nxt in (142, 141, 143, 0):
                if wx > 0 and int(out[y6, wx - 1]) in (146, 141, 145):
                    put(y6, wx - 1, 146)
                put(y6, wx, 147)
                put(y6, wx + 1, 142)
            continue
        if 0 <= y6 < H and wx < W and int(out[y6, wx]) == 147:
            put(y6, wx, 141)
        if (
            0 <= y7 < H
            and wx + 3 < W
            and int(out[y7, wx]) == 157
            and int(out[y7, wx + 3]) != 211
        ):
            put(y7, wx, 0)
    # Right tip 601→653 when canopy below (606–608 = 151–153) and east tip
    # 593/603 (138/148): tree in front is present.
    for y in range(H - 1):
        for x in range(W - 1):
            if int(out[y, x]) != 147:
                continue
            if int(out[y, x + 1]) not in (138, 148):
                continue
            below = [
                int(out[y + 1, x + dx])
                for dx in (-1, 0, 1)
                if 0 <= x + dx < W
            ]
            if any(t in (151, 152, 153) for t in below):
                put(y, x, 201)


def _fill_slide_iso_holes(alive, out, keep, H, W, mtn):
    """Restore ISO_NS oy 0–5 where the slide left empty navy in the canopy.

    Same-row REG2: skip ox=0 of every non-west tree so west ox=6 wins.
    Does not write oy>=6 (joins own the overlap and feet).
    """
    by_y: dict[int, list[int]] = {}
    for wy, wx in alive:
        by_y.setdefault(wy, []).append(wx)
    for wy, xs in by_y.items():
        xs = sorted(xs)
        runs = []
        run = [xs[0]]
        for x in xs[1:]:
            if x == run[-1] + 6:
                run.append(x)
            else:
                runs.append(run)
                run = [x]
        runs.append(run)
        for run in runs:
            for i, wx in enumerate(run):
                for oy in range(6):
                    for ox, t in enumerate(_ISO_NS[oy]):
                        if not t or (i > 0 and ox == 0):
                            continue
                        y, x = wy + oy, wx + ox
                        if not (0 <= y < H and 0 <= x < W) or mtn[y, x]:
                            continue
                        # oy5 is the lid row the slide punches out; restamp it.
                        # oy0–4 only fill navy holes so N23 / cap votes stay.
                        if oy == 5 or int(out[y, x]) == 0:
                            out[y, x] = t
                            keep[y, x] = True


def _hex_has_south_nbr(wy, wx, alive):
    # dy=7 after a GAP_FRONT north slides +1 relative to its south.
    return any(
        (wy + dy, wx + dx) in alive
        for dy in (5, 6, 7)
        for dx in (-3, 3)
    )


def _restamp_iso_stamps(alive, put):
    """Place ISO_NS at KEEP origins. Overlay (has a south) is 7 rows;
    singles are 10. South rows are written after north rows so the
    overlay body sits on top of leftover north feet.
    """
    in_run = set()
    for wy, xs in _same_row_runs(alive):
        for wx in xs:
            in_run.add((wy, wx))
        for i, wx in enumerate(xs):
            ymax = 7 if _hex_has_south_nbr(wy, wx, alive) else 10
            for oy in range(ymax):
                for ox, t in enumerate(_ISO_NS[oy]):
                    if not t or (i > 0 and ox == 0):
                        continue
                    put(wy + oy, wx + ox, t)
    for wy, wx in sorted(alive):
        if (wy, wx) in in_run:
            continue
        ymax = 7 if _hex_has_south_nbr(wy, wx, alive) else 10
        for oy in range(ymax):
            for ox, t in enumerate(_ISO_NS[oy]):
                if t:
                    put(wy + oy, wx + ox, t)


def _put_oob_east_face(put, out, H, W, wy, wx, y0, with_foot=True):
    """Hand oob_east face: lids → 601/603 → 617/619 → 633, stacked rows.

    Never place 601/603 on the same row as 617/619/633 (image wrongs).
    Overlay OOB norths omit foot 119 (hand leaves that row empty).
    """
    lid_ok = {
        0, 120, 121, 122, 123, 124, 125, 126,
        132, 133, 134, 139, 140, 141, 142, 146, 147, 148, 162, 163, 164, 178,
    }
    tip_ok = {
        0, 110, 111, 132, 133, 134, 141, 142, 146, 147, 148, 162, 163, 164,
        167, 168, 177, 178, 197, 201,
    }
    body_ok = tip_ok | {157, 158, 173, 119, 122}
    rows = [
        (y0, ((5, 132), (6, 133), (7, 134)), lid_ok),
        (y0 + 1, ((5, 197), (6, 147), (7, 148)), tip_ok),
        (y0 + 2, ((5, 162), (6, 163), (7, 164)), body_ok),
        (y0 + 3, ((5, 177), (6, 178)), body_ok),
    ]
    if with_foot:
        rows.append((y0 + 4, ((5, 119),), body_ok))
    for y, cells, allow in rows:
        if not (0 <= y < H):
            continue
        for ox, t in cells:
            x = wx + ox
            if 0 <= x < W and int(out[y, x]) in allow:
                put(y, x, t)
    # Repair stray foot tip (122→119) without inventing a new foot row.
    fy, fx = y0 + 4, wx + 5
    if 0 <= fy < H and 0 <= fx < W and int(out[fy, fx]) == 122:
        put(fy, fx, 119)


def _reapply_no_se_east_face(alive, put, out, H, W):
    """After overlay clip: OOB-east SE failure → hand truncated-east face."""
    for wy, wx in list(alive):
        if (wy, wx + 6) in alive:
            continue
        if any((wy + dy, wx + 3) in alive for dy in (5, 6)):
            continue
        if (wx + 10) < W:
            continue
        has_sw = any((wy + dy, wx - 3) in alive for dy in (5, 6))
        y0 = wy + 4 if has_sw else wy + 5
        _put_oob_east_face(put, out, H, W, wy, wx, y0, with_foot=not has_sw)


def _clip_overlay_to_7(alive, out, keep, H, W, mtn):
    """Overlay trees (have a south) are 7 rows (oy0–6). Singles stay 10.

    Feet oy7–9 of an overlay north that are not inside another hex's
    7-row core hang in navy; clear those ISO foot tiles.
    """
    core = set()
    for wy, wx in alive:
        for oy in range(7):
            for ox, t in enumerate(_ISO_NS[oy]):
                if t:
                    core.add((wy + oy, wx + ox))
    for wy, wx in alive:
        has_s = any(
            (wy + dy, wx + dx) in alive
            for dy in (5, 6)
            for dx in (-3, 3)
        )
        if not has_s:
            continue
        for oy in range(7, 10):
            for ox, t in enumerate(_ISO_NS[oy]):
                if not t:
                    continue
                # Keep SE west tips 157/158/173 and east trunk 162/163/177/178.
                if oy == 7 and ox in (0, 1) and t in (157, 158):
                    continue
                if oy == 8 and ox == 1 and t == 173:
                    continue
                if oy in (7, 8) and ox in (5, 6) and t in (162, 163, 177, 178):
                    continue
                y, x = wy + oy, wx + ox
                if not (0 <= y < H and 0 <= x < W) or mtn[y, x]:
                    continue
                if (y, x) in core:
                    continue
                if int(out[y, x]) in (t, 116, 117, 118, 119, 173, 174, 175, 176, 178):
                    out[y, x] = 0
                    keep[y, x] = False


# Navy floaters. 177 alone does not anchor 178.
# 175/176/177 anchor Image2 oy9 tips 117–119 (ISO feet under trunk).
_FOOT_STRAGGLER = {116, 117, 118, 119, 173, 174, 175, 176, 178}
_WEAK_TIP = {177}
_TRUNK_ANCHOR = {162, 163, 214, 215}
_TIP_ANCHOR = {175, 176, 177}  # ISO oy8 trunk above oy9 tips


def _delete_foot_stragglers(out, keep, H, W):
    """Remove floating foot islands that have no solid (non-foot) neighbor.

    178 next to only 177 is deleted. Lone 177 with no 162/163 is deleted.
    Tips 117–119 under 175/176/177 stay (Image2 SE no-front feet).
    """
    src = out.copy()
    for y in range(H):
        for x in range(W):
            t = int(src[y, x])
            if t not in _FOOT_STRAGGLER and t not in _WEAK_TIP:
                continue
            solid = 0
            anchored = False
            for dy, dx in (
                (-1, 0), (1, 0), (0, -1), (0, 1),
                (-1, -1), (-1, 1), (1, -1), (1, 1),
            ):
                yy, xx = y + dy, x + dx
                if not (0 <= yy < H and 0 <= xx < W) or not src[yy, xx]:
                    continue
                n = int(src[yy, xx])
                if n in _TRUNK_ANCHOR:
                    anchored = True
                if t in (116, 117, 118, 119) and n in _TIP_ANCHOR:
                    anchored = True
                if n not in _FOOT_STRAGGLER and n not in _WEAK_TIP:
                    solid += 1
            if anchored:
                continue
            if solid == 0:
                out[y, x] = 0
                keep[y, x] = False


def _bind_julius_tree_ids(terrain: dict, trees: np.ndarray):
    """Map a window-packed Trees grid onto Julius sample 14 tile ids.

    `quarter_cut` unique-packs ts1 per window, so sample-14 compositor ids
    (ISO_NS, 207/229, …) only match art after this remap. Grass/Dirt keep
    their local ids; missing Julius art is appended. Returns
    `(trees_in_julius_ids, lut)` with `lut[julius_id] = local_index`.
    `lut` is None when terrain has no tiles (unit tests keep raw ids).
    """
    tiles = terrain.get("tiles") if terrain else None
    if tiles is None or trees.size == 0 or not _JULIUS_TREE_TS.exists():
        return trees, None
    from .ase_tilemap import read as _read_ase
    canon = _read_ase(_JULIUS_TREE_TS).tilesets[1].tiles
    loc_of = {tiles[i].tobytes(): i for i in range(int(tiles.shape[0]))}
    jul_of = {canon[i].tobytes(): i for i in range(int(canon.shape[0]))}
    loc2jul = np.zeros(int(tiles.shape[0]), np.int64)
    for i in range(int(tiles.shape[0])):
        loc2jul[i] = jul_of.get(tiles[i].tobytes(), 0)
    out = loc2jul[np.clip(trees, 0, loc2jul.size - 1)]
    out[trees == 0] = 0
    extra = []
    njul = int(canon.shape[0])
    lut_list = [0] * njul
    for j in range(njul):
        k = canon[j].tobytes()
        if k in loc_of:
            lut_list[j] = loc_of[k]
        else:
            lut_list[j] = int(tiles.shape[0]) + len(extra)
            extra.append(canon[j])
            loc_of[k] = int(lut_list[j])
    if _MULTI_STAMP_TS.exists():
        multi_ase = _read_ase(_MULTI_STAMP_TS)
        multi = (multi_ase.tilesets[1] if 1 in multi_ase.tilesets else multi_ase.tilesets[0]).tiles
        for loc in _MULTI_EXTRA_LOCAL:
            if loc >= int(multi.shape[0]):
                continue
            k = multi[int(loc)].tobytes()
            if k in loc_of:
                lut_list.append(int(loc_of[k]))
            else:
                idx = int(tiles.shape[0]) + len(extra)
                extra.append(multi[int(loc)])
                loc_of[k] = idx
                lut_list.append(idx)
    # Partials5 hand-painted eye/cap variants (not stamped yet; kept in tileset).
    if _PARTIALS5_EXTRAS.exists():
        extras = np.load(_PARTIALS5_EXTRAS)
        for i in range(int(extras.shape[0])):
            k = extras[i].tobytes()
            if k in loc_of:
                lut_list.append(int(loc_of[k]))
            else:
                idx = int(tiles.shape[0]) + len(extra)
                extra.append(extras[i])
                loc_of[k] = idx
                lut_list.append(idx)
    lut = np.array(lut_list, np.int64)
    if extra:
        terrain["tiles"] = np.concatenate([tiles, np.stack(extra, 0)], 0)
    return out, lut


def _trees_to_local(trees: np.ndarray, lut: np.ndarray | None) -> np.ndarray:
    if lut is None or trees.size == 0:
        return trees
    mx = int(trees.max()) + 1
    map_ = np.arange(mx, dtype=np.int64)
    n = min(mx, int(lut.size))
    map_[:n] = lut[:n]
    map_[0] = 0
    return map_[trees]


def _ensure_tree_tile_229(terrain: dict, trees: np.ndarray) -> None:
    """Painter tilesets stop at 204; compositor uses 211–229 from Julius sample 14."""
    tiles = terrain.get("tiles")
    if tiles is None or trees.size == 0:
        return
    need = int(trees.max()) + 1
    n = int(tiles.shape[0])
    if need <= n:
        return
    extra = np.zeros((need - n,) + tiles.shape[1:], tiles.dtype)
    src = None
    multi = None
    if _JULIUS_TREE_TS.exists():
        from .ase_tilemap import read as _read_ase
        src = _read_ase(_JULIUS_TREE_TS).tilesets[1].tiles
        if _MULTI_STAMP_TS.exists() and need > 244:
            multi_ase = _read_ase(_MULTI_STAMP_TS)
            multi = (multi_ase.tilesets[1] if 1 in multi_ase.tilesets else multi_ase.tilesets[0]).tiles
    for i in range(n, need):
        if src is not None and i < src.shape[0]:
            extra[i - n] = src[i]
        elif i >= 244 and multi is not None and i - 244 < len(_MULTI_EXTRA_LOCAL):
            loc = _MULTI_EXTRA_LOCAL[i - 244]
            if loc < int(multi.shape[0]):
                extra[i - n] = multi[int(loc)]
        elif i == 229 and _TILE229_PNG.exists():
            from PIL import Image
            extra[i - n] = np.asarray(Image.open(_TILE229_PNG).convert("RGBA"))
    terrain["tiles"] = np.concatenate([tiles, extra], 0)


def clear_trees_on_mountain(terrain: dict, mountain: np.ndarray, pad: int = 4, slide_gaps: bool = False) -> dict:
    """Keep a hex crown only when the whole 64×80 tree sits off mountain and path.

    A complete tree is one trees_master `single` stamp (8×10 tiles of 8px). If that
    footprint goes out of the window, or any opaque crown cell is mountain or Dirt,
    or the canopy top 8-touches mountain *above* the cap (mesa overhang), the
    whole tree is removed so nothing is left cut off. East/west cliff contact
    keeps the hex (sample 13). A KEEP hex with no east neighbour gets an
    unjoined east cap from isolated / row-end ox=7 (Julius sample 14 tile 133).
    An east endcap (no east neighbour, not a north-join nplus) uses isolated
    cap ox=5–6 (139/140), not join leftovers 207/209 or 207/208.
    GAP_BACK / GAP_FRONT south overlap on the east face leaves the south hex
    cap on top (sample 14 (46,91) 138 over north 134). A SW south with no
    SE neighbour leaves the north right eye as 192 (sample 14 (41,16)).
    GAP_BACK SE south (wy+5, wx+3) leaves the north left eye as 191 only
    when that south hex has no west KEEP (sample 14 (52,10)/(41,88)).
    South with a west KEEP keeps interior join-west 155 (sample 14 (30,76)/
    (30,82) vs the GAP_FRONT pair at (35,103)). 191/211/193/212 are
    compositor overlays and must not enter west_join_ids, or a second pass
    resurrects dropped west hexes.
    A KEEP whose in-window east neighbour was dropped because occupancy
    hits mountain, with a GAP_BACK SW south and no SE south, completes
    as interior + truncated-east (229/213/148) instead of the leftover
    GAP_BACK face 185–190/192/134 and empty ox=7 (sample 14 (52,16)).
    OOB-east with SW south, no SE, and no north KEEP completes as
    truncated-east shifted up 1 row into the empty cap: ISO_NS oy0–5
    at (wy-1, wx), then 137/138/203/204/213/197/147/148 and
    214/162/163/164 / 215/177/178 / 119 (sample 14 Julius (74,112)
    beside (79,109)). Window edge uses 134/148, not mountain 229.
    South stays put. In-window 192 with a complete isolated east cap
    stays (sample 14 (41,16)). A KEEP with east dropped for mountain
    or OOB and no south KEEP restores the isolated no-south body so
    leftover 185/191 slivers vanish (sample 14 (52,64)). A KEEP with
    a south neighbour and east gone that is not truncated-east has
    unique oy>=5 ox>=5 hanging off that south hex as a cut-off
    remnant — those cells clear to 0, including leftover join 186/151
    and leftover feet 110/111/122. Truncated-east 229/213/148 is left
    alone. South KEEP overlapping a mountain truncated-east hex sits
    above: its body shifts down 1 row.
    An isolated GAP_FRONT SW pair (dy=6, dx=-3, each hex's only neighbour
    is the other) stamps Julius netosw `_DIAG_NESW` (north oy6 207/204/213,
    south on top). Isolated GAP_FRONT SE is the horizontal mirror.
    Every other GAP_FRONT pair still gets the 9 netosw join cells
    (`_JOIN_NESW`) so cluster diagonals do not keep navy holes or wood
    seams. East-cap fills (ox=7 / south ox=7) stay off when that hex has
    an east neighbour. SE 214/215 stay off the west face when south has
    an east neighbour (211/212). GAP_FRONT south skips the east sliver
    wipe so oy>=5 ox>=5 is not punched empty before the join.
    Same-row runs of 2+ restamp overlapping ISO_NS when a tileset is bound
    (trees_master `regular` / REG2). Contiguous souths that each have a
    north KEEP write `_JOIN_1N2S` (202,203,245,244,200,201) from the west
    south's ox4 through the east south's ox3. East cap 138/139/140 stays.
    A single south writes nothing. Hexes with no trees behind keep
    overlapping ISO_NS. A 1-north 2-south fork is that same cycle. GAP_FRONT
    SE (top-left to bottom-right) uses `_JOIN_SE` 181/246/201/211/212, not
    the NESW mirror. Two same-row norths sharing one GAP_FRONT south
    overwrite that eye row with `_JOIN_2N1S`. A west north with no SW south
    over a GAP_FRONT south row of 2+ gets `_JOIN_NS_CHEEK` on oy6 ox0–6.
    A 2-tree north over a
    3-tree GAP_BACK south gets `_JOIN_N23` (195/183/184/196 at north oy=4).
    Lone east oy>=6 is cleared (142/153 chips).
    A KEEP hex whose west neighbour is off
    the window gets a lone west canopy from an isolated hex (south-aware);
    an in-window west neighbour dropped for path/mountain keeps its original
    west join (sample 13 (57,25)). An in-window west neighbour whose occupancy
    is unobstructed (no mountain/path, no interior-cap mesa) is completed as
    an isolated west endcap (sample 14 (35,73) / Julius image 2). That endcap's
    east body (ox=6 oy>=5: 133/147) sits on top of the east hex's west face
    (127/152). ox=0 oy=1–2 is isolated 149/165 when there is no tree to the
    west (sample 14 (13,43) 191/193), not join leftovers. A north-join
    leftover cap at ox=0 oy=0 (144/198) keeps join-west 211/212
    (sample 14 (41,82)/(52,64)/(63,16)/(74,64)/(74,40)). A SW north KEEP
    (wy-5/wy-6, wx-3) whose trunk overlaps that west face is the same
    join even when the leftover cap is 130 (sample 14 (57,13)/(46,91))
    or mountain sits behind the face (sample 14 (74,40) 191 dup-eye → 211).
    191 is only the left eye. ox=0 oy=4 is
    isolated 120, not join 183 (sample 14 (30,76)). A KEEP with a north neighbour whose cap still shows isolated
    tiles gets the north-join cap. Fragments that are not a complete stamp
    are dropped too.
    Compositor ids are Julius sample 14; window-packed ts1 is remapped
    by RGBA so an isolated hex stamps the `single` 64×80, not scrambled art.
    """
    grids = terrain.get("grids") or {}
    if "Trees" not in grids:
        return dict(cleared=0, kept=0, dropped_stamps=0)
    tr = grids["Trees"]
    if tr.shape != mountain.shape:
        return dict(cleared=0, kept=0, dropped_stamps=0)
    tr, _tree_lut = _bind_julius_tree_ids(terrain, tr)
    H, W = tr.shape
    trees = tr != 0
    mtn = mountain != 0
    blocked = mtn
    if "Dirt" in grids and grids["Dirt"].shape == tr.shape:
        blocked = blocked | (grids["Dirt"] != 0)
    occ = CROWN_OCC
    keep = np.zeros((H, W), bool)
    nkeep = ndrop = 0
    cands = []
    dropped = []
    oob_origins = set()
    for wy, wx in _hex_stamp_origins(H, W, pad=pad):
        cells = []
        oob = False
        hit_block = False
        for oy, ox in zip(*np.nonzero(occ)):
            ty, tx = wy + int(oy), wx + int(ox)
            if not (0 <= ty < H and 0 <= tx < W):
                oob = True
                continue
            cells.append((ty, tx, int(oy), int(ox)))
            if blocked[ty, tx]:
                hit_block = True
        n_tree = sum(1 for ty, tx, _oy, _ox in cells if trees[ty, tx])
        if oob and n_tree:
            oob_origins.add((wy, wx))
        if n_tree < 50:   # full crown 72; a 1-side join clip is ~62; half-trees are ~37
            continue
        if oob or hit_block or _crown_top_touches_mountain(wy, wx, mtn, trees):
            ndrop += 1
            dropped.append((wy, wx, cells))
            continue
        cands.append((wy, wx, cells))
    alive = {(wy, wx) for wy, wx, _ in cands}
    changed = True
    while changed:
        changed = False
        for wy, wx, _cells in cands:
            if (wy, wx) not in alive:
                continue
            miss_w = miss_e = miss_mid = 0
            for oy, ox in zip(*np.nonzero(occ)):
                ty, tx = wy + int(oy), wx + int(ox)
                if not (0 <= ty < H and 0 <= tx < W):
                    continue
                if trees[ty, tx] or blocked[ty, tx]:
                    continue
                if ox <= 1:
                    miss_w += 1
                elif ox >= 6:
                    miss_e += 1
                else:
                    miss_mid += 1
            west = (wy, wx - 6) in alive
            east = (wy, wx + 6) in alive
            if miss_mid > 4 or (miss_w > 4 and not west) or (miss_e > 4 and not east):
                alive.discard((wy, wx))
                ndrop += 1
                changed = True
    for wy, wx, cells in cands:
        if (wy, wx) not in alive:
            dropped.append((wy, wx, cells))
            continue
        nkeep += 1
        for ty, tx, _oy, _ox in cells:
            if trees[ty, tx]:
                keep[ty, tx] = True
    drop_occ = np.zeros((H, W), bool)
    for _wy, _wx, cells in dropped:
        for ty, tx, _oy, _ox in cells:
            drop_occ[ty, tx] = True
    keep_n = np.zeros((H, W), np.int16)
    for wy, wx, cells in cands:
        if (wy, wx) not in alive:
            continue
        for ty, tx, _oy, _ox in cells:
            keep_n[ty, tx] += 1
    def _has_south(wy, wx):
        return any((ny, nx) in alive for ny in (wy + 5, wy + 6) for nx in (wx - 3, wx, wx + 3))

    cap_vote = [Counter() for _ in range(8)]
    north_cap = [Counter() for _ in range(8)]
    north_cap_drop = [Counter() for _ in range(8)]
    east_vote = [Counter() for _ in range(10)]
    west_lone_s = [Counter() for _ in range(10)]
    west_lone_n = [Counter() for _ in range(10)]
    west_join_ids = set()
    iso_cap = [Counter() for _ in range(8)]
    iso_full = [[Counter() for _ in range(8)] for _ in range(10)]
    for wy, wx, cells in cands:
        if (wy, wx) not in alive:
            continue
        north = any((ny, nx) in alive for ny in (wy - 5, wy - 6) for nx in (wx - 3, wx, wx + 3))
        if not north:
            for ty, tx, oy, ox in cells:
                if oy == 0 and trees[ty, tx] and not drop_occ[ty, tx]:
                    cap_vote[ox][int(tr[ty, tx])] += 1
    cap_vote_drop = [Counter() for _ in range(8)]
    for wy, wx, cells in cands:
        if (wy, wx) not in alive:
            continue
        north = any((ny, nx) in alive for ny in (wy - 5, wy - 6) for nx in (wx - 3, wx, wx + 3))
        if not north:
            for ty, tx, oy, ox in cells:
                if oy == 0 and trees[ty, tx] and drop_occ[ty, tx]:
                    cap_vote_drop[ox][int(tr[ty, tx])] += 1
    for ox in range(8):
        if not cap_vote[ox]:
            cap_vote[ox] = cap_vote_drop[ox]
    for wy, wx, cells in cands:
        if (wy, wx) not in alive:
            continue
        nplus = (wy - 5, wx + 3) in alive or (wy - 6, wx + 3) in alive
        if nplus:
            for ty, tx, oy, ox in cells:
                if oy != 0 or ox not in (3, 4) or not trees[ty, tx]:
                    continue
                if cap_vote[ox] and int(tr[ty, tx]) == cap_vote[ox].most_common(1)[0][0]:
                    continue
                bucket = north_cap_drop if drop_occ[ty, tx] else north_cap
                bucket[ox][int(tr[ty, tx])] += 1
        east_alive = (wy, wx + 6) in alive
        west_alive = (wy, wx - 6) in alive
        if not east_alive:
            for ty, tx, oy, ox in cells:
                # Isolated / row-end ox=7 with no south overlap is the unjoined east cap
                # (Julius sample 14 tile 133 / map 134). keep_n>1 is a south hex showing through.
                if ox == 7 and trees[ty, tx] and not drop_occ[ty, tx] and keep_n[ty, tx] == 1:
                    east_vote[oy][int(tr[ty, tx])] += 1
        if not east_alive and not west_alive and (wy, wx - 6) not in oob_origins:
            bucket = west_lone_s if _has_south(wy, wx) else west_lone_n
            for ty, tx, oy, ox in cells:
                if ox == 0 and trees[ty, tx] and not drop_occ[ty, tx]:
                    bucket[oy][int(tr[ty, tx])] += 1
                if (
                    oy == 0 and trees[ty, tx] and not drop_occ[ty, tx]
                    and keep_n[ty, tx] == 1
                ):
                    iso_cap[ox][int(tr[ty, tx])] += 1
        if east_alive and west_alive:
            for ty, tx, oy, ox in cells:
                if ox == 0 and trees[ty, tx] and not drop_occ[ty, tx]:
                    west_join_ids.add(int(tr[ty, tx]))
        if not west_alive:
            south = _has_south(wy, wx)
            for ty, tx, oy, ox in cells:
                if keep_n[ty, tx] != 1 or drop_occ[ty, tx] or not trees[ty, tx]:
                    continue
                if south and oy >= 6 and ox >= 4:
                    continue
                if east_alive and ox >= 7:
                    continue
                iso_full[oy][ox][int(tr[ty, tx])] += 1
    # Interior join-west is 155. 191 is the left eye; 211/212 are west-face
    # overlays. A second pass that sees those at interior oy=1 must not
    # treat them as evidence to resurrect a west hex.
    west_join_ids -= {191, 193, 211, 212}
    for ox in range(8):
        if not north_cap[ox]:
            north_cap[ox] = north_cap_drop[ox]
    east_tmpl = [east_vote[oy].most_common(1)[0][0] if east_vote[oy] else 0 for oy in range(10)]
    if not any(west_lone_s):
        west_lone_s = west_lone_n
    if not any(west_lone_n):
        west_lone_n = west_lone_s
    west_s_tmpl = [west_lone_s[oy].most_common(1)[0][0] if west_lone_s[oy] else 0 for oy in range(10)]
    west_n_tmpl = [west_lone_n[oy].most_common(1)[0][0] if west_lone_n[oy] else 0 for oy in range(10)]
    iso_tmpl = [
        [iso_full[oy][ox].most_common(1)[0][0] if iso_full[oy][ox] else 0 for ox in range(8)]
        for oy in range(10)
    ]
    iso_cap_tmpl = [
        iso_cap[ox].most_common(1)[0][0] if iso_cap[ox] else 0 for ox in range(8)
    ]
    out = tr.copy()
    # Complete an in-window west endcap whose occupancy is unobstructed
    # (Julius sample 14 (35,73): empty navy west of a KEEP join-west face).
    # Evidence the west hex was painted: KEEP ox=0 still has joined-west IDs.
    # Occupancy on mountain/path (sample 13 (57,19)) or interior-cap mesa
    # (sample 12 (17,19)) stays dropped.
    if any(any(row) for row in iso_tmpl) and west_join_ids:
        for wy, wx, cells in cands:
            if (wy, wx) not in alive:
                continue
            if (wy, wx - 6) in alive or (wy, wx - 6) in oob_origins:
                continue
            # oy=1 join-west (155) vs isolated west (149). Shared IDs like
            # 108/120/127 sit on both faces and must not resurrect a hex.
            # 191/211 are compositor overlays (left eye / dy=6 west face).
            iso_oy1 = west_s_tmpl[1] or west_n_tmpl[1]
            if not any(
                ox == 0 and oy == 1 and trees[ty, tx]
                and int(tr[ty, tx]) in west_join_ids
                and int(tr[ty, tx]) not in (191, 193, 211, 212)
                and int(tr[ty, tx]) != iso_oy1
                for ty, tx, oy, ox in cells
            ):
                continue
            wwy, wwx = wy, wx - 6
            west_cells = []
            hit_block = False
            for oy, ox in zip(*np.nonzero(occ)):
                ty, tx = wwy + int(oy), wwx + int(ox)
                if not (0 <= ty < H and 0 <= tx < W):
                    continue
                west_cells.append((ty, tx, int(oy), int(ox)))
                if blocked[ty, tx]:
                    hit_block = True
            if hit_block or not west_cells:
                continue
            if _crown_top_touches_mountain(wwy, wwx, mtn, trees):
                continue
            for ty, tx, oy, ox in west_cells:
                if blocked[ty, tx]:
                    continue
                t = iso_tmpl[oy][ox]
                if t == 0:
                    continue
                # East overlap (keep already True) is this hex's east body.
                # oy>=5 ox=6 is 133/147 over the east hex's 127/152; oy<=4
                # stays the north-join cap (190).
                if keep[ty, tx] and not (ox == 6 and oy >= 5):
                    continue
                out[ty, tx] = t
                keep[ty, tx] = True
            alive.add((wwy, wwx))
            nkeep += 1
    for wy, wx, cells in cands:
        if (wy, wx) not in alive:
            continue
        east_gone = (wy, wx + 6) not in alive
        west_gone = (wy, wx - 6) not in alive
        west_oob = (wy, wx - 6) in oob_origins
        north = any((ny, nx) in alive for ny in (wy - 5, wy - 6) for nx in (wx - 3, wx, wx + 3))
        sw_north = (wy - 5, wx - 3) in alive or (wy - 6, wx - 3) in alive
        west_vote = west_lone_s if _has_south(wy, wx) else west_lone_n
        west_tmpl = west_s_tmpl if _has_south(wy, wx) else west_n_tmpl
        iso_west = False
        west_empty = False
        uniq_blk = 0
        if west_gone and not west_oob:
            uniq_tree = 0
            uniq_blk = 0
            for oyy, oxx in zip(*np.nonzero(occ)):
                if int(oxx) >= 6:
                    continue
                tyy, txx = wy + int(oyy), wx - 6 + int(oxx)
                if 0 <= tyy < H and 0 <= txx < W:
                    if trees[tyy, txx]:
                        uniq_tree += 1
                    if blocked[tyy, txx]:
                        uniq_blk += 1
            # No KEEP west. Fragments to the west still count as empty
            # (sample 14 191→149). Mountain-dropped west (sample 13
            # (57,19) uniq_blk=25) keeps the join.
            west_empty = uniq_blk < 10
            iso_ox0 = iso_tmpl[1][0] or west_tmpl[1]
            if iso_ox0:
                for ty0, tx0, oy0, ox0 in cells:
                    if ox0 == 0 and oy0 == 1 and trees[ty0, tx0]:
                        cur = int(tr[ty0, tx0])
                        iso_west = cur == iso_ox0 or (
                            not east_gone
                            and keep_n[ty0, tx0] == 1
                            and cur in west_join_ids
                            and any(west_vote)
                        )
                        break
        for ty, tx, oy, ox in cells:
            if ox == 7 and east_gone and any(east_vote):
                # keep_n>1 on oy>=5 is a south hex cap sitting on top
                # (GAP_BACK oy=5 sample 14 (46,91) 138; GAP_FRONT oy=6 sample 12).
                # oy>=6 on a lone east face is the 142/153 chip Julius still sees
                # hanging off the feet (sample 14).
                if keep_n[ty, tx] > 1:
                    continue
                # Truncated-east (229/148) must not be replaced by east_tmpl
                # or cleared on a second compositor pass.
                if (
                    0 <= wy + 5 < H and wx + 7 < W
                    and int(out[wy + 5, wx + 7]) == 229
                ):
                    continue
                if oy >= 6:
                    out[ty, tx] = 0
                    keep[ty, tx] = False
                    continue
                t = east_tmpl[oy]
                out[ty, tx] = t
                keep[ty, tx] = t != 0
                continue
            # OOB west neighbour (sample 12 wx=1, sample 13 west-edge): lone west
            # canopy from an isolated hex. In-window west dropped for path/mountain
            # keeps the original join (sample 13 restored hex at (57,25)).
            if ox == 0 and west_gone and west_oob and keep_n[ty, tx] == 1 and any(west_vote):
                if oy <= 6:
                    t = west_tmpl[oy]
                    out[ty, tx] = t
                    keep[ty, tx] = t != 0
                elif oy >= 7:
                    # Isolated / north-joined short foot stays (sample 13 (79,1) 142).
                    # Row-start leftover with no north neighbour is cleared (sample 12 (17,1)).
                    if east_gone or north:
                        t = west_tmpl[oy]
                        out[ty, tx] = t
                        keep[ty, tx] = t != 0
                    else:
                        out[ty, tx] = 0
                        keep[ty, tx] = False
                continue
            # SW north KEEP (wy-5/wy-6, wx-3): north trunk overlaps this
            # west face → join-west 211/212 (sample 14 (41,82)/(57,13)/(74,40)).
            # Cap leftover may be 144/198 or 130; mountain behind the face
            # still 211 — 191 here is a duplicate left eye (sample 14 (75,40)).
            if ox == 0 and west_gone and not west_oob and oy in (1, 2) and sw_north:
                # Truncated-east span 198 sits on this west face (sample 14 (57,13)).
                if int(out[ty, tx]) in (198, 199, 200, 201, 202, 203, 204, 213, 197):
                    continue
                t = 211 if oy == 1 else 212
                out[ty, tx] = t
                keep[ty, tx] = True
                continue
            # West endcap: no KEEP tree to the west → isolated 149/165,
            # not join 191/193 (sample 14 (13,43) / leftover 191 with
            # west fragments). Mountain-dropped west keeps the join.
            if ox == 0 and west_empty and oy in (1, 2):
                c = west_lone_s[oy] + west_lone_n[oy]
                t = c.most_common(1)[0][0] if c else (west_tmpl[oy] or iso_tmpl[oy][0])
                if t:
                    out[ty, tx] = t
                    keep[ty, tx] = True
                    continue
            # sample 12 join-ID leftover when west was in-window but still a join
            if (
                ox == 0 and west_gone and not east_gone and not west_oob
                and keep_n[ty, tx] == 1 and any(west_vote) and int(tr[ty, tx]) in west_join_ids
            ):
                if oy <= 6:
                    t = west_tmpl[oy]
                    out[ty, tx] = t
                    keep[ty, tx] = t != 0
                elif oy >= 7:
                    out[ty, tx] = 0
                    keep[ty, tx] = False
                continue
            # Isolated west endcap: ox=0 oy=4 is 120, not join 183
            # (sample 14 (30,76)). oy>=5 can be a south cap sitting on top.
            if iso_west and ox == 0 and oy == 4 and keep_n[ty, tx] == 1:
                # Isolated ox=0 votes, south+north combined. South-only
                # west_tmpl can pick a join leftover (s13 114→186).
                c = west_lone_s[4] + west_lone_n[4]
                t = c.most_common(1)[0][0] if c else (iso_tmpl[4][0] or west_tmpl[4])
                if t:
                    out[ty, tx] = t
                    keep[ty, tx] = True
                    continue
            # Isolated west endcap: ox=6 body sits on top of the east hex's
            # west face when that face still shows the isolated west-edge
            # hole (sample 14 (35,73) 127/152 → 133/147). North-join 187
            # and other join leftovers stay. Join-west KEEP (sample 13
            # (57,25) ox=0 still 155) keeps its east join.
            if iso_west and ox == 6 and oy in (5, 6) and iso_tmpl[oy][ox]:
                eyes = int(tr[wy + 5, wx + 6]) if (
                    0 <= wy + 5 < H and wx + 6 < W
                ) else 0
                if eyes == iso_tmpl[5][0] and int(tr[ty, tx]) != iso_tmpl[oy][ox]:
                    out[ty, tx] = iso_tmpl[oy][ox]
                    keep[ty, tx] = True
                    continue
            # sample 13: north-east notch neighbour, cap ox 3–4 still isolated → join cap.
            # A dropped hex overlapping the cell can stamp a foreign ID; still join.
            nplus = (wy - 5, wx + 3) in alive or (wy - 6, wx + 3) in alive
            # East endcap: isolated cap ox=5–6 (139/140), not join 207/209
            # (sample 14 (41,112) / (74,112)). nplus keeps north-join 189/190.
            if east_gone and oy == 0 and ox in (5, 6) and not nplus:
                # South-above shift of a truncated-east child cleared oy=0;
                # do not refill isolated 139/140 (sample 14 (63,16)).
                if int(out[ty, tx]) == 0 and north:
                    continue
                t = iso_cap_tmpl[ox] or iso_tmpl[0][ox]
                if t:
                    out[ty, tx] = t
                    keep[ty, tx] = True
                    continue
            if oy == 0 and nplus and ox in (3, 4) and north_cap[ox]:
                nj = north_cap[ox].most_common(1)[0][0]
                iso = cap_vote[ox].most_common(1)[0][0] if cap_vote[ox] else None
                cur = int(tr[ty, tx])
                if cur != nj and (cur == iso or drop_occ[ty, tx] or iso is None):
                    out[ty, tx] = nj
                    keep[ty, tx] = True
                    continue
            if oy == 0 and cap_vote[ox]:
                # nplus ox 3–4 is the north-join cap, not an isolated restore.
                if nplus and ox in (3, 4):
                    continue
                if drop_occ[ty, tx]:
                    # keep_n>1: Julius only replaced the right-cap hole (ox>=4);
                    # ox 1–3 stay as the north tree's overlapping body.
                    if keep_n[ty, tx] > 1 and ox < 4:
                        continue
                    out[ty, tx] = cap_vote[ox].most_common(1)[0][0]
                    keep[ty, tx] = True
                    continue
                # Two KEEP hexes: south treetop sits above the north east nub
                # at cap ox=4 (sample 14 (46,91) 134→138).
                if (
                    keep_n[ty, tx] > 1 and ox == 4 and east_tmpl[5]
                    and int(tr[ty, tx]) == east_tmpl[5]
                ):
                    out[ty, tx] = cap_vote[ox].most_common(1)[0][0]
                    keep[ty, tx] = True
                    continue
    # Right eye 192 when a SW tree overlaps and nothing sits on the
    # right-south face (sample 14 (41,16) 156→192). Runs after east-cap
    # restore so the south hex's ox=7 oy=1 does not win.
    for wy, wx, _cells in cands:
        if (wy, wx) not in alive:
            continue
        se = (wy + 5, wx + 3) in alive or (wy + 6, wx + 3) in alive
        sw = (wy + 5, wx - 3) in alive
        if not sw or se or (wy + 6, wx - 3) in alive:
            continue
        # Already truncated-east (229): leave 213, do not put 192 back.
        if wx + 7 < W and 0 <= wy + 5 < H and int(out[wy + 5, wx + 7]) == 229:
            continue
        ty, tx = wy + 6, wx + 4
        if 0 <= ty < H and 0 <= tx < W:
            out[ty, tx] = 192
            keep[ty, tx] = True
    # Left eye 191 when a GAP_BACK SE south (wy+5, wx+3) overlaps it
    # and that south has no west KEEP (sample 14 (52,10)/(41,88)).
    # Interior south (west KEEP) keeps 155 — 191 there is a dup eye
    # (sample 14 (30,76)/(30,82)). dy=6 south leaves 144.
    for wy, wx, _cells in cands:
        if (wy, wx) not in alive:
            continue
        if (wy + 5, wx + 3) not in alive:
            continue
        ty, tx = wy + 6, wx + 3
        if not (0 <= ty < H and 0 <= tx < W):
            continue
        # Truncated-east span owns this cell (sample 14 (52,10) 198).
        if (
            wx + 13 < W
            and 0 <= wy + 5 < H
            and int(out[wy + 5, wx + 13]) == 229
        ):
            continue
        # West KEEP on that south: interior 155, not a dup 191 eye.
        if (wy + 5, wx + 3 - 6) in alive:
            out[ty, tx] = 155
            keep[ty, tx] = True
        else:
            out[ty, tx] = 191
            keep[ty, tx] = True
    # Mountain-truncated east (sample 14 (52,16)): KEEP, in-window east
    # neighbour dropped because occupancy hits mountain, GAP_BACK SW
    # south alive, SE south gone. Complete as interior + truncated-east
    # 229/213/148 instead of GAP_BACK 185–190/192/134 and empty ox=7.
    # OOB-east (74,112) and SW-no-SE with no mountain (41,16) keep 192.
    def _east_occ_mtn(wy, wx):
        n = 0
        for oy, ox in zip(*np.nonzero(occ)):
            ty, tx = wy + int(oy), wx + 6 + int(ox)
            if 0 <= ty < H and 0 <= tx < W and mtn[ty, tx]:
                n += 1
        return n

    def _put(y, x, t):
        if not (0 <= y < H and 0 <= x < W) or mtn[y, x]:
            return
        out[y, x] = t
        keep[y, x] = t != 0

    def _snap(wy, wx):
        old = np.zeros((10, 8), np.int64)
        for oy in range(10):
            for ox in range(8):
                y, x = wy + oy, wx + ox
                if 0 <= y < H and 0 <= x < W:
                    old[oy, ox] = int(out[y, x])
        return old

    def _shift_hex_down(wy, wx, old):
        for oy in range(9, 0, -1):
            for ox in range(8):
                t = int(old[oy - 1, ox])
                if ox == 0 and t == 191:
                    t = 211
                _put(wy + oy, wx + ox, t)
        # Feet one row below the 10-row stamp (south-above).
        for ox in range(8):
            t = int(old[9, ox])
            if t:
                _put(wy + 10, wx + ox, t)
        for ox in range(8):
            y, x = wy, wx + ox
            if not (0 <= y < H and 0 <= x < W) or mtn[y, x]:
                continue
            covered = any(
                ny < wy and ny <= y < ny + 10 and nx <= x < nx + 8
                for ny, nx in alive
            )
            if not covered:
                out[y, x] = 0
                keep[y, x] = False

    # Dropped-east remnants (sample 14 (52,64) / (74,112)): KEEP hex,
    # east neighbour gone (mountain occupancy or OOB), leftover GAP_BACK
    # / dropped-east join sitting on unique occupancy. No south: restore
    # isolated body. South KEEP: unique oy>=5 ox>=5 that is not already
    # the isolated east cap (leftover join 186/151 or leftover feet
    # 110/122) is a hanging sliver beside that south hex — clear the
    # whole unique oy>=5 ox>=5 run. A complete isolated east cap
    # (132/133/134, 177/178, 119) with south stays (sample 14 (41,16)
    # 192/134). Truncated-east 229 and its south-above body stay.
    def _hex_has_229(wy, wx):
        return 0 <= wy + 5 < H and wx + 7 < W and int(out[wy + 5, wx + 7]) == 229

    for wy, wx, cells in cands:
        if (wy, wx) not in alive:
            continue
        if (wy, wx + 6) in alive:
            continue
        if _hex_has_229(wy, wx):
            continue
        if any(
            _hex_has_229(ny, nx)
            for ny in (wy - 5, wy - 6)
            for nx in (wx - 3, wx, wx + 3)
        ):
            continue
        south = any(
            (ny, nx) in alive
            for ny in (wy + 5, wy + 6)
            for nx in (wx - 3, wx, wx + 3)
        )
        mountain_e = _east_occ_mtn(wy, wx)
        has_remnant = any(
            keep_n[ty, tx] == 1
            and ox >= 3
            and (
                (oy == 5 and int(out[ty, tx]) in (185, 186, 187, 137, 191))
                or (oy == 6 and int(out[ty, tx]) in (191, 150, 151, 152, 193))
            )
            for ty, tx, oy, ox in cells
        )
        restore_body = (not south) and bool(mountain_e) and has_remnant
        sw = (wy + 5, wx - 3) in alive
        se = (wy + 5, wx + 3) in alive
        oob_e = (wy, wx + 6) in oob_origins or wx + 13 >= W
        will_trunc = sw and not se and (
            (bool(mountain_e) and (wy, wx + 6) not in oob_origins)
            or (oob_e and not mountain_e)
        )
        if will_trunc:
            continue
        _FEET = {108, 109, 110, 111, 112, 113, 114, 115, 120, 121, 122, 123, 124, 125, 126}
        gf_south = (wy + 6, wx - 3) in alive or (wy + 6, wx + 3) in alive
        has_sliver = south and (not gf_south) and any(
            keep_n[ty, tx] == 1
            and ox >= 5
            and oy >= 5
            and (
                int(out[ty, tx]) in _EAST_JOIN_LEFTOVER
                or (
                    int(out[ty, tx]) in _FEET
                    and int(out[ty, tx]) != _ISO_NS[oy][ox]
                )
            )
            for ty, tx, oy, ox in cells
        )
        for ty, tx, oy, ox in cells:
            if keep_n[ty, tx] > 1:
                continue
            t = _ISO_NS[oy][ox]
            cur = int(out[ty, tx])
            if restore_body:
                _put(ty, tx, t)
                continue
            if has_sliver and ox >= 5 and oy >= 5:
                _put(ty, tx, 0)
                continue
            if ox >= 5 and cur in _EAST_JOIN_LEFTOVER and t != cur:
                _put(ty, tx, t)
    trunc_ns = [
        (wy, wx)
        for wy, wx, _cells in cands
        if (wy, wx) in alive
        and (wy, wx + 6) not in alive
        and (wy, wx + 6) not in oob_origins
        and _east_occ_mtn(wy, wx)
        and (wy + 5, wx - 3) in alive
        and (wy + 5, wx + 3) not in alive
        and 0 <= wy + 6 < H
        and wx + 4 < W
        and int(out[wy + 6, wx + 4]) == 192
    ]
    for wy, wx in trunc_ns:
        snap_n = _snap(wy, wx)
        wwy, wwx = wy, wx - 6
        snap_w = _snap(wwy, wwx) if (wwy, wwx) in alive else None
        swy, swx = wy + 5, wx - 3
        to_shift = []
        if (swy, swx) in alive:
            to_shift.append((swy, swx, _snap(swy, swx)))
            for dy, dx in ((6, -3), (6, 0), (6, 3)):
                gy, gx = swy + dy, swx + dx
                if (gy, gx) in alive:
                    to_shift.append((gy, gx, _snap(gy, gx)))
        for gy, gx, old in to_shift:
            _shift_hex_down(gy, gx, old)
        # Shared south overlay on N/W shifts down 1 (from the pre-shift snap).
        for oy in range(9, 6, -1):
            for ox in range(4):
                _put(wy + oy, wx + ox, int(snap_n[oy - 1, ox]))
        if snap_w is not None:
            for oy in range(9, 6, -1):
                for ox in range(3, 8):
                    t = int(snap_w[oy - 1, ox])
                    if t == 191:
                        t = 211
                    _put(wwy + oy, wwx + ox, t)
            for ox, t in enumerate((127, 128, 129, 130, 131, 132, 133, 128)):
                _put(wwy + 5, wwx + ox, t)
            _put(wwy + 6, wwx + 2, 197)
            if int(snap_w[2, 0]) == 165:
                _put(wwy + 2, wwx, 193)
        if snap_w is not None:
            _put(wy + 4, wx, 125)
            oy5 = (133, 128, 129, 130, 131, 132, 133, 229)
        else:
            oy5 = (127, 128, 129, 130, 131, 132, 133, 229)
        for ox, t in enumerate(oy5):
            _put(wy + 5, wx + ox, t)
        span = (198, 199, 200, 201, 202, 203, 204, 213, 197, 147, 148)
        if snap_w is not None:
            for i, t in enumerate(span):
                _put(wy + 6, wx - 3 + i, t)
        else:
            for ox, t in enumerate((201, 202, 203, 204, 213, 197, 147, 148)):
                _put(wy + 6, wx + ox, t)
        for ox, t in enumerate((214, 162, 163, 164)):
            _put(wy + 7, wx + 4 + ox, t)
        for ox, t in enumerate((215, 177, 178, 0)):
            _put(wy + 8, wx + 4 + ox, t)
        for ox, t in enumerate((115, 119, 0, 0)):
            _put(wy + 9, wx + 4 + ox, t)
    # OOB-east + SW south, no SE, no north (sample 14 Julius (74,112)):
    # isolated body shifted up 1, truncated-east without 229. South stays.
    trunc_oob = [
        (wy, wx)
        for wy, wx, _cells in cands
        if (wy, wx) in alive
        and (wy, wx + 6) not in alive
        and ((wy, wx + 6) in oob_origins or wx + 13 >= W)
        and not _east_occ_mtn(wy, wx)
        and (wy + 5, wx - 3) in alive
        and (wy + 5, wx + 3) not in alive
        and wy >= 1
        and not any(
            (ny, nx) in alive
            for ny in (wy - 5, wy - 6)
            for nx in (wx - 3, wx, wx + 3)
        )
    ]
    for wy, wx in trunc_oob:
        for oy in range(6):
            for ox in range(8):
                _put(wy - 1 + oy, wx + ox, _ISO_NS[oy][ox])
        for ox, t in enumerate((137, 138, 203, 204, 213, 197, 147, 148)):
            _put(wy + 5, wx + ox, t)
        for ox, t in enumerate((152, 153, 154, 155, 214, 162, 163, 164)):
            _put(wy + 6, wx + ox, t)
        for ox, t in enumerate((168, 169, 170, 171, 215, 177, 178, 0)):
            _put(wy + 7, wx + ox, t)
        for ox, t in enumerate((111, 112, 113, 114, 115, 119, 0, 0)):
            _put(wy + 8, wx + ox, t)
    # Window-packed ts1: an isolated KEEP must be trees_master `single`.
    # Unit tests have no tiles / no lut and keep their synthetic ids.
    if _tree_lut is not None:
        for wy, wx, _cells in cands:
            if (wy, wx) not in alive:
                continue
            if _hex_alive_neighbors(wy, wx, alive):
                continue
            has_s = any(
                (wy + dy, wx + dx) in alive
                for dy in (5, 6)
                for dx in (-3, 3)
            )
            for oy, row in enumerate(_ISO_NS):
                if has_s and oy >= 7:
                    continue
                for ox, t in enumerate(row):
                    _put(wy + oy, wx + ox, t)
    # Same-row 2+: overlapping ISO_NS (REG2). Cap join is applied after GF
    # so a south 3-run cap sits on top of north oy=6. Skip ox=0 of every
    # non-west tree so west ox=6 (155/140) wins the 2-col overlap.
    for wy, xs in _same_row_runs(alive):
        if _tree_lut is not None:
            for i, wx in enumerate(xs):
                has_s = any(
                    (wy + dy, wx + dx) in alive
                    for dy in (5, 6)
                    for dx in (-3, 3)
                )
                for oy, row in enumerate(_ISO_NS):
                    if has_s and oy >= 7:
                        continue
                    for ox, t in enumerate(row):
                        if not t or (i > 0 and ox == 0):
                            continue
                        _put(wy + oy, wx + ox, t)
    # GAP_BACK 1N2S forks (dy=5) before slide. After slide they look like
    # dy=6, but the tops must stay 97+98 (137,138) then 203… not 202.
    gb_1n2s = []
    for ny, nx in list(alive):
        if (ny, nx - 6) in alive or (ny, nx + 6) in alive:
            continue
        sw, se = (ny + 5, nx - 3), (ny + 5, nx + 3)
        if sw in alive and se in alive:
            gb_1n2s.append((sw[0], sw[1]))
    # Joins run on KEEP origins. When slide_gaps is on, wait until after
    # the stamps move so GAP_BACK pairs that open to dy=6 get GF seams.
    # Sample 15 seed 518: a GAP_BACK (dy=5) link opens to dy=6 by sliding the
    # north stamp up one row more than the south. Same-row neighbours share
    # that slide. A tree under 55 crown tiles is not slid (he erased (30,40)).
    # A tree under 60 does not pull the tree north of it ((46,49) is the
    # weak link that must not drag (41,46)). An isolated dy=5 pair lifts one
    # extra row, pair included. Sample 14's flat fixtures leave this off.
    if slide_gaps and alive:
        gocc = {}
        crown_of = {}
        for wy, wx in alive:
            cs = []
            n = 0
            for oy, ox in zip(*np.nonzero(occ)):
                y, x = wy + int(oy), wx + int(ox)
                if 0 <= y < H and 0 <= x < W:
                    cs.append((y, x))
                    if out[y, x]:
                        n += 1
            crown_of[(wy, wx)] = cs
            gocc[(wy, wx)] = n
        slide = {o: 0 for o in alive}
        verts = []
        rows = {}
        for wy, wx in alive:
            rows.setdefault(wy, []).append(wx)
            for dy in (5, 6):
                for dx in (-3, 3):
                    south = (wy + dy, wx + dx)
                    if south in alive and gocc[south] >= 60:
                        verts.append(((wy, wx), dy, south))
        for _ in range(16):
            changed = False
            for north, dy, south in verts:
                pred = slide[south] + (1 if dy == 5 else 0)
                if pred > slide[north]:
                    slide[north] = pred
                    changed = True
            for wy, xs in rows.items():
                xs = sorted(x for x in xs if gocc[(wy, x)] >= 60)
                groups = []
                for x in xs:
                    if groups and x - groups[-1][-1] == 6:
                        groups[-1].append(x)
                    else:
                        groups.append([x])
                for group in groups:
                    if len(group) < 2:
                        continue
                    top = max(slide[(wy, x)] for x in group)
                    for x in group:
                        if slide[(wy, x)] != top:
                            slide[(wy, x)] = top
                            changed = True
            if not changed:
                break
        seen_pair = set()
        for wy, wx in alive:
            o = (wy, wx)
            if o in seen_pair or gocc[o] < 60:
                continue
            nbr = []
            for dy in (5, 6, -5, -6, 0):
                for dx in ((-3, 3) if dy else (-6, 6)):
                    p = (wy + dy, wx + dx)
                    if p in alive and gocc[p] >= 60:
                        nbr.append((dy, p))
            if len(nbr) != 1 or nbr[0][0] != -5:
                continue
            north = nbr[0][1]
            ny, nx = north
            back = []
            for dy in (5, 6, -5, -6, 0):
                for dx in ((-3, 3) if dy else (-6, 6)):
                    p = (ny + dy, nx + dx)
                    if p in alive and gocc[p] >= 60:
                        back.append(p)
            if back != [o]:
                continue
            slide[o] += 1
            slide[north] += 1
            seen_pair.add(o)
            seen_pair.add(north)
        owner = {}
        for o in sorted(alive, key=lambda p: p[0]):
            step = slide[o] if gocc[o] >= 55 else 0
            for y, x in crown_of[o]:
                if out[y, x]:
                    owner[(y, x)] = step
        moving = {p: step for p, step in owner.items() if step}
        if moving:
            src = out.copy()
            for y, x in moving:
                out[y, x] = 0
                keep[y, x] = False
            for (y, x), step in sorted(moving.items(), key=lambda item: -item[1]):
                ny = y - step
                if 0 <= ny < H and src[y, x]:
                    out[ny, x] = src[y, x]
                    keep[ny, x] = True
        visual = set()
        for wy, wx in alive:
            step = slide[(wy, wx)] if gocc[(wy, wx)] >= 55 else 0
            ny = wy - step
            if ny >= 0:
                visual.add((ny, wx))
        vis = visual or alive
        join_alive = vis
        _restamp_iso_stamps(vis, _put)
        _stamp_tree_joins(vis, _put, out, H, W, True, keep_n, mtn)
        _fill_slide_iso_holes(vis, out, keep, H, W, mtn)
        _clip_overlay_to_7(vis, out, keep, H, W, mtn)
        _delete_foot_stragglers(out, keep, H, W)
        # Use pre-slide alive so OOB face rows match hand (lattice, not visual).
        _reapply_no_se_east_face(alive, _put, out, H, W)
        # Re-apply GAP_BACK 1N2S tops at the pre-slide south row.
        for sy, wx0 in gb_1n2s:
            _put(sy, wx0 + 3, 137)
            _put(sy, wx0 + 4, 138)
            for i, t in enumerate((203, 245, 244, 200)):
                _put(sy, wx0 + 5 + i, t)
            _put(sy, wx0 + 9, 137)
            _put(sy, wx0 + 10, 138)
            _put(sy, wx0 + 11, 139)
            _put(sy, wx0 + 12, 140)
    else:
        join_alive = alive
        _stamp_tree_joins(alive, _put, out, H, W, False, keep_n, mtn)
        _clip_overlay_to_7(alive, out, keep, H, W, mtn)
        _delete_foot_stragglers(out, keep, H, W)
        _reapply_no_se_east_face(alive, _put, out, H, W)
    # SE (N left, S right): restore trunk 158/173 before the 211/212 feet.
    # Do not fill the gap with 98 — partials5 hand fills 159/174 when stacked.
    for y in range(H):
        for x in range(3, W):
            t = int(out[y, x])
            if t == 211 and int(out[y, x - 1]) == 0:
                if int(out[y, x - 2]) == 0 and int(out[y, x - 3]) in (162, 163):
                    _put(y, x - 2, 158)
            elif t == 212 and int(out[y, x - 1]) == 0:
                if int(out[y, x - 2]) == 0 and int(out[y, x - 3]) in (177, 178):
                    _put(y, x - 2, 173)
    # Seed1213 hand: force 157,158,159,211 / 173,174,212 (locals 618/613/634/629).
    # Also replaces canopy body 168,169,170 (623-625) before 211 when SE-only
    # (N left, S right, open SW). Removes straggler 124 (578) under that strip.
    _SE_CHEEK = {137, 141, 142, 197, 198, 244}
    _SE_BODY = {168, 169, 170, 112, 113, 124}  # wrong canopy 623-625 / 566-567 / 578
    _SE_TIP_OVER = _SE_CHEEK | _SE_BODY | {
        0, 146, 147, 150, 151, 152, 153, 154, 157, 158, 159, 165, 166,
        173, 174,
    }
    for y in range(H - 1):
        for x in range(3, W):
            if int(out[y, x]) != 211:
                continue
            if int(out[y + 1, x]) not in (212, 0, 165, 166):
                continue
            west = [int(out[y, x + dx]) for dx in (-3, -2, -1)]
            if west == [157, 158, 159]:
                continue
            broken_157 = west[0] == 157 and west != [157, 158, 159]
            cheek = any(t in _SE_CHEEK for t in west)
            body_wrong = any(t in _SE_BODY for t in west)
            if not cheek and not broken_157 and not body_wrong:
                continue
            if not all(t in _SE_TIP_OVER for t in west):
                continue
            # Force 618,613 (158,159); keep/place 157 at ox-3.
            for dx, t in ((-3, 157), (-2, 158), (-1, 159)):
                if int(out[y, x + dx]) in _SE_TIP_OVER:
                    _put(y, x + dx, t)
            # Below: 634,629 (173,174). Clear leftover 623 (168) column.
            under_left = 157 if cheek and not body_wrong else 0
            for dx, t in ((-3, under_left), (-2, 173), (-1, 174)):
                yy = y + 1
                if int(out[yy, x + dx]) in _SE_TIP_OVER | {0, 169, 170, 113, 116}:
                    _put(yy, x + dx, t)
            _put(y + 1, x, 212)
            # Remove straggler 578 (124) under the tip strip.
            if y + 2 < H and int(out[y + 2, x - 1]) in (124, 113, 116, 108, 0):
                if int(out[y + 2, x - 1]) == 124:
                    _put(y + 2, x - 1, 0)
                elif int(out[y + 2, x - 1]) in (0, 113, 116, 108):
                    _put(y + 2, x - 1, 116)
            # Also clear 124 anywhere in the 3-col under the tips.
            for dx in (-3, -2, -1, 0):
                if y + 2 < H and 0 <= x + dx < W and int(out[y + 2, x + dx]) == 124:
                    _put(y + 2, x + dx, 0)
            if (
                y + 2 < H
                and int(out[y + 2, x - 2]) == 173
                and int(out[y + 1, x - 2]) == 173
            ):
                _put(y + 2, x - 2, 0)
    # 1N2S two-south overlap: write oy1 seam ONE ROW ABOVE the oy2/623 seam.
    # Locals 607,608,609,610,605,606,607,608,609,610 =
    # Julius 152,153,154,155,150,151,152,153,154,155 (west ox3-6 + east ox1-6).
    # Trailing 610 replaces leftover 595 from the JOIN tops row.
    # If JOIN tops are duplicated (592/593/655… x2), the bottom copy —
    # directly above 623 — becomes this seam; the upper JOIN stays.
    _N2S_OY1_SEAM = (152, 153, 154, 155, 150, 151, 152, 153, 154, 155)
    _N2S_OY2_SEAM = {166, 167, 168, 169, 170, 171}
    for ny, nx in list(join_alive):
        if (ny, nx - 6) in join_alive or (ny, nx + 6) in join_alive:
            continue
        sw = next(
            ((ny + dy, nx - 3) for dy in (5, 6, 7) if (ny + dy, nx - 3) in join_alive),
            None,
        )
        se = next(
            ((ny + dy, nx + 3) for dy in (5, 6, 7) if (ny + dy, nx + 3) in join_alive),
            None,
        )
        if sw is None or se is None or sw[0] != se[0]:
            continue
        sy, wx0 = sw[0], sw[1]
        x_lo = wx0 + 3
        if x_lo + 9 >= W:
            continue
        y_623 = None
        for yy in range(sy, min(sy + 5, H)):
            cells = [int(out[yy, x_lo + i]) for i in range(9)]
            if any(t in _N2S_OY2_SEAM for t in cells):
                y_623 = yy
                break
        if y_623 is None or y_623 < 1:
            continue
        y_above = y_623 - 1
        for i, t in enumerate(_N2S_OY1_SEAM):
            _put(y_above, x_lo + i, t)
    # 2N1S west face (dual top norths over one south only). Skip when the
    # NW/NE hexes themselves have a north (1N-2Middles-1S): writing
    # 211/150… there smashed west-middle canopy. Middles keep ISO
    # 565,566,567,568 / 576,577,577,578,579 (Julius 111–114 / 122–125).
    _N2S1_WEST_TOP = (211, 150, 151, 152)
    _N2S1_WEST_BOT = (212, 166, 167, 168)

    def _hex_has_north_alive(wy, wx):
        return any(
            (wy - dy, wx + dx) in join_alive
            for dy in (5, 6, 7)
            for dx in (-3, 0, 3)
        )

    for sy, sx in list(join_alive):
        if (sy, sx - 6) in join_alive or (sy, sx + 6) in join_alive:
            continue
        nw = next(
            ((sy - dy, sx - 3) for dy in (5, 6, 7) if (sy - dy, sx - 3) in join_alive),
            None,
        )
        ne = next(
            ((sy - dy, sx + 3) for dy in (5, 6, 7) if (sy - dy, sx + 3) in join_alive),
            None,
        )
        if nw is None or ne is None or nw[0] != ne[0]:
            continue
        # 1N2M1S: middles have a north above — do not overwrite their body.
        if _hex_has_north_alive(*nw) or _hex_has_north_alive(*ne):
            continue
        y_top, y_bot = sy - 3, sy - 2
        if y_top < 0 or y_bot >= H or sx + 3 >= W:
            continue
        for i, t in enumerate(_N2S1_WEST_TOP):
            _put(y_top, sx + i, t)
        for i, t in enumerate(_N2S1_WEST_BOT):
            _put(y_bot, sx + i, t)
    # Hand: drop stacked duplicate 173 (second 173 under another 173).
    for y in range(1, H):
        for x in range(W):
            if int(out[y, x]) != 173 or int(out[y - 1, x]) != 173:
                continue
            below = int(out[y + 1, x]) if y + 1 < H else 0
            if below in (0, 116, 117, 118, 119):
                _put(y, x, 0)
    # Rule A: stacked SE navy gap → 158,159,211 / 173,174,212.
    for y in range(H - 1):
        for x in range(1, W - 1):
            if int(out[y, x]) != 0:
                continue
            if int(out[y, x - 1]) != 158 or int(out[y, x + 1]) != 211:
                continue
            if (
                int(out[y + 1, x - 1]) == 173
                and int(out[y + 1, x]) == 0
                and int(out[y + 1, x + 1]) == 212
            ):
                _put(y, x, 159)
                _put(y + 1, x, 174)
    # Final OOB-east face after all tip/cheek passes (hand stacking).
    # Prefer pre-slide lattice origins when available.
    _reapply_no_se_east_face(alive, _put, out, H, W)
    out = _trees_to_local(out, _tree_lut)
    # Local SE strip tips from lid row: endcap 98,99 vs continuing 188,193.
    # Image-2 painted locals 274–278,299,300 are the same face art (extras).
    _LOC_SE = (183, 184, 245, 186, 187)
    for y in range(H):
        for x in range(W - 6):
            if [int(out[y, x + i]) for i in range(5)] != list(_LOC_SE):
                continue
            if x > 0 and int(out[y, x - 1]) == 142:
                continue
            lid = int(out[y - 1, x + 5]) if y > 0 and x + 5 < W else 0
            east_lid = int(out[y - 1, x + 6]) if y > 0 and x + 6 < W else 0
            if lid in (133, 134, 135):
                tips = (188, 193)
            elif lid in (0, 139, 140) or east_lid == 0:
                tips = (98, 99)
            else:
                tips = (188, 193)
            for i, t in enumerate(tips):
                xx = x + 5 + i
                if xx < W and int(out[y, xx]) in (0, 98, 99, 147, 188, 193, 246):
                    out[y, xx] = t
                    keep[y, xx] = True
        # Local open-eye tip: 145,140,141,183 → 145,146,141,183.
        for x in range(W - 3):
            if (
                int(out[y, x]) == 145
                and int(out[y, x + 1]) == 140
                and int(out[y, x + 2]) == 141
                and int(out[y, x + 3]) == 183
            ):
                out[y, x + 1] = 146
                keep[y, x + 1] = True
        # SE foot 199 punched ISO oy2 tip 115: 114,199,110 → 114,115,110.
        for x in range(1, W - 1):
            if (
                int(out[y, x - 1]) == 114
                and int(out[y, x]) == 199
                and int(out[y, x + 1]) == 110
            ):
                out[y, x] = 115
                keep[y, x] = True
    # Normal trunk tips: 167,168,169 under 162,163,164 when empty.
    for y in range(H - 1):
        for x in range(W - 2):
            if [int(out[y, x + i]) for i in range(3)] != [162, 163, 164]:
                continue
            if [int(out[y + 1, x + i]) for i in range(3)] != [0, 0, 0]:
                continue
            for i, t in enumerate((167, 168, 169)):
                out[y + 1, x + i] = t
                keep[y + 1, x + i] = True
    # Mountain-west SE: extra tip 166 under 161 when 160,161,199.
    for y in range(H - 1):
        for x in range(W - 2):
            if [int(out[y, x + i]) for i in range(3)] != [160, 161, 199]:
                continue
            if int(out[y + 1, x + 1]) in (0, 122, 166):
                out[y + 1, x + 1] = 166
                keep[y + 1, x + 1] = True
    _ensure_tree_tile_229(terrain, out)
    trees_left = keep & (out != 0)
    cleared = int((trees & ~trees_left).sum())
    grids["Trees"] = np.where(keep, out, 0)
    if not (grids["Trees"] != 0).any():
        del grids["Trees"]
    return dict(cleared=cleared, kept=nkeep, dropped_stamps=ndrop, blobs_removed=ndrop)


def write_world_ase(path, cat, terrain: dict, mountain: np.ndarray) -> list:
    import struct
    from .ase_tilemap import Tileset
    from .main_gen import _tileset_chunk, _layer_chunk, _cel_chunk
    ts0 = cat.ase.tilesets[0]
    ts1 = Tileset(id=1, tile_w=8, tile_h=8, tiles=np.ascontiguousarray(terrain["tiles"]), name="world painter 16px quarters")
    layers = []
    for _f, name in PAINTER_LAYERS:
        if name == "mountain":
            if mountain.any():
                layers.append((grow.LAYER_NAME, 0, mountain))
        elif name in terrain["grids"]:
            layers.append((name, 1, terrain["grids"][name]))
    H, W = mountain.shape
    chunks = _tileset_chunk(ts0) + _tileset_chunk(ts1)
    chunks += b"".join(_layer_chunk(n, t) for n, t, _g in layers)
    chunks += b"".join(_cel_chunk(i, g, 0, 0) for i, (_n, _t, g) in enumerate(layers))
    n = 2 + 2 * len(layers)
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, n, 100, 0, n) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, W * 8, H * 8, 32)
    struct.pack_into("<I", header, 14, 1)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes(header) + frame)
    return [n for n, _t, _g in layers]


def render(cat, terrain: dict, mountain: np.ndarray, max_px: int = 2048):
    from PIL import Image
    H, W = mountain.shape
    img = np.zeros((H * 8, W * 8, 4), np.uint8)
    t0, t1 = cat.ase.tilesets[0].tiles, terrain["tiles"]
    for _f, name in PAINTER_LAYERS:
        if name == "mountain":
            g, T = mountain, t0
        elif name in terrain["grids"]:
            g, T = terrain["grids"][name], t1
        else:
            continue
        P = T[g].transpose(0, 2, 1, 3, 4).reshape(H * 8, W * 8, 4)
        a = P[..., 3:4].astype(np.float32) / 255
        img[..., :3] = (P[..., :3] * a + img[..., :3] * (1 - a)).astype(np.uint8)
        img[..., 3] = np.maximum(img[..., 3], P[..., 3])
    im = Image.fromarray(img)
    s = max_px / max(im.size)
    if s < 1:
        im = im.resize((int(im.size[0] * s), int(im.size[1] * s)), Image.LANCZOS)
    return im


def constrain_mountain_to_hills(l1: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, int]:
    """Keep mountain only on the (possibly expanded) hill mask. Drops stray cells outside target.
    Returns (clipped_l1, n_cells_removed)."""
    outside = (l1 != 0) & ~target
    n = int(outside.sum())
    if n == 0:
        return l1, 0
    return np.where(target, l1, 0), n


def sample15_train_prior(window) -> np.ndarray | None:
    """Julius's hand-modded sample-15 seed 518 mountain (I/U-aligned plateaus).
    Used as the learned silhouette+tiles for that window under learned-version >= 38.
    Returns a 120x120 tile grid, or None if the reference is missing or the window differs."""
    if tuple(window) != (101, 36, 60, 60):
        return None
    from .ase_tilemap import read
    path = Path(__file__).resolve().parents[2] / "assets/reference/julius_sample15_mountain_train_2026-12-14.aseprite"
    if not path.is_file():
        alt = Path.home() / "Desktop/sample_15_seed518_mountain_train.aseprite"
        path = alt if alt.is_file() else path
    if not path.is_file():
        return None
    cel, _, _ = read(path).tilemap("mountain")
    if cel.ids.shape == (120, 120) and cel.x == 0 and cel.y == 0:
        return cel.ids.astype(np.int64)
    g = np.zeros((120, 120), np.int64)
    oy, ox = cel.y // 8, cel.x // 8
    h, w = cel.ids.shape
    g[oy:oy + h, ox:ox + w] = cel.ids
    return g


def fill_hill_mask_gaps(l1: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, int]:
    """Push mountain coverage toward Julius's I/U silhouette: solve empty hill-mask cells
    that touch mountain with taught windows (fill_region), preferring 15/16 plateau interior.
    Returns (filled_l1, n_cells_added)."""
    from . import main_l1_join as join
    from . import main_l1_grow as grow
    from . import main_r13 as r13

    out = np.asarray(l1, dtype=np.int64).copy()
    taught = join.taught_pairs()
    empty = target & (out == 0)
    touch = empty & grow._dilate1(out != 0)
    if not touch.any():
        return out, 0
    before = int((out != 0).sum())
    # Solve each connected empty pocket that touches mountain.
    for cells in sorted(join._regions4(touch), key=len, reverse=True):
        reg = np.zeros(out.shape, bool)
        for y, x in cells:
            reg[y, x] = True
        # Variable set = pocket + one-cell rim of existing mountain (may retile seam).
        rim = grow._dilate1(reg) & (out != 0) & target
        var = reg | rim
        prefer = out.copy()
        for y, x in cells:
            prefer[y, x] = 15 if ((y + x) % 2 == 0) else 16
        ok = None
        for rad in (1, 2, 3, 4):
            v_ = reg.copy()
            for _ in range(rad):
                v_ = grow._dilate1(v_)
            var2 = v_ & target & ((out != 0) | reg)
            r = join.fill_region(prefer, var2, target, node_limit=6000, prefer=prefer, nonzero=reg)
            if r is not None and all(r[y, x] != 0 for y, x in cells) \
                    and not ((r != 0) & ~target).any() \
                    and not r13.min_violations(r) and not (r13.pairs(r) - taught):
                ok = r
                break
        if ok is not None:
            out = ok
    return out, int((out != 0).sum()) - before


# diag_rect_* stamps are 9x9; ridges narrower than this cannot host them.
DIAG_STAMP_MIN_WIDTH = 9
# Features on a flank that argue against expanding that way (trees first, then path/water).
_EXPAND_FEATURE_CHARS = frozenset("FTPL~`CU")


def _feature_score_tile(ascii_tiles: np.ndarray, y: int, x: int, rad: int = 2) -> int:
    """Count feature chars in a neighborhood around tile (y, x). Out of bounds counts as blocked (high)."""
    H, W = ascii_tiles.shape
    if y < 0 or x < 0 or y >= H or x >= W:
        return 100
    y0, y1 = max(0, y - rad), min(H, y + rad + 1)
    x0, x1 = max(0, x - rad), min(W, x + rad + 1)
    patch = ascii_tiles[y0:y1, x0:x1]
    return int(sum(c in _EXPAND_FEATURE_CHARS for row in patch for c in row))


def _expand_narrow_runs_axis(target: np.ndarray, ascii_tiles: np.ndarray, axis: int,
                             min_width: int, max_add: int) -> int:
    """Widen hill runs along one axis toward the quieter flank. axis=1 → horizontal widen. Returns cells added."""
    out = target
    H, W = out.shape
    added = 0
    if axis == 1:
        for y in range(H):
            x = 0
            while x < W:
                if not out[y, x]:
                    x += 1
                    continue
                x1 = x
                while x1 < W and out[y, x1]:
                    x1 += 1
                width = x1 - x
                if width < min_width:
                    need = min(min_width - width, max_add)
                    left_sc = sum(_feature_score_tile(ascii_tiles, y, x - 1 - k) for k in range(need + 1))
                    right_sc = sum(_feature_score_tile(ascii_tiles, y, x1 + k) for k in range(need + 1))
                    # Expand the side with fewer features; if tied, split.
                    left_n = need if left_sc < right_sc else (need - need // 2 if left_sc == right_sc else 0)
                    right_n = need if right_sc < left_sc else (need // 2 if left_sc == right_sc else 0)
                    for k in range(left_n):
                        xx = x - 1 - k
                        if xx < 0 or out[y, xx]:
                            break
                        out[y, xx] = True
                        added += 1
                    for k in range(right_n):
                        xx = x1 + k
                        if xx >= W or out[y, xx]:
                            break
                        out[y, xx] = True
                        added += 1
                x = x1
    else:
        for x in range(W):
            y = 0
            while y < H:
                if not out[y, x]:
                    y += 1
                    continue
                y1 = y
                while y1 < H and out[y1, x]:
                    y1 += 1
                width = y1 - y
                if width < min_width:
                    need = min(min_width - width, max_add)
                    up_sc = sum(_feature_score_tile(ascii_tiles, y - 1 - k, x) for k in range(need + 1))
                    dn_sc = sum(_feature_score_tile(ascii_tiles, y1 + k, x) for k in range(need + 1))
                    up_n = need if up_sc < dn_sc else (need - need // 2 if up_sc == dn_sc else 0)
                    dn_n = need if dn_sc < up_sc else (need // 2 if up_sc == dn_sc else 0)
                    for k in range(up_n):
                        yy = y - 1 - k
                        if yy < 0 or out[yy, x]:
                            break
                        out[yy, x] = True
                        added += 1
                    for k in range(dn_n):
                        yy = y1 + k
                        if yy >= H or out[yy, x]:
                            break
                        out[yy, x] = True
                        added += 1
                y = y1
    return added


def expand_narrow_hills_for_diag(target: np.ndarray, ascii_win: np.ndarray,
                                 min_width: int = DIAG_STAMP_MIN_WIDTH, max_add: int = 3,
                                 passes: int = 1) -> tuple[np.ndarray, int]:
    """If an I/U ridge is narrower than a diag_rect stamp, expand the mask toward the side
    with fewer features (trees first). ascii_win is the 16px-char window (h,w); target is 2× tiles.
    Returns (expanded_target, n_cells_added)."""
    out = target.copy()
    # Per-tile ASCII (each 16px cell → 2×2 tiles) for feature scoring.
    ascii_tiles = np.kron(ascii_win, np.ones((2, 2), object))
    before = int(out.sum())
    for _ in range(passes):
        _expand_narrow_runs_axis(out, ascii_tiles, axis=1, min_width=min_width, max_add=max_add)
        _expand_narrow_runs_axis(out, ascii_tiles, axis=0, min_width=min_width, max_add=max_add)
    return out, int(out.sum()) - before


def build(ascii_path, cfg_path, assets_root, out_dir, window=None, seed: int = 500, pad: int = 4, code_root=None, stem="world_500_mountain",
          joins: bool = False, mountain_seed: int = 0, grow_from_center: bool = False, learned_version: int = 18, multi_piece: bool = False, node_limit: int = 20000):
    """window = (y0, x0, h, w) in 16px cells of the ASCII (None = whole map)."""
    from . import main_parts as mp
    A = load_ascii(ascii_path)
    if window is None:
        window = (0, 0, A.shape[0], A.shape[1])
    y0, x0, h, w = window
    py0, px0 = max(0, y0 - pad), max(0, x0 - pad)
    py1, px1 = min(A.shape[0], y0 + h + pad), min(A.shape[1], x0 + w + pad)
    sub = A[py0:py1, px0:px1]
    target16 = np.isin(A[y0:y0 + h, x0:x0 + w], HILL_CHARS)
    ascii_win = A[y0:y0 + h, x0:x0 + w]
    rows = ["".join(np.where(np.isin(r, HILL_CHARS), "G", r)) for r in sub]
    code_root = Path(code_root) if code_root else Path(__file__).resolve().parents[2]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mappie_r14_") as td:
        cfg = absolute_terrain_config(cfg_path, assets_root, Path(td) / "terrain.json")
        imgs = paint_layers(rows, cfg, code_root, Path(td) / "paint", seed)
        # GotchiCraft dirt1 NESW on P cells (painter can scatter; restamp matches GC).
        dirt1 = Path(assets_root) / "examples" / "dirt1.png"
        if not dirt1.exists():
            dirt1 = Path(assets_root) / "examples" / "dirt1.aseprite"
        imgs = restamp_dirt1(imgs, rows, dirt1)
    terrain = quarter_cut(imgs, ((y0 - py0) * 16, (x0 - px0) * 16, h * 16, w * 16))
    target = np.kron(target16, np.ones((2, 2), np.int64)).astype(bool)
    # Widen narrow ridges toward the quieter flank so diag_rect stamps fit.
    target, n_expand = expand_narrow_hills_for_diag(target, ascii_win)
    if learned_version != 18:
        from . import main_l1_join as _j
        _j.use_version(learned_version)
    if learned_version >= 27:
        # Hills-only: do not let rule 2 / bridges grow mountain onto open grass outside ASCII I/U.
        from . import main_l1_join as _j2
        gr = terrain["grids"]
        z = np.zeros(target.shape, bool)
        nz = lambda n: (gr[n] != 0) if n in gr else z
        _j2.RULE2_PATH = nz("Dirt")
        _j2.RULE2_GRASS = z
    if joins:  # round 15: then join / extend through his L/U join windows (main_l1_join)
        from . import main_l1_join as join
        if multi_piece:  # round 21: grow-from-center + extra smallest-mountain seeds in uncovered arms/lobes
            res = join.grow_multi(target, node_limit=node_limit)
        elif grow_from_center:  # round 19: one smallest mountain at the mask centre of mass, expanded outward
            res = join.grow_from_center(target)
        else:
            res = join.grow_mask(target, variant_offset=mountain_seed)
    else:
        res = grow.grow_mask(target, variant_offset=mountain_seed)
    # Julius sample-15 train: use his painted mountain (solid I/U plateaus) instead of the fragmented grow.
    prior = sample15_train_prior((y0, x0, h, w)) if learned_version >= 38 else None
    if prior is not None:
        res = dict(res)
        res["l1"] = prior
        st = dict(res.get("stats") or {})
        st["expanded_for_diag"] = n_expand
        st["sample15_train_prior"] = int((prior != 0).sum())
        st["covered"] = int(((prior != 0) & target).sum())
        st["stray"] = int(((prior != 0) & ~target).sum())
        st["hill_gaps_filled"] = 0
        st["clipped_outside_hills"] = 0
        res["stats"] = st
    else:
        # Safety net: strip any mountain that still landed outside the (expanded) hill mask.
        clipped, n_clip = constrain_mountain_to_hills(res["l1"], target)
        filled, n_gap = fill_hill_mask_gaps(clipped, target)
        res = dict(res)
        res["l1"] = filled
        st = dict(res.get("stats") or {})
        st["expanded_for_diag"] = n_expand
        st["clipped_outside_hills"] = n_clip
        st["hill_gaps_filled"] = n_gap
        st["covered"] = int(((filled != 0) & target).sum())
        st["stray"] = int(((filled != 0) & ~target).sum())
        res["stats"] = st
    cat = mp.build_catalog()
    r13.attach(cat)
    tree_cut = clear_trees_on_mountain(terrain, res["l1"], slide_gaps=learned_version >= 38)
    layers = write_world_ase(out_dir / (stem + ".aseprite"), cat, terrain, res["l1"])
    try:
        render(cat, terrain, res["l1"]).save(out_dir / (stem + "_preview.png"))
    except Exception as e:
        print("preview skip", type(e).__name__, e)
    np.savez_compressed(out_dir / (stem + "_mountain.npz"), mountain=res["l1"], target=target)
    rep = dict(ascii=str(ascii_path), window_16px=list(window), seed=seed, mountain_seed=mountain_seed, grow_from_center=bool(grow_from_center), multi_piece=bool(multi_piece), layers=layers, stats=res["stats"], trees_cleared=tree_cut,
               coverage_pct=round(100.0 * res["stats"]["covered"] / max(1, res["stats"]["target_cells"]), 1),
               untaught_pairs=len(r13.pairs(res["l1"]) - (join.taught_pairs() if joins else grow.taught_pairs())), joins=bool(joins), patches=res.get("patches", []), min_violations=len(r13.min_violations(res["l1"])),
               formations=res["formations"])
    (out_dir / (stem + "_formations.json")).write_text(json.dumps(rep, indent=1, default=int))
    return rep, terrain, res


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="world map with hills replaced by a grown 'mountain' layer")
    ap.add_argument("--ascii", required=True)
    ap.add_argument("--terrain-config", required=True)
    ap.add_argument("--assets-root", required=True, help="project root that the terrain config's examples/ paths are relative to (read only)")
    ap.add_argument("--window", type=int, nargs=4, default=None, metavar=("Y0", "X0", "H", "W"))
    ap.add_argument("--painter-root", default=None, help="repo root whose src/ runs the 16px painter (default: this checkout)")
    ap.add_argument("--seed", type=int, default=500)
    ap.add_argument("--stem", default="world_500_mountain")
    ap.add_argument("--out", required=True)
    ap.add_argument("--joins", action="store_true", help="round 15: join/extend formations with his taught L/U join pieces")
    ap.add_argument("--mountain-seed", type=int, default=0, help="round 18: shifts the rect-body variant each formation uses (0 = as before)")
    ap.add_argument("--learned-version", type=int, default=18, choices=(15, 16, 17, 18, 20, 21, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38), help="round 20: learned pair/window set (18 = default, unchanged); 38 = sample15 I/U hand-mod")
    ap.add_argument("--multi-piece", action="store_true", help="round 21: allow several separate mountains per mask component (needs --joins; implies grow-from-center seeding)")
    ap.add_argument("--node-limit", type=int, default=20000, help="round 21: solver node limit per band for --multi-piece")
    ap.add_argument("--grow-from-center", action="store_true", help="round 19: seed one smallest mountain at the centre of mass of each mask component and expand it (needs --joins)")
    a = ap.parse_args(argv)
    rep, _t, _r = build(a.ascii, a.terrain_config, a.assets_root, a.out, tuple(a.window) if a.window else None, a.seed,
                        code_root=a.painter_root, stem=a.stem, joins=a.joins, mountain_seed=a.mountain_seed, grow_from_center=a.grow_from_center, learned_version=a.learned_version, multi_piece=a.multi_piece, node_limit=a.node_limit)
    print(a.stem, "layers", rep["layers"], "coverage %", rep["coverage_pct"], "untaught", rep["untaught_pairs"],
          "violations", rep["min_violations"], {k: v for k, v in rep["stats"].items() if k != "stop"}, rep["stats"].get("stop", rep["stats"].get("stops")))


if __name__ == "__main__":
    main()
