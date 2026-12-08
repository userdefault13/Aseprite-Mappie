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
    rows = ["".join(np.where(np.isin(r, HILL_CHARS), "G", r)) for r in sub]
    code_root = Path(code_root) if code_root else Path(__file__).resolve().parents[2]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mappie_r14_") as td:
        cfg = absolute_terrain_config(cfg_path, assets_root, Path(td) / "terrain.json")
        imgs = paint_layers(rows, cfg, code_root, Path(td) / "paint", seed)
    terrain = quarter_cut(imgs, ((y0 - py0) * 16, (x0 - px0) * 16, h * 16, w * 16))
    target = np.kron(target16, np.ones((2, 2), np.int64)).astype(bool)
    if learned_version != 18:
        from . import main_l1_join as _j
        _j.use_version(learned_version)
    if learned_version >= 27:   # rule 2: empty grass that is not path (Dirt), tree, POI, water or bank may become mountain
        from . import main_l1_join as _j2
        gr = terrain["grids"]
        z = np.zeros(target.shape, bool)
        nz = lambda n: (gr[n] != 0) if n in gr else z
        _j2.RULE2_PATH = nz("Dirt")
        _j2.RULE2_GRASS = nz("Grass") & ~(nz("Dirt") | nz("Trees") | nz("POI") | nz("WaterDeep") | nz("WaterShallow") | nz("WaterLake") | nz("WaterRiver") | nz("LakeBank") | nz("Shoreline"))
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
    cat = mp.build_catalog()
    r13.attach(cat)
    layers = write_world_ase(out_dir / (stem + ".aseprite"), cat, terrain, res["l1"])
    render(cat, terrain, res["l1"]).save(out_dir / (stem + "_preview.png"))
    np.savez_compressed(out_dir / (stem + "_mountain.npz"), mountain=res["l1"], target=target)
    rep = dict(ascii=str(ascii_path), window_16px=list(window), seed=seed, mountain_seed=mountain_seed, grow_from_center=bool(grow_from_center), multi_piece=bool(multi_piece), layers=layers, stats=res["stats"],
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
    ap.add_argument("--learned-version", type=int, default=18, choices=(15, 16, 17, 18, 20, 21, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35), help="round 20: learned pair/window set (18 = default, unchanged)")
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
