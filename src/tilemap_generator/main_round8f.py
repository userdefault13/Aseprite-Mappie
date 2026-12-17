"""Round 8f: one Layer-1-only 30x31 base mountain drawn with level-2 tiles.

Julius: "build the 30x31 level 2 square as an aseprite file" (after "nice now try making a
30 x30 square but with level2 tiles"). A true 30x30 is infeasible with his L2 parts: catalog
NW/NE corners do not extend, and the fixed-map W/E edge pair (220/249, 234/235) is a 2-row unit,
so height is odd. He picked this 30-wide x 31-tall candidate. The four corner blocks come from
his fixed map gdc8_round7_fixed/seed7002 (L2 layer); the rest was filled by a constraint search
so every H/V/both-diagonal neighbour pair appears in his catalog L2 parts or his fixed-map L2
layers, then frozen here as stored ids. South base is blunt (his wide L2 form, not the pointed
10-wide cap tip). Interior is the L2-tileset plateau 202/203/204. One Aseprite layer ("Layer 1")
bound to his L2 tileset (272 tiles). No Layer 2, no empty layer.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Dict, Set, Tuple

import numpy as np
from PIL import Image

from . import main_gen as mg
from . import main_parts as mp
from .ase_tilemap import Tileset, read
from .main_round8c import KINDS, _components, _outside, _font, pairs_of
from .main_round8d import TRAINING

SQUARE_30x31 = np.array([
    [  0,   0, 205, 181, 206, 181, 206, 206, 181, 206, 181, 206, 181, 206, 181, 206, 181, 206, 181, 206, 181, 206, 181, 206, 181, 181, 206, 207,   0,   0],
    [  0, 208, 133,  19, 209, 210, 209, 209, 210, 209, 210, 209, 210, 209, 210, 209, 210, 209, 210, 209, 210, 209, 210, 209, 210, 210,  22, 183, 211,   0],
    [208,   8,  19, 134, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 204, 202, 204, 184,  22,  15, 211],
    [220,  39, 136, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 202, 203, 203, 204, 185,  30, 234],
    [249,  35, 138, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 203, 204, 202, 203, 187,  31, 235],
    [220,  39, 136, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 204, 202, 204, 202, 185,  30, 234],
    [249,  35, 138, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 187,  31, 235],
    [220,  39, 136, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 185,  30, 234],
    [249,  35, 138, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 187,  31, 235],
    [220,  39, 136, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 185,  30, 234],
    [249,  35, 138, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 187,  31, 235],
    [220,  39, 136, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 185,  30, 234],
    [249,  35, 138, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 187,  31, 235],
    [220,  39, 136, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 185,  30, 234],
    [249,  35, 138, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 187,  31, 235],
    [220,  39, 136, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 185,  30, 234],
    [249,  35, 138, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 187,  31, 235],
    [220,  39, 136, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 185,  30, 234],
    [249,  35, 138, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 187,  31, 235],
    [220,  39, 136, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 185,  30, 234],
    [249,  35, 138, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 187,  31, 235],
    [220,  39, 136, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 204, 202, 203, 185,  30, 234],
    [249,  41,  42,  43,  44,  43,  44,  44,  43,  44,  43,  44,  43,  44,  43,  44,  43,  44,  43,  44,  43,  44,  43,  44,  43,  44,  43,  45, 193, 235],
    [ 41,  46,  47,  91,  92,  91,  92,  49,  91,  92,  91,  92,  91,  92,  91,  92,  91,  92,  91,  92,  91,  92,  91,  92,  48,  49,  91,  50,  51, 193],
    [ 46,  52,  53,  94,  95,  94,  95,  55,  94,  95,  94,  95,  94,  95,  94,  95,  94,  95,  94,  95,  94,  95,  94,  95,  54,  55,  94,  56,  57,  51],
    [ 59,  60,  61,  97,  98,  97,  98,  63,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  62,  63,  97,  64,  65,  66],
    [ 70,  71,  72, 101, 100, 101, 100,  73, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100,  74,  73, 101,  75,  76,  77],
    [ 80,  58,  81, 104, 105, 104, 105,  82, 104, 105, 104, 105, 104, 105, 104, 105, 104, 105, 104, 105, 104, 105, 104, 105,  82,  83, 104,  84,  67,  85],
    [ 68,  69,  70, 108, 109, 108, 109,  86, 108, 109, 108, 109, 108, 109, 108, 109, 108, 109, 108, 109, 108, 109, 108, 109,  86,  87, 108,  77,  78,  79],
    [  0,  68,  80,  97,  98,  97,  98,  62,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  97,  98,  62,  63,  97,  85,  79,   0],
    [  0,   0,  68, 239, 240, 239, 240, 240, 239, 240, 239, 240, 239, 240, 239, 240, 239, 240, 239, 240, 239, 240, 239, 240, 240, 238, 239,  79,   0,   0],
], dtype=np.int64)

CANVAS_H, CANVAS_W = 33, 32
OFFSET = 1


def write_ase_l2_on_l1(path: Path, ase, tiles: np.ndarray) -> None:
    """One layer, one tileset: Layer 1 bound to a copy of his L2 tileset (272 tiles, tileset id 0)."""
    src = ase.tilesets[1]
    ts = Tileset(id=0, tile_w=src.tile_w, tile_h=src.tile_h, tiles=src.tiles, name=src.name or "l2")
    H, W = tiles.shape
    chunks = mg._tileset_chunk(ts) + mg._layer_chunk("Layer 1", int(ts.id)) + mg._cel_chunk(0, tiles, 0, 0)
    n = 3
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, n, 100, 0, n) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, W * ts.tile_w, H * ts.tile_h, 32)
    struct.pack_into("<I", header, 14, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(header) + frame)


def render_labeled_l2(ase, ids: np.ndarray, tile_px: int = 64, title: str = "") -> Image.Image:
    """Same preview as render_labeled, but drawn from the L2 tileset."""
    from PIL import ImageDraw
    ts = ase.tilesets[1].tiles
    H, W = ids.shape
    head = 36 if title else 0
    img = Image.new("RGB", (W * tile_px, H * tile_px + head), (24, 24, 28))
    d = ImageDraw.Draw(img)
    if title:
        d.text((8, 8), title, fill=(255, 230, 80), font=_font(18))
    f = _font(max(11, tile_px // 4))
    for y in range(H):
        for x in range(W):
            px, py = x * tile_px, y * tile_px + head
            d.rectangle([px, py, px + tile_px - 1, py + tile_px - 1],
                        fill=(192, 192, 192) if (x + y) % 2 == 0 else (128, 128, 128))
            t = int(ids[y, x])
            if t:
                im = Image.fromarray(ts[t]).convert("RGBA").resize((tile_px, tile_px), Image.NEAREST)
                img.paste(im.convert("RGB"), (px, py), im.split()[-1])
    for y in range(H):
        for x in range(W):
            px, py = x * tile_px, y * tile_px + head
            d.rectangle([px, py, px + tile_px - 1, py + tile_px - 1], outline=(70, 70, 210), width=1)
            t = int(ids[y, x])
            if t:
                s = str(t)
                w = d.textlength(s, font=f)
                bx, by = px + (tile_px - w) / 2 - 3, py + tile_px / 2 - f.size / 2 - 2
                d.rectangle([bx, by, bx + w + 6, by + f.size + 4], fill=(30, 30, 150))
                d.text((bx + 3, by + 2), s, fill=(255, 255, 255), font=f)
    return img


def catalog_pairs_l2(cat) -> Set[Tuple[str, int, int]]:
    s: Set = set()
    for p in cat.l2:
        s |= pairs_of(p.ids)
    return s


def fixed_map_pairs_l2(cat) -> Tuple[Set, Set, int]:
    f4006: Set = set()
    fix = mp._fix_path()
    if fix:
        a = read(fix)
        if len(a.cels) > 1:
            f4006 = pairs_of(a.cels[1].ids)
    other: Set = set()
    n = 0
    for d in sorted(TRAINING.glob("gdc8_round*_fixed")):
        for f in sorted(d.glob("seed*.npz")):
            z = np.load(f)
            if "l2_fixed" in z.files:
                other |= pairs_of(z["l2_fixed"])
                n += 1
    return f4006, other, n


def adjacency_report(grid: np.ndarray, cat) -> Dict:
    A = catalog_pairs_l2(cat)
    F, O, n_maps = fixed_map_pairs_l2(cat)
    mine = pairs_of(grid)
    g = np.pad(grid, 1)
    H, W = g.shape
    occ = {k: 0 for k in KINDS}
    for k, (dy, dx) in KINDS.items():
        for y in range(H):
            for x in range(W):
                y2, x2 = y + dy, x + dx
                if 0 <= y2 < H and 0 <= x2 < W and (g[y, x] or g[y2, x2]):
                    occ[k] += 1
    b_only = mine - A
    return dict(
        occurrences=occ, occurrences_total=sum(occ.values()), distinct_pairs=len(mine),
        in_catalog_parts=len(mine & A), not_in_catalog=len(b_only),
        not_in_catalog_but_in_4006_hand_fix=len(b_only & F),
        not_in_catalog_only_in_other_fixed_maps=len((b_only - F) & O),
        new_pairs=sorted(p for p in mine if p not in A and p not in F and p not in O),
        fixed_maps_scanned=n_maps)


def shape_report(grid: np.ndarray) -> Dict:
    ys, xs = np.nonzero(grid)
    m = grid != 0
    hole = (~m) & ~_outside(m)
    return dict(
        bbox_h=int(ys.max() - ys.min() + 1), bbox_w=int(xs.max() - xs.min() + 1), cells=int(m.sum()),
        components_4=_components(m, False), components_8=_components(m, True),
        enclosed_empty_cells=int(hole.sum()),
        south_base="blunt (68 239 240 ... 238 239 79)",
        fill_cells=int(np.isin(grid, (202, 203, 204)).sum()),
        uses_l2_walkable=bool(np.isin(grid, (202, 203, 204)).any()))


PIECES = {
    "source": "corner blocks from gdc8_round7_fixed/seed7002 L2 layer; middle filled by constraint search, frozen as stored ids",
    "NW / N rim / NE": "fixed-map L2 rim (205 181 206 ... 207) over 208 133 19 209 210 ... 22 183 211, then 208 8 19 134 ... 184 22 15 211",
    "west edge": "fixed-map L2 W column 220 39 136 / 249 35 138 repeating, then 249 41 42 into the S face",
    "east edge": "fixed-map L2 E column 185 30 234 / 187 31 235 repeating, then 45 193 235 / 51 193",
    "south face": "his wide L2 S-face family (43 44 / 91 92 / 94 95 / 97 98 / 101 100 / 104 105 / 108 109 / 97 98 / 239 240), blunt base 68 239 240 ... 238 239 79",
    "interior": "L2-tileset plateau 202/203/204 (copies of L1 15/16/101), mostly a 3-cycle checker",
}


def build(out_dir: Path) -> Dict:
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(out_dir)
    cat = mp.build_catalog()
    rep = dict(adjacency=adjacency_report(SQUARE_30x31, cat), shape=shape_report(SQUARE_30x31),
               size={"w": 30, "h": 31}, pieces=PIECES)
    assert not rep["adjacency"]["new_pairs"], rep["adjacency"]["new_pairs"]
    assert (rep["shape"]["bbox_h"], rep["shape"]["bbox_w"]) == (31, 30) and rep["shape"]["components_4"] == 1
    canvas = np.zeros((CANVAS_H, CANVAS_W), dtype=np.int64)
    canvas[OFFSET:OFFSET + 31, OFFSET:OFFSET + 30] = SQUARE_30x31
    out_dir.mkdir(parents=True, exist_ok=True)
    write_ase_l2_on_l1(out_dir / "mountain_square30x31_l2tiles.aseprite", cat.ase, canvas)
    render_labeled_l2(
        cat.ase, canvas, 32,
        "round8f: L2-tile base, 30x31 (canvas 32x33, 1-tile border), stored ids, Layer 1 only",
    ).save(out_dir / "mountain_square30x31_l2tiles_preview.png")
    (out_dir / "report.json").write_text(json.dumps(rep, indent=1, default=lambda o: int(o)))
    return rep


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    print(json.dumps(build(ap.parse_args().out), indent=1, default=lambda o: int(o)))
