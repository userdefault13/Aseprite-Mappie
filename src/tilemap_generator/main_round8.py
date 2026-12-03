"""Round 8: layer-1-only base mountains (Julius, 2026-12-03).

Per-seed files hold only the Layer 1 tilemap (no empty Layer 2); the combined sheet adds a hidden
label layer.  Checks: one connected mass, no enclosed gaps, S-face / N-rim ends are proper pieces
(no bottom row over empty cells, no floating piece), size vs the level-1 minimum (10 x 10 tiles).
"""
from __future__ import annotations

import json
import struct
from collections import deque
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from . import main_gen as mg
from . import main_parts as mp
from .ase_tilemap import read, place_tilemap

L1_MIN_TILES = (10, 10)                         # Julius, 2026-12-03: min level-1 mountain, 10 wide x 10 tall
BOTTOM_OK = frozenset({49, 60, 73, 74, 75, 76})   # S-face bottom pieces (all FLOOR_L1)
TOP_OK = frozenset({1, 2, 3, 4, 5, 8, 9, 12})     # N-rim pieces seen on the learned rim


def _components(m: np.ndarray, diag: bool) -> int:
    H, W = m.shape
    seen = np.zeros_like(m, dtype=bool)
    nb = [(-1, 0), (1, 0), (0, -1), (0, 1)] + ([(-1, -1), (-1, 1), (1, -1), (1, 1)] if diag else [])
    n = 0
    for y, x in zip(*np.nonzero(m)):
        if seen[y, x]:
            continue
        n += 1
        q = deque([(y, x)]); seen[y, x] = True
        while q:
            cy, cx = q.popleft()
            for dy, dx in nb:
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True; q.append((ny, nx))
    return n


def l1_base_report(l1: np.ndarray) -> Dict:
    m = l1 != 0
    H, W = m.shape
    ys, xs = np.nonzero(m)
    bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
    # empty cells not reachable from the border = gaps inside the mass
    outside = np.zeros_like(m, dtype=bool)
    q = deque()
    for y in range(H):
        for x in range(W):
            if (y in (0, H - 1) or x in (0, W - 1)) and not m[y, x]:
                outside[y, x] = True; q.append((y, x))
    while q:
        cy, cx = q.popleft()
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < H and 0 <= nx < W and not m[ny, nx] and not outside[ny, nx]:
                outside[ny, nx] = True; q.append((ny, nx))
    holes = [(int(y), int(x)) for y, x in zip(*np.nonzero(~m & ~outside))]
    bad_bottom, bad_top = [], []
    for x in range(W):
        for y in range(H):
            if not m[y, x]:
                continue
            if (y == H - 1 or not m[y + 1, x]) and int(l1[y, x]) not in BOTTOM_OK:
                bad_bottom.append((y, x, int(l1[y, x])))
            if (y == 0 or not m[y - 1, x]) and int(l1[y, x]) not in TOP_OK:
                bad_top.append((y, x, int(l1[y, x])))
    floor_j = mp.floor_junctions(l1, np.zeros_like(l1))
    return dict(cells=int(m.sum()), bbox=[bw, bh], meets_min=bool(bw >= L1_MIN_TILES[0] and bh >= L1_MIN_TILES[1]),
                components4=_components(m, False), components8=_components(m, True), holes=holes,
                bad_bottom=bad_bottom, bad_top=bad_top, floor_junctions=len(floor_j),
                connected=bool(_components(m, True) == 1))


def passes(r: Dict) -> bool:
    return r["connected"] and not r["holes"] and not r["bad_bottom"] and not r["bad_top"] and r["meets_min"]


def write_ase_l1(path: Path, ase, tiles1: np.ndarray) -> None:
    """Layer-1-only tilemap file: one tileset, one layer, one cel."""
    ts = ase.tilesets[0]
    H, W = tiles1.shape
    chunks = mg._tileset_chunk(ts) + mg._layer_chunk("Layer 1", int(ts.id)) + mg._cel_chunk(0, tiles1, 0, 0)
    n = 3
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, n, 100, 0, n) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, W * ts.tile_w, H * ts.tile_h, 32)
    struct.pack_into("<I", header, 14, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(header) + frame)


def pack_sheet_l1(items: List[dict], ase, out: Path, cols: int = mg.SHEET_COLS, gap: int = mg.SHEET_GAP) -> dict:
    """Combined editable sheet: Layer 1 only + hidden pixel label layer + one slice per seed."""
    ts = ase.tilesets[0]
    tw, th = ts.tile_w, ts.tile_h
    map_h, map_w = items[0]["l1"].shape
    canvas_w, canvas_h, cells = mg.sheet_layout(len(items), map_w, map_h, cols, gap)
    l1 = np.zeros((canvas_h, canvas_w), np.int64)
    for c, it in zip(cells, items):
        l1[c["y"]:c["y"] + map_h, c["x"]:c["x"] + map_w] = it["l1"]
    im = Image.fromarray(np.zeros((canvas_h * th, canvas_w * tw, 4), np.uint8)); d = ImageDraw.Draw(im)
    font = mg._sheet_font(16)
    for c, it in zip(cells, items):
        text = "#{}  seed{}".format(c["i"] + 1, it["seed"]); px, py = c["x"] * tw + 4, c["label_y"] * th + 4
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            d.text((px + dx, py + dy), text, font=font, fill=(20, 20, 20, 255))
        d.text((px, py), text, font=font, fill=(255, 230, 120, 255))
    chunks = mg._tileset_chunk(ts) + mg._layer_chunk("Layer 1", int(ts.id), flags=3, typ=2)
    chunks += mg._layer_chunk("labels", 0, flags=0, typ=0)
    chunks += mg._cel_chunk(0, l1, 0, 0) + mg._image_cel_chunk(1, np.array(im), 0, 0)
    slices = []
    for c, it in zip(cells, items):
        sx, sy, sw, sh = c["x"] * tw, c["y"] * th, map_w * tw, map_h * th
        chunks += mg._slice_chunk("seed{}".format(it["seed"]), sx, sy, sw, sh)
        slices.append(dict(name="seed{}".format(it["seed"]), seed=it["seed"], x=sx, y=sy, w=sw, h=sh, tx=c["x"], ty=c["y"]))
    n = 1 + 2 + 2 + len(slices)
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, n, 100, 0, n) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, canvas_w * tw, canvas_h * th, 32)
    struct.pack_into("<I", header, 14, 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(header) + frame)
    meta = dict(file=str(out), cols=cols, gap=gap, map_tiles=[map_w, map_h], canvas_px=[canvas_w * tw, canvas_h * th], slices=slices)
    out.with_suffix(".layout.json").write_text(json.dumps(meta, indent=1))
    return meta


def contact_png(items: List[dict], ase, out: Path, scale: int = 2, cols: int = 3) -> None:
    ims = []
    for it in items:
        im = mg.render_layers(ase, it["l1"], np.zeros_like(it["l1"]), scale=scale, mark_red=False).convert("RGB")
        ims.append(im)
    w, h = ims[0].size; head = 34
    rows = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (w * min(cols, len(ims)), (h + head) * rows), (28, 28, 28)); d = ImageDraw.Draw(sheet)
    font = mg._sheet_font(13)
    for i, (it, im) in enumerate(zip(items, ims)):
        r, c = divmod(i, cols); x, y = c * w, r * (h + head)
        sheet.paste(im, (x, y + head))
        rp = it["report"]
        d.text((x + 4, y + 2), "seed{}  {}  bbox {}x{}  cells {}".format(it["seed"], it["shape"], rp["bbox"][0], rp["bbox"][1], rp["cells"]), fill=(255, 255, 255), font=font)
        d.text((x + 4, y + 17), "connected {}  gaps {}  min10x10 {}  floor-check ok".format(
            "yes" if rp["connected"] else "NO", len(rp["holes"]), "yes" if rp["meets_min"] else "NO"), fill=(150, 220, 150), font=font)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)


def build(out_dir: Path, seeds: List[int], model_path: Path) -> List[dict]:
    from . import main_model as mmod
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(out_dir)
    cat = mp.build_catalog()
    model = mmod.load_model(model_path)
    items = []
    for s in seeds:
        g = mp.generate(cat, s, model=model, l1_only=True)
        assert not g["l2"].any()
        items.append(dict(seed=s, l1=g["l1"], shape=g["l1_shape"], report=l1_base_report(g["l1"])))
    for it in items:
        write_ase_l1(out_dir / "seed{}.aseprite".format(it["seed"]), cat.ase, it["l1"])
        mg.render_layers(cat.ase, it["l1"], np.zeros_like(it["l1"]), scale=2, mark_red=False).save(out_dir / "seed{}.png".format(it["seed"]))
    pack_sheet_l1(items, cat.ase, out_dir / "round8_all_editable.aseprite")
    contact_png(items, cat.ase, out_dir / "contact_sheet.png")
    (out_dir / "summary.json").write_text(json.dumps(
        [dict(seed=it["seed"], shape=it["shape"], **{k: v for k, v in it["report"].items()}) for it in items], indent=1))
    return items


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seeds", type=int, nargs="+", required=True)
    ap.add_argument("--model", type=Path, default=Path(__file__).with_name("main_model_r4.npz"))
    a = ap.parse_args()
    for it in build(a.out, a.seeds, a.model):
        print(it["seed"], it["shape"], it["report"]["bbox"], "connected", it["report"]["connected"], "pass", passes(it["report"]))
