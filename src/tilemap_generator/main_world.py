"""Range mode + lakes and forests on the ground around the range (round 11).

Tile source (no 8px forest/lake tiles with neighbour examples exist in the main tileset, his current .aseprite files,
Desktop/mountain.aseprite or the GotchiCraft refs): the repo's existing 16px terrain painter (examples/*.aseprite +
terrain.bitmask.json, `tileset paint`). Its 16px layer PNGs are cut into 8px quarter tiles and stored as their own
tileset (tileset 2) with their own tilemap layers: ``lake``, ``lake bank``, ``forest``. The ``ground`` layer stays the
main tileset's grass (tile 102). Art mismatch: 16px source art, a different grass colour and palette.

Placement is planned on the 16px terrain grid (2x2 cells of 8px). A terrain cell is only used when every cell within a
grass margin of it (3 terrain tiles for lakes including the bank, 2 for forest) is free of L1 / L2 cliff tiles, so a
cliff tile never touches water, a bank or a tree.
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

CELL = 2  # 8px cells per 16px terrain tile
M_LAKE = 3  # terrain tiles of grass between a cliff cell and the lake bank
M_FOREST = 2  # ... and between a cliff cell and a tree
LAKE_SEP = 4  # lake <-> lake
FOREST_LAKE = 2  # forest <-> lake bank
EDGE = 3  # terrain tiles kept free at the map border
LAYER_SOURCES = (  # painter layer pngs -> our layer (composited bottom to top)
    ("lake", ("water_deep.png", "water_shallow.png", "water_lake.png")),
    ("lake bank", ("lakebank.png",)),
    ("forest", ("trees.png",)),
)


def terrain_occupancy(l1: np.ndarray, l2: np.ndarray) -> np.ndarray:
    occ = (l1 != 0) | (l2 != 0)
    H, W = occ.shape
    h, w = H // CELL, W // CELL
    return occ[:h * CELL, :w * CELL].reshape(h, CELL, w, CELL).any(axis=(1, 3))


def dilate(m: np.ndarray, r: int) -> np.ndarray:
    """Chebyshev dilation by r (separable)."""
    out = m.copy()
    if r <= 0:
        return out
    for axis in (0, 1):
        p = np.pad(out, [(r, r) if a == axis else (0, 0) for a in (0, 1)])
        acc = np.zeros_like(out)
        for s in range(2 * r + 1):
            acc |= p[s:s + out.shape[0]] if axis == 0 else p[:, s:s + out.shape[1]]
        out = acc
    return out


def _label(m: np.ndarray, eight: bool = True):
    h, w = m.shape
    lab = np.zeros((h, w), np.int32)
    n = 0
    nb = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)] if eight else [(-1, 0), (1, 0), (0, -1), (0, 1)]
    for y, x in zip(*np.nonzero(m)):
        if lab[y, x]:
            continue
        n += 1
        lab[y, x] = n
        st = [(y, x)]
        while st:
            cy, cx = st.pop()
            for dy, dx in nb:
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not lab[ny, nx]:
                    lab[ny, nx] = n
                    st.append((ny, nx))
    return lab, n


def _blob(rng, cy, cx, ry, rx, wiggle, shape):
    """Organic blob: elliptical radius modulated by a few random harmonics."""
    h, w = shape
    ys, xs = np.mgrid[0:h, 0:w]
    rot = rng.uniform(0, math.pi)
    dy, dx = ys - cy, xs - cx
    u = dx * math.cos(rot) + dy * math.sin(rot)
    v = -dx * math.sin(rot) + dy * math.cos(rot)
    th = np.arctan2(v / ry, u / rx)
    mod = np.ones_like(th)
    for k in range(2, 7):
        mod += rng.uniform(0.3, 1.0) * wiggle / (k / 2) * np.cos(k * th + rng.uniform(0, 2 * math.pi)) * rng.choice([-1, 1])
    d = np.sqrt((u / rx) ** 2 + (v / ry) ** 2) / np.clip(mod, 0.55, 1.6)
    return d < 1.0


def _smooth(m: np.ndarray, iters: int = 2) -> np.ndarray:
    m = m.copy()
    for _ in range(iters):
        p = np.pad(m, 1)
        n4 = p[:-2, 1:-1].astype(int) + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
        m = np.where(m, n4 >= 2, n4 >= 3)
    return m


def _largest(m: np.ndarray) -> np.ndarray:
    lab, n = _label(m, eight=False)
    if n <= 1:
        return m
    sizes = np.bincount(lab.ravel())[1:]
    return lab == (1 + int(np.argmax(sizes)))


def _chebyshev_to_outside(S: np.ndarray, cap: int) -> np.ndarray:
    """Chebyshev distance of each S cell to the nearest non-S cell (capped)."""
    d = np.zeros(S.shape, np.int32)
    cur = S.copy()
    for k in range(1, cap + 1):
        p = np.pad(cur, 1, constant_values=False)
        inner = cur.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                inner &= p[1 + dy:1 + dy + S.shape[0], 1 + dx:1 + dx + S.shape[1]]
        d[cur] = k
        cur = inner
    d[cur] = cap + 1
    return d


def plan_terrain(l1: np.ndarray, l2: np.ndarray, seed: int, lakes=(6, 8), forest_clusters=(12, 18),
                 belts=(4, 6), foothills=(6, 9)) -> dict:
    """Seeded lake / forest plan on the 16px terrain grid. grid: (h, w) of 'G' 'L' '~' '`' 'F' 'T'."""
    rng = np.random.default_rng(int(seed) * 7919 + 11)
    occ = terrain_occupancy(l1, l2)
    h, w = occ.shape
    border = np.ones((h, w), bool)
    border[EDGE:h - EDGE, EDGE:w - EDGE] = False
    mount_lake = dilate(occ, M_LAKE) | border
    mount_forest = dilate(occ, M_FOREST) | border
    grid = np.full((h, w), "G", dtype="<U1")
    lake_all = np.zeros((h, w), bool)
    lake_list = []
    n_lakes = int(rng.integers(lakes[0], lakes[1] + 1))
    nl_y, nl_x = np.nonzero(dilate(occ, M_LAKE + 14) & ~dilate(occ, M_LAKE + 6) & ~border)  # lakes 6..14 tiles off the cliffs
    tries = 0
    while len(lake_list) < n_lakes and tries < 600:
        tries += 1
        R = float(rng.uniform(8, 22)) if len(lake_list) < n_lakes - 2 else float(rng.uniform(7, 14))
        if len(lake_list) >= n_lakes - 2 and len(nl_y):
            i = int(rng.integers(len(nl_y)))
            cy, cx = int(nl_y[i]), int(nl_x[i])
        else:
            cy, cx = int(rng.integers(EDGE, h - EDGE)), int(rng.integers(EDGE, w - EDGE))
        ry, rx = R * rng.uniform(0.6, 1.0), R * rng.uniform(0.9, 1.5)
        S = _blob(rng, cy, cx, ry, rx, 0.22, (h, w))
        S = _largest(_smooth(S, 2))
        if S.sum() < 70:
            continue
        if (S & (mount_lake | dilate(lake_all, LAKE_SEP))).any():
            continue
        # the bank ring is part of S, so S itself already keeps M_LAKE tiles from the cliffs
        lake_all |= S
        d = _chebyshev_to_outside(S, 6)
        ring = S & (d == 1)
        shallow = S & (d >= 2) & (d <= 3)
        deep = S & (d >= 4)
        grid[ring] = "L"
        grid[shallow] = "~"
        grid[deep] = "`"
        lake_list.append(dict(cy=cy, cx=cx, cells=int(S.sum()), deep=int(deep.sum())))
    allowed = ~(mount_forest | dilate(lake_all, FOREST_LAKE))
    forest = np.zeros((h, w), bool)
    kinds = []

    def add(mask, kind):
        m = mask & allowed & ~forest
        if m.sum() >= 8:
            forest[m] = True
            kinds.append(kind)

    for _ in range(int(rng.integers(forest_clusters[0], forest_clusters[1] + 1))):
        for _t in range(40):
            cy, cx = int(rng.integers(EDGE, h - EDGE)), int(rng.integers(EDGE, w - EDGE))
            if not allowed[cy, cx]:
                continue
            R = float(rng.uniform(4.0, 13.0))
            add(_blob(rng, cy, cx, R * rng.uniform(0.6, 1.0), R * rng.uniform(0.9, 1.4), 0.3, (h, w)), "cluster")
            break
    for _ in range(int(rng.integers(belts[0], belts[1] + 1))):  # belts: smooth random walks stamped with discs
        for _t in range(40):
            y, x = float(rng.integers(EDGE, h - EDGE)), float(rng.integers(EDGE, w - EDGE))
            if allowed[int(y), int(x)]:
                break
        ang = float(rng.uniform(0, 2 * math.pi))
        m = np.zeros((h, w), bool)
        ys, xs = np.mgrid[0:h, 0:w]
        for _s in range(int(rng.integers(50, 130))):
            ang += float(rng.normal(0, 0.18))
            y, x = y + math.sin(ang) * 1.5, x + math.cos(ang) * 1.5
            if not (EDGE < y < h - EDGE and EDGE < x < w - EDGE):
                break
            rad = float(np.clip(2.6 + 1.2 * math.sin(_s / 7.0) + rng.normal(0, 0.3), 1.6, 4.2))
            y0, y1, x0, x1 = max(0, int(y - 5)), min(h, int(y + 6)), max(0, int(x - 5)), min(w, int(x + 6))
            sub = (ys[y0:y1, x0:x1] - y) ** 2 + (xs[y0:y1, x0:x1] - x) ** 2 < rad * rad
            m[y0:y1, x0:x1] |= sub
        add(_smooth(m, 1), "belt")
    near = dilate(occ, M_FOREST + 3) & ~dilate(occ, M_FOREST) & allowed  # foothill band, 2..5 tiles off the cliffs
    ny, nx = np.nonzero(near)
    for _ in range(int(rng.integers(foothills[0], foothills[1] + 1))):
        if not len(ny):
            break
        i = int(rng.integers(len(ny)))
        R = float(rng.uniform(3.0, 8.0))
        add(_blob(rng, int(ny[i]), int(nx[i]), R * rng.uniform(0.6, 1.0), R * rng.uniform(1.0, 1.8), 0.3, (h, w)), "foothill")
    forest = _smooth(forest, 1) & allowed
    lab, n = _label(forest)
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    for i in range(1, n + 1):
        if sizes[i] < 6:
            forest[lab == i] = False
    ft = rng.random((h, w)) < 0.75
    grid[forest & ft] = "F"
    grid[forest & ~ft] = "T"
    lab, n = _label(forest)
    near_f = dilate(occ, M_FOREST + 3) & forest
    fl = np.unique(lab[near_f])
    return dict(grid=grid, occ=occ, lakes=lake_list, forest_cells=int(forest.sum()), forest_patches=int(n),
                foothill_forest_patches=int((fl > 0).sum()),
                counts=dict(lakes=len(lake_list), lake_cells=int(lake_all.sum()), forest_patches=int(n),
                            forest_cells=int(forest.sum()), foothill_forest_patches=int((fl > 0).sum())))


def clearance(grid: np.ndarray, occ: np.ndarray) -> int:
    """Smallest Chebyshev distance (terrain tiles) from any lake / bank / tree cell to a cliff cell (big if no pair)."""
    feat = grid != "G"
    for r in range(0, 12):
        if (dilate(occ, r) & feat).any():
            return r
    return 99


def _components(grid: np.ndarray, pad: int = 3):
    feat = grid != "G"
    lab, n = _label(dilate(feat, 3))
    lab = np.where(feat, lab, 0)
    h, w = grid.shape
    out = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(lab == i)
        if not len(ys):
            continue
        out.append((max(0, ys.min() - pad), min(h, ys.max() + 1 + pad), max(0, xs.min() - pad), min(w, xs.max() + 1 + pad), lab == i))
    return out


def _paint_crop(ascii_rows, seed, root: Path, tmp: Path):
    from PIL import Image
    tmp.mkdir(parents=True, exist_ok=True)
    asc = tmp / "crop.txt"
    asc.write_text("\n".join(ascii_rows) + "\n", encoding="utf-8")
    layers = tmp / "layers"
    env = dict(os.environ, MAPPIE_LAYER_EXPORT_DIR=str(layers),
               PYTHONPATH=str(root / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""))
    subprocess.run([sys.executable, "-m", "tilemap_generator.app", "tileset", "paint", "--ascii", str(asc),
                    "--out", str(tmp / "terrain.aseprite"), "--no-open", "--water-border-width", "0",
                    "--treeset", str(root / "examples" / "trees.aseprite"), "--no-export-map",
                    "--tree-seed", str(seed)], check=True, env=env, cwd=str(root), stdout=subprocess.DEVNULL)
    W, H = len(ascii_rows[0]) * 16, len(ascii_rows) * 16
    out = {}
    for name, files in LAYER_SOURCES:
        im = Image.new("RGBA", (W, H))
        for f in files:
            src = Image.open(layers / f).convert("RGBA")
            assert src.size == (W, H), (f, src.size)
            im.alpha_composite(src)
        out[name] = np.asarray(im)
    return out


def paint_terrain(grid: np.ndarray, seed: int, root: Path, size_cells) -> dict:
    """Paint every feature cluster with the existing 16px painter and cut it into 8px quarter tiles.
    Returns dict(tiles=(n,8,8,4) with tiles[0] empty, grids={layer: (H,W) ids}, painted_crops=n)."""
    H, W = size_cells
    table = {np.zeros((8, 8, 4), np.uint8).tobytes(): 0}
    tiles = [np.zeros((8, 8, 4), np.uint8)]
    grids = {name: np.zeros((H, W), np.int64) for name, _ in LAYER_SOURCES}
    crops = _components(grid)
    with tempfile.TemporaryDirectory(prefix="mappie_r11_") as td:
        for ci, (y0, y1, x0, x1, own) in enumerate(crops):
            sub = np.where(own[y0:y1, x0:x1], grid[y0:y1, x0:x1], "G")  # other clusters inside this bbox are painted by their own crop
            rows = ["".join(r) for r in sub]
            imgs = _paint_crop(rows, int(seed) * 1000 + ci, root, Path(td) / ("c%d" % ci))
            for name, arr in imgs.items():
                arr = arr.copy()
                arr[arr[..., 3] == 0] = 0
                hh, ww = arr.shape[0] // 8, arr.shape[1] // 8
                q = arr.reshape(hh, 8, ww, 8, 4).transpose(0, 2, 1, 3, 4)
                for yy in range(hh):
                    for xx in range(ww):
                        t = q[yy, xx]
                        if not t[..., 3].any():
                            continue
                        key = t.tobytes()
                        i = table.get(key)
                        if i is None:
                            i = table[key] = len(tiles)
                            tiles.append(t.copy())
                        gy, gx = y0 * CELL + yy, x0 * CELL + xx
                        assert grids[name][gy, gx] == 0, (name, ci, gy, gx, (y0, y1, x0, x1), str(grid[gy // 2, gx // 2]))
                        grids[name][gy, gx] = i
    return dict(tiles=np.stack(tiles), grids=grids, painted_crops=len(crops))


def write_world_ase(path, cat, ground, l1, l2, terrain: dict) -> list:
    """Layers bottom to top: ground, lake, lake bank, forest, mountain (= L1), L2 (no empty layers). Tilesets: 0, 1 = main, 2 = terrain."""
    import struct
    from .ase_tilemap import Tileset
    from .main_gen import _tileset_chunk, _layer_chunk, _cel_chunk
    ts0, ts1 = cat.ase.tilesets[0], cat.ase.tilesets[1]
    ts2 = Tileset(id=2, tile_w=8, tile_h=8, tiles=np.ascontiguousarray(terrain["tiles"]), name="terrain 16px quarters")
    layers = [("ground", 0, ground)]
    for name, _ in LAYER_SOURCES:
        g = terrain["grids"][name]
        if g.any():
            layers.append((name, 2, g))
    layers += [("mountain", 0, l1)] + ([("L2", 1, l2)] if l2 is not None and l2.any() else [])
    H, W = l1.shape
    chunks = _tileset_chunk(ts0) + _tileset_chunk(ts1) + _tileset_chunk(ts2)
    chunks += b"".join(_layer_chunk(n, t) for n, t, _g in layers)
    chunks += b"".join(_cel_chunk(i, g, 0, 0) for i, (_n, _t, g) in enumerate(layers))
    n = 3 + 2 * len(layers)
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, n, 100, 0, n) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, W * 8, H * 8, 32)
    struct.pack_into("<I", header, 14, 1)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes(header) + frame)
    return [n for n, _t, _g in layers]


def render_world_png(cat, ground, l1, l2, terrain: dict, max_px: int = 2048):
    from PIL import Image
    H, W = l1.shape
    img = np.zeros((H * 8, W * 8, 4), np.uint8)
    t0, t1, t2 = cat.ase.tilesets[0].tiles, cat.ase.tilesets[1].tiles, terrain["tiles"]
    order = [(ground, t0)] + [(terrain["grids"][n], t2) for n, _ in LAYER_SOURCES] + [(l1, t0), (l2, t1)]
    for grid, tiles in order:
        if not grid.any():
            continue
        T = tiles[grid].transpose(0, 2, 1, 3, 4).reshape(H * 8, W * 8, 4)
        a = T[..., 3:4].astype(np.float32) / 255
        img[..., :3] = (T[..., :3] * a + img[..., :3] * (1 - a)).astype(np.uint8)
        img[..., 3] = np.maximum(img[..., 3], T[..., 3])
    im = Image.fromarray(img, "RGBA")
    s = max_px / max(im.size)
    return im.resize((int(im.size[0] * s), int(im.size[1] * s)), Image.LANCZOS) if s < 1 else im


def cell_clearance(l1: np.ndarray, l2: np.ndarray, grids: dict) -> int:
    """Smallest Chebyshev distance in 8px cells between any lake / bank / tree tile and any cliff tile."""
    cliff = (l1 != 0) | (l2 != 0)
    feat = np.zeros_like(cliff)
    for g in grids.values():
        feat |= g != 0
    for r in range(0, 24):
        if (dilate(cliff, r) & feat).any():
            return r
    return 99
