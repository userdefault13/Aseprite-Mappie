"""Procedural mountains from Julius's 2026-11-30 parts catalog.

Round 1 (kept in history) treated the file as example maps. Round 2+ uses
main_parts: each 4-connected block is a multi-tile part, stamped by a
neighbour bitmask at coarse part-cell resolution. Long L1 ranges with bends;
L2 caps on the L1 plateau with margin.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import struct
import zlib
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from tilemap_generator.ase_tilemap import AseFile, read, place_tilemap, Slice
from tilemap_generator import main_autotile as at

DEFAULT_SIZE = (56, 40)  # tiles (W, H)
GRASS = (65, 111, 56, 255)
L2_CAP_COUNT = ((1, 0.55), (2, 0.35), (3, 0.10))
L2_CAP_GAP = 3
EDGE_MARGIN = 2


def _root(root=None) -> Path:
    return at._root(root)


# --- masks ------------------------------------------------------------------

def _keep_largest(m: np.ndarray) -> np.ndarray:
    H, W = m.shape
    seen = np.zeros_like(m, dtype=bool)
    best = None
    for y in range(H):
        for x in range(W):
            if not m[y, x] or seen[y, x]:
                continue
            st = [(y, x)]
            cells = []
            seen[y, x] = True
            while st:
                cy, cx = st.pop()
                cells.append((cy, cx))
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        st.append((ny, nx))
            if best is None or len(cells) > len(best):
                best = cells
    out = np.zeros_like(m)
    if best:
        for y, x in best:
            out[y, x] = True
    return out


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    if r <= 0:
        return np.asarray(m, dtype=bool).copy()
    out = np.asarray(m, dtype=bool).copy()
    ys, xs = np.where(m)
    H, W = m.shape
    for y, x in zip(ys.tolist(), xs.tolist()):
        out[max(0, y - r): min(H, y + r + 1), max(0, x - r): min(W, x + r + 1)] = True
    return out


def _erode(m: np.ndarray, r: int) -> np.ndarray:
    if r <= 0:
        return np.asarray(m, dtype=bool).copy()
    return ~_dilate(~np.asarray(m, dtype=bool), r) & np.asarray(m, dtype=bool)


def _min_width(F: np.ndarray) -> int:
    mw = 10 ** 9
    for arr in (F, F.T):
        for row in arr:
            if not row.any():
                continue
            n = 0
            for v in list(row) + [False]:
                if v:
                    n += 1
                elif n:
                    mw = min(mw, n)
                    n = 0
    return 0 if mw == 10 ** 9 else int(mw)


def _trim_thin(m: np.ndarray, min_w: int = 2) -> np.ndarray:
    """Drop 1-neighbour juts and fill 3-neighbour notches; keep one piece."""
    out = np.asarray(m, dtype=bool).copy()
    h, w = out.shape
    for _ in range(16):
        changed = 0
        rem = []
        ys, xs = np.where(out)
        for y, x in zip(ys.tolist(), xs.tolist()):
            n = 0
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and out[yy, xx]:
                    n += 1
            if n <= 1:
                rem.append((y, x))
        for y, x in rem:
            out[y, x] = False
        changed += len(rem)
        add = []
        ys, xs = np.where(~out)
        for y, x in zip(ys.tolist(), xs.tolist()):
            n = 0
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and out[yy, xx]:
                    n += 1
            if n >= 3:
                add.append((y, x))
        for y, x in add:
            out[y, x] = True
        changed += len(add)
        if not changed:
            break
    return _keep_largest(at.fill_holes(out))


def _shape(rng: random.Random, w: int, h: int, kind: str) -> np.ndarray:
    m = np.zeros((h, w), dtype=bool)
    if kind == "rect":
        m[:, :] = True
    elif kind == "L":
        cw = max(5, int(w * rng.uniform(0.4, 0.6)))
        ch = max(5, int(h * rng.uniform(0.4, 0.6)))
        m[:, :cw] = True
        m[h - ch:, :] = True
        if rng.random() < 0.5:
            m = m[:, ::-1]
    elif kind == "U":
        m[:, :] = True
        nw = max(3, int(w * rng.uniform(0.25, 0.4)))
        nh = max(3, int(h * rng.uniform(0.2, 0.35)))
        x0 = (w - nw) // 2
        m[:nh, x0: x0 + nw] = False
    else:  # octagon, 45-degree cuts
        m[:, :] = True
        c = int(rng.randint(2, max(2, min(w, h) // 3)))
        for k in range(c):
            m[k, : c - k] = False
            m[k, w - c + k:] = False
            m[h - 1 - k, : c - k] = False
            m[h - 1 - k, w - c + k:] = False
    return m



def _octagon_face(w: int, h: int, face: int) -> np.ndarray:
    """Octagon whose cardinal faces are `face` tiles (45-degree cuts)."""
    face = max(2, min(face, w - 4, h - 4))
    # top/bottom face length = w - 2*cut  => cut = (w - face) // 2
    cut_w = max(2, (w - face) // 2)
    cut_h = max(2, (h - face) // 2)
    # use the same cut for a regular 45-degree look, limited by both axes
    c = min(cut_w, cut_h)
    m = np.ones((h, w), dtype=bool)
    for k in range(c):
        m[k, : c - k] = False
        m[k, w - c + k:] = False
        m[h - 1 - k, : c - k] = False
        m[h - 1 - k, w - c + k:] = False
    return m


def _place(mask: np.ndarray, W: int, H: int, rng: random.Random, margin: int = EDGE_MARGIN) -> Optional[np.ndarray]:
    h, w = mask.shape
    if w > W - 2 * margin or h > H - 2 * margin:
        return None
    x = rng.randint(margin, W - w - margin)
    y = rng.randint(margin, H - h - margin)
    full = np.zeros((H, W), dtype=bool)
    full[y: y + h, x: x + w] = mask
    return _keep_largest(full)


def library_masks(ase, level: str, min_cells: int = 40) -> List[np.ndarray]:
    """Solid footprints from his substantial painted components (legal shapes)."""
    info = at.LAYER_INFO[level]
    cel, _lay, _ts = ase.tilemap(info["layer"])
    out = []
    for g in at.components(cel.ids):
        F = at.fill_holes(g != 0)
        if int(F.sum()) < min_cells or min(F.shape) < 6:
            continue
        # allow a 2-wide waist on otherwise large mounds (his 10x13 plus-hole fill)
        if _min_width(F) < (2 if int(F.sum()) >= 70 else 3):
            continue
        h, w = F.shape
        if max(h, w) / max(1, min(h, w)) > 2.2:
            continue  # skip long thin side-wall demos
        if w > 16 or h > 18:
            continue
        # drop huge exploded L2 rings (holes bigger than the ring)
        painted = int((g != 0).sum())
        if int(F.sum()) - painted > painted * 0.5:
            continue
        out.append(F)
        out.append(F[:, ::-1])  # horizontal flip only (south face stays south)
    return out


def make_l1_mask(rng: random.Random, W: int, H: int, templates: Optional[List[np.ndarray]] = None) -> Tuple[np.ndarray, str]:
    """Modest octagon / library silhouette, short cardinal faces like his 10x10 and 10x13 mounds."""
    tries = []
    if templates:
        tmpl = templates[rng.randrange(len(templates))].copy()
        placed = _place(tmpl, W, H, rng)
        if placed is not None:
            tries.append((placed, "lib{}x{}".format(tmpl.shape[1], tmpl.shape[0])))
    # procedural octagon with face length 2 (his run_n is 2) and width close to 10-14
    for _ in range(8):
        w = int(rng.choice((10, 11, 12, 13, 14)))
        h = int(rng.choice((10, 11, 12, 13, 14, 15, 16)))
        face = 2
        raw = _trim_thin(_octagon_face(w, h, face), 2)
        if int(raw.sum()) < 40 or _min_width(raw) < 2:
            continue
        placed = _place(raw, W, H, rng)
        if placed is not None:
            tries.append((placed, "octagon{}x{}f{}".format(w, h, face)))
            break
    if tries:
        return tries[rng.randrange(len(tries))] if templates and rng.random() < 0.45 and len(tries) > 1 else tries[0]
    # last resort: 10x12 octagon centered
    raw = _trim_thin(_octagon_face(10, 12, 2), 2)
    full = np.zeros((H, W), dtype=bool)
    y, x = (H - 12) // 2, (W - 10) // 2
    full[y: y + raw.shape[0], x: x + raw.shape[1]] = raw
    return _keep_largest(full), "octagon10x12f2"


def make_cap_masks(l1: np.ndarray, rng: random.Random, templates: Optional[List[np.ndarray]] = None) -> Tuple[np.ndarray, List[str]]:
    r = rng.random()
    acc, want = 0.0, 1
    for n, pr in L2_CAP_COUNT:
        acc += pr
        if r <= acc:
            want = n
            break
    H, W = l1.shape
    # try margin 2 first, then 1 so a cap can still sit on a modest plateau
    out = np.zeros((H, W), dtype=bool)
    shapes: List[str] = []
    for _i in range(want):
        placed = False
        for margin in (2, 1):
            interior = _erode(at.fill_holes(l1), margin)
            if not interior.any():
                continue
            cands: List[Tuple[np.ndarray, str]] = []
            if templates:
                t = templates[rng.randrange(len(templates))]
                # shrink very large library caps so they can sit on L1
                cap = t
                if cap.shape[0] > 14 or cap.shape[1] > 12:
                    # skip oversized library pieces
                    cap = None
                if cap is not None:
                    cands.append((cap, "lib{}x{}".format(cap.shape[1], cap.shape[0])))
            for _ in range(6):
                w = int(rng.choice((8, 9, 10, 11)))
                h = int(rng.choice((8, 9, 10, 11, 12)))
                raw = _trim_thin(_octagon_face(w, h, 2), 2)
                if int(raw.sum()) >= 24 and _min_width(raw) >= 2:
                    cands.append((raw, "octagon{}x{}".format(w, h)))
            rng.shuffle(cands)
            free = interior & ~_dilate(out, L2_CAP_GAP)
            for cap, label in cands:
                ch, cw = cap.shape
                places = []
                for y in range(0, H - ch + 1):
                    for x in range(0, W - cw + 1):
                        if y + ch <= H and x + cw <= W and np.all(free[y: y + ch, x: x + cw][cap]):
                            places.append((y, x))
                if not places:
                    continue
                y, x = places[rng.randrange(len(places))]
                full = np.zeros((H, W), dtype=bool)
                full[y: y + ch, x: x + cw] = cap
                full = _keep_largest(at.fill_holes(full)) & interior
                if int(full.sum()) < 24:
                    continue
                out |= full
                shapes.append(label)
                placed = True
                break
            if placed:
                break
        if not placed:
            break
    return out, shapes


def generate(seed: int, size: Tuple[int, int] = DEFAULT_SIZE, root=None,
             rules_l1=None, rules_l2=None, ase: Optional[AseFile] = None,
             templates=None) -> dict:
    rng = random.Random(int(seed))
    W, H = int(size[0]), int(size[1])
    t1 = (templates or {}).get("l1")
    t2 = (templates or {}).get("l2")
    best = None
    for attempt in range(24):
        # independent sub-rng so the seed still labels the map
        sub = random.Random(int(seed) * 1009 + attempt * 17)
        # first tries are procedural so maps are not all the same library silhouette
        use_t1 = t1 if attempt >= 6 else None
        use_t2 = t2 if attempt >= 4 else None
        l1_mask, l1_shape = make_l1_mask(sub, W, H, use_t1)
        l2_mask, l2_shapes = make_cap_masks(l1_mask, sub, use_t2)
        l2_mask &= at.fill_holes(l1_mask)
        tiles1, st1, gaps1 = at.autotile(l1_mask, rules_l1)
        if l2_mask.any():
            tiles2, st2, gaps2 = at.autotile(l2_mask, rules_l2)
        else:
            tiles2, st2, gaps2 = np.zeros((H, W), np.int32), {"red": 0}, []
        red1 = int(st1.get("red", 0))
        red2 = int(st2.get("red", 0))
        hard = (red1 > 0) or (red2 > 0) or (not l1_mask.any()) or (not l2_mask.any())
        cand = (hard, red1 + red2, int(not l2_mask.any()), l1_mask, l1_shape, l2_mask, l2_shapes, tiles1, st1, gaps1, tiles2, st2, gaps2)
        if best is None or cand[:3] < best[:3]:
            best = cand
        if not hard:
            break
    hard, _red, _empty, l1_mask, l1_shape, l2_mask, l2_shapes, tiles1, st1, gaps1, tiles2, st2, gaps2 = best
    red1 = int(st1.get("red", 0))
    red2 = int(st2.get("red", 0))
    viol1 = at.validate_runs(tiles1, rules_l1.get("run_rules") or {})
    viol2 = at.validate_runs(tiles2, rules_l2.get("run_rules") or {}) if l2_mask.any() else []
    hard = (red1 > 0) or (red2 > 0) or (not l1_mask.any()) or (not l2_mask.any())
    # score: lower is better
    score = (
        1000 * (red1 + red2)
        + 20 * len(viol1)
        + 20 * len(viol2)
        + (0 if l2_mask.any() else 200)
        - 0.02 * int(l1_mask.sum())
        - 0.05 * int(l2_mask.sum())
        - 8 * len(l2_shapes)
    )
    n_caps = 0
    if l2_mask.any():
        # 8-connected cap count
        n_caps = len(at.components(l2_mask.astype(np.int64)))
    return {
        "seed": int(seed),
        "l1": tiles1,
        "l2": tiles2,
        "l1_mask": l1_mask,
        "l2_mask": l2_mask,
        "l1_shape": l1_shape,
        "l2_shapes": l2_shapes,
        "l1_cells": int(l1_mask.sum()),
        "l2_cells": int(l2_mask.sum()),
        "l2_caps": n_caps,
        "red_l1": red1,
        "red_l2": red2,
        "red": red1 + red2,
        "run_violations": len(viol1) + len(viol2),
        "viol_l1": viol1,
        "viol_l2": viol2,
        "stats_l1": st1,
        "stats_l2": st2,
        "hard_fail": bool(hard),
        "score": round(float(score), 3),
    }


# --- render / ase -----------------------------------------------------------

def grass_bg(h: int, w: int) -> np.ndarray:
    img = np.empty((h, w, 4), np.uint8)
    img[:, :] = GRASS
    return img


def blit_tile(dst: np.ndarray, tile: np.ndarray, y: int, x: int) -> None:
    th, tw = tile.shape[:2]
    a = tile[:, :, 3:4].astype(np.float32) / 255.0
    patch = dst[y: y + th, x: x + tw]
    patch[:, :, :3] = (patch[:, :, :3].astype(np.float32) * (1 - a) + tile[:, :, :3].astype(np.float32) * a).astype(np.uint8)
    patch[:, :, 3] = 255


def render_layers(ase: AseFile, tiles1: np.ndarray, tiles2: np.ndarray,
                  scale: int = 2, mark_red: bool = True) -> Image.Image:
    ts1 = ase.tilesets[0]
    ts2 = ase.tilesets[1]
    th, tw = ts1.tile_h, ts1.tile_w
    H, W = tiles1.shape
    img = grass_bg(H * th, W * tw)
    # red = mask cell with tile 0 (failed autotile)
    for r in range(H):
        for c in range(W):
            t = int(tiles1[r, c])
            if t:
                blit_tile(img, ts1.tiles[t], r * th, c * tw)
    for r in range(H):
        for c in range(W):
            t = int(tiles2[r, c])
            if t:
                blit_tile(img, ts2.tiles[t], r * th, c * tw)
    if mark_red:
        red = (220, 32, 32, 180)
        for r in range(H):
            for c in range(W):
                # a mask cell that stayed 0 is already grass; we don't have masks here.
                pass
    if scale != 1:
        img = np.repeat(np.repeat(img, scale, 0), scale, 1)
    return Image.fromarray(img)


def render_with_red(ase: AseFile, gen: dict, scale: int = 2) -> Image.Image:
    im = render_layers(ase, gen["l1"], gen["l2"], scale=scale)
    # outline red cells on either layer (mask True, tile 0)
    if scale < 1:
        return im
    th = ase.tilesets[0].tile_h * scale
    tw = ase.tilesets[0].tile_w * scale
    d = ImageDraw.Draw(im)
    for name in ("l1", "l2"):
        mask = gen[name + "_mask"]
        tiles = gen[name]
        ys, xs = np.where(mask & (tiles == 0))
        for y, x in zip(ys.tolist(), xs.tolist()):
            x0, y0 = x * tw, y * th
            d.rectangle([x0, y0, x0 + tw - 1, y0 + th - 1], outline=(220, 32, 32, 255))
    return im


def _string(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<H", len(b)) + b


def _tileset_chunk(ts) -> bytes:
    raw = np.ascontiguousarray(ts.tiles).tobytes()
    comp = zlib.compress(raw, 9)
    flags = 2 | 4  # tiles included, tile 0 is empty
    body = struct.pack("<III", int(ts.id), flags, int(ts.tiles.shape[0]))
    body += struct.pack("<HH", int(ts.tile_w), int(ts.tile_h))
    body += struct.pack("<h", 1)  # base index
    body += b"\x00" * 14
    body += _string(ts.name or "tileset {}".format(ts.id))
    body += struct.pack("<I", len(comp)) + comp
    return struct.pack("<IH", 6 + len(body), 0x2023) + body


def _layer_chunk(name: str, tileset_id: int = 0, flags: int = 3, typ: int = 2) -> bytes:
    # WORD flags, type, child, default_w, default_h, blend; BYTE opacity; BYTE[3] reserved
    # flags: 1=visible, 2=editable. typ: 0=image, 2=tilemap.
    child, blend, opacity = 0, 0, 255
    body = struct.pack("<HHHHHHB", flags, typ, child, 0, 0, blend, opacity)
    body += b"\x00\x00\x00"
    body += _string(name)
    if typ == 2:
        body += struct.pack("<I", int(tileset_id))
    return struct.pack("<IH", 6 + len(body), 0x2004) + body


def _image_cel_chunk(layer: int, image: np.ndarray, px: int = 0, py: int = 0) -> bytes:
    h, w = image.shape[:2]
    raw = np.ascontiguousarray(image.astype(np.uint8)).tobytes()
    comp = zlib.compress(raw, 9)
    body = struct.pack("<HhhBHh", layer, int(px), int(py), 255, 2, 0)
    body += b"\x00" * 5
    body += struct.pack("<HH", w, h)
    body += comp
    return struct.pack("<IH", 6 + len(body), 0x2005) + body


def _slice_chunk(name: str, x: int, y: int, w: int, h: int) -> bytes:
    # 1 key from frame 0; no 9-patch / pivot
    body = struct.pack("<III", 1, 0, 0)
    body += _string(name)
    body += struct.pack("<IiiII", 0, int(x), int(y), int(w), int(h))
    return struct.pack("<IH", 6 + len(body), 0x2022) + body


def _cel_chunk(layer: int, ids: np.ndarray, px: int, py: int) -> bytes:
    ch, cw = ids.shape
    cells = np.ascontiguousarray(ids.astype(np.uint32))
    comp = zlib.compress(cells.tobytes(), 9)
    # cel header: layer, x, y, opacity, type=3, z
    body = struct.pack("<HhhBHh", layer, int(px), int(py), 255, 3, 0)
    # pad to offset 16 (already 2+2+2+1+2+2=11, plus 5 reserved)
    body += b"\x00" * 5
    id_mask, xf, yf, df = 0x1FFFFFFF, 0x20000000, 0x40000000, 0x80000000
    body += struct.pack("<HHH", cw, ch, 32)
    body += struct.pack("<IIII", id_mask, xf, yf, df)
    body += b"\x00" * 10
    body += comp
    return struct.pack("<IH", 6 + len(body), 0x2005) + body


def write_ase(path: Path, ase: AseFile, tiles1: np.ndarray, tiles2: np.ndarray) -> None:
    """Write a two-layer tilemap .aseprite using his embedded tilesets (no new art)."""
    ts1, ts2 = ase.tilesets[0], ase.tilesets[1]
    tw, th = ts1.tile_w, ts1.tile_h
    H, W = tiles1.shape
    width, height = W * tw, H * th
    chunks = b""
    # color profile-less; 32-bit rgba
    chunks += _tileset_chunk(ts1)
    chunks += _tileset_chunk(ts2)
    chunks += _layer_chunk("Layer 1", 0)
    chunks += _layer_chunk("Layer 2", 1)
    chunks += _cel_chunk(0, tiles1, 0, 0)
    chunks += _cel_chunk(1, tiles2, 0, 0)
    # count chunks
    nchunks = 6
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, nchunks, 100, 0, nchunks) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, width, height, 32)
    struct.pack_into("<I", header, 14, 1)  # flags: layer opacity
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(header) + frame)


# --- contact-sheet pack / split --------------------------------------------

# Layout matches the round contact sheet: 6 columns, rank order, left-to-right
# then top-to-bottom. A few empty tiles between maps, plus a short label band
# above each map (image layer only; slices cover just the map cells).
SHEET_COLS = 6
SHEET_GAP = 4
SHEET_LABEL = 3
SHEET_MARGIN = 4


def _sheet_font(size: int = 14):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Supplemental/Courier New.ttf",
    ):
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _ranked_seeds(round_dir: Path) -> List[dict]:
    scores = Path(round_dir) / "scores.json"
    if not scores.is_file():
        raise FileNotFoundError("scores.json not found in {}".format(round_dir))
    rows = json.loads(scores.read_text())
    rows = sorted(rows, key=lambda m: int(m.get("rank", 10**9)))
    if not rows:
        raise ValueError("scores.json has no maps")
    return rows


def sheet_layout(n: int, map_w: int, map_h: int, cols: int = SHEET_COLS,
                 gap: int = SHEET_GAP, label: int = SHEET_LABEL,
                 margin: int = SHEET_MARGIN):
    """Return (canvas_w, canvas_h, cells) in tiles. cells: list of dicts with row,col,x,y."""
    cols = max(1, int(cols))
    rows = (n + cols - 1) // cols
    stride_x = map_w + gap
    stride_y = label + map_h + gap
    canvas_w = margin + cols * map_w + (cols - 1) * gap + margin
    canvas_h = margin + rows * (label + map_h) + (rows - 1) * gap + margin
    cells = []
    for i in range(n):
        r, c = divmod(i, cols)
        x = margin + c * stride_x
        y = margin + r * stride_y + label
        cells.append({"i": i, "row": r, "col": c, "x": x, "y": y,
                      "label_y": y - label})
    return canvas_w, canvas_h, cells


def pack_sheet(round_dir: Path, out: Path, cols: int = SHEET_COLS,
               gap: int = SHEET_GAP) -> dict:
    """Build one editable tilemap .aseprite with every map in contact-sheet order."""
    round_dir = Path(round_dir)
    rows = _ranked_seeds(round_dir)
    srcs = []
    for m in rows:
        seed = int(m["seed"])
        p = round_dir / "seed{}.aseprite".format(seed)
        if not p.is_file():
            raise FileNotFoundError(p)
        srcs.append((m, p, read(p)))
    ase0 = srcs[0][2]
    tw, th = ase0.tilesets[0].tile_w, ase0.tilesets[0].tile_h
    map_h, map_w = srcs[0][2].cels[0].ids.shape
    # all maps in a round share one canvas / tileset
    for m, p, ase in srcs:
        if ase.tilesets[0].tiles.shape != ase0.tilesets[0].tiles.shape:
            raise ValueError("{} L1 tileset does not match the first map".format(p.name))
        if ase.tilesets[1].tiles.shape != ase0.tilesets[1].tiles.shape:
            raise ValueError("{} L2 tileset does not match the first map".format(p.name))
        mh, mw = ase.cels[0].ids.shape
        if (mh, mw) != (map_h, map_w):
            raise ValueError("{} is {}x{} tiles, expected {}x{}".format(p.name, mw, mh, map_w, map_h))
    canvas_w, canvas_h, cells = sheet_layout(len(srcs), map_w, map_h, cols, gap)
    l1 = np.zeros((canvas_h, canvas_w), np.int64)
    l2 = np.zeros((canvas_h, canvas_w), np.int64)
    for cell, (m, p, ase) in zip(cells, srcs):
        a1 = place_tilemap(ase, "Layer 1")
        a2 = place_tilemap(ase, "Layer 2")
        y, x = cell["y"], cell["x"]
        l1[y:y + map_h, x:x + map_w] = a1
        l2[y:y + map_h, x:x + map_w] = a2

    # hidden label layer (pixels, not tiles) — rank + seed in the band above each map
    labels = np.zeros((canvas_h * th, canvas_w * tw, 4), np.uint8)
    im = Image.fromarray(labels)
    d = ImageDraw.Draw(im)
    font = _sheet_font(16)
    font_s = _sheet_font(12)
    for cell, (m, p, ase) in zip(cells, srcs):
        text = "#{}  seed{}".format(m.get("rank", cell["i"] + 1), m["seed"])
        px = cell["x"] * tw + 4
        py = cell["label_y"] * th + 4
        # dark outline for readability if the layer is un-hidden over grass
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            d.text((px + dx, py + dy), text, font=font, fill=(20, 20, 20, 255))
        d.text((px, py), text, font=font, fill=(255, 230, 120, 255))
    labels = np.array(im)

    chunks = b""
    chunks += _tileset_chunk(ase0.tilesets[0])
    chunks += _tileset_chunk(ase0.tilesets[1])
    chunks += _layer_chunk("Layer 1", 0, flags=3, typ=2)
    chunks += _layer_chunk("Layer 2", 1, flags=3, typ=2)
    # hidden by default, not editable, so it does not pollute tile edits
    chunks += _layer_chunk("labels", 0, flags=0, typ=0)
    chunks += _cel_chunk(0, l1, 0, 0)
    chunks += _cel_chunk(1, l2, 0, 0)
    chunks += _image_cel_chunk(2, labels, 0, 0)
    slices = []
    for cell, (m, p, ase) in zip(cells, srcs):
        name = "seed{}".format(int(m["seed"]))
        sx, sy = cell["x"] * tw, cell["y"] * th
        sw, sh = map_w * tw, map_h * th
        chunks += _slice_chunk(name, sx, sy, sw, sh)
        slices.append({"name": name, "seed": int(m["seed"]), "rank": m.get("rank"),
                       "x": sx, "y": sy, "w": sw, "h": sh,
                       "tx": cell["x"], "ty": cell["y"]})
    nchunks = 2 + 3 + 3 + len(slices)
    width, height = canvas_w * tw, canvas_h * th
    frame = struct.pack("<IHHHHI", 16 + len(chunks), 0xF1FA, nchunks, 100, 0, nchunks) + chunks
    header = bytearray(128)
    struct.pack_into("<I", header, 0, 128 + len(frame))
    struct.pack_into("<HHHHH", header, 4, 0xA5E0, 1, width, height, 32)
    struct.pack_into("<I", header, 14, 1)  # flags: layer opacity
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(header) + frame)
    meta = {
        "file": str(out),
        "cols": cols, "gap": gap, "label_tiles": SHEET_LABEL, "margin": SHEET_MARGIN,
        "map_tiles": [map_w, map_h],
        "canvas_tiles": [canvas_w, canvas_h],
        "canvas_px": [width, height],
        "slices": slices,
        "order": [{"rank": m.get("rank"), "seed": int(m["seed"])} for m, _, _ in srcs],
    }
    out.with_suffix(".layout.json").write_text(json.dumps(meta, indent=1))
    return meta


def split_sheet(src: Path, out_dir: Path, scores: Optional[Path] = None) -> List[Path]:
    """Split an edited packed sheet back into per-seed .aseprite files via slices.

    Writes new files only (seedXXXX.aseprite under out_dir). Never overwrites
    the packed sheet or the original per-seed files in the round folder.
    """
    src = Path(src)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # refuse to write into a directory that already holds the packed file or
    # the original seedXXXX.aseprite siblings — caller should use .../fixed/
    if src.parent.resolve() == out_dir.resolve():
        raise ValueError("refuse to write split files into {}; use a subfolder such as fixed/".format(out_dir))
    ase = read(src)
    tw, th = ase.tilesets[0].tile_w, ase.tilesets[0].tile_h
    grid1 = place_tilemap(ase, "Layer 1")
    grid2 = place_tilemap(ase, "Layer 2")
    slices = [s for s in ase.slices if s.name.startswith("seed") and s.w > 0 and s.h > 0]
    if not slices:
        # fallback: rebuild the grid from scores.json + the same layout
        layout_p = src.with_suffix(".layout.json")
        if scores is None and layout_p.is_file():
            meta = json.loads(layout_p.read_text())
            slices = [Slice(s["name"], s["x"], s["y"], s["w"], s["h"]) for s in meta["slices"]]
        else:
            raise ValueError("no slices named seedXXXX in {} (and no .layout.json fallback)".format(src))
    written = []
    used_names = set()
    for sl in slices:
        name = sl.name
        # "seed4006" or "seed4006 #1"
        token = name.split()[0]
        if not token.startswith("seed"):
            continue
        if token in used_names:
            continue
        used_names.add(token)
        tx, ty = sl.x // tw, sl.y // th
        mw, mh = sl.w // tw, sl.h // th
        if mw <= 0 or mh <= 0:
            continue
        l1 = np.zeros((mh, mw), np.int64)
        l2 = np.zeros((mh, mw), np.int64)
        y0, x0 = max(0, ty), max(0, tx)
        y1, x1 = min(grid1.shape[0], ty + mh), min(grid1.shape[1], tx + mw)
        l1[: y1 - y0, : x1 - x0] = grid1[y0:y1, x0:x1]
        l2[: y1 - y0, : x1 - x0] = grid2[y0:y1, x0:x1]
        dest = out_dir / "{}.aseprite".format(token)
        if dest.exists():
            # never clobber a previous split; write a sidecar-style new name
            n = 2
            while True:
                alt = out_dir / "{}-{}.aseprite".format(token, n)
                if not alt.exists():
                    dest = alt
                    break
                n += 1
        write_ase(dest, ase, l1, l2)
        written.append(dest)
    return written


# --- evolve -----------------------------------------------------------------

COLS = [
    "rank", "seed", "score", "hard_fail", "red", "red_l1", "red_l2",
    "l1_cells", "l2_cells", "l2_caps", "run_violations", "l1_shape", "l2_shapes",
]


def _contact_sheet(items: List[dict], out: Path) -> None:
    ims = [(m, Image.open(m["png"]).convert("RGB")) for m in items if m.get("png") and Path(m["png"]).is_file()]
    if not ims:
        return
    tw = 480
    th = int(tw * ims[0][1].height / max(1, ims[0][1].width))
    sheet = Image.new("RGB", (tw * len(ims), th + 44), (30, 30, 30))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 12)
    except Exception:
        font = ImageFont.load_default()
    for i, (m, im) in enumerate(ims):
        sheet.paste(im.resize((tw, th), Image.Resampling.NEAREST), (i * tw, 44))
        d.text((i * tw + 6, 4), "#{} seed {}  score {}".format(i + 1, m["seed"], m["score"]), fill=(255, 255, 255), font=font)
        d.text(
            (i * tw + 6, 20),
            "L1 {} L2 {} caps {} red {} viol {}".format(
                m["l1_cells"], m["l2_cells"], m["l2_caps"], m["red"], m["run_violations"]
            ),
            fill=(200, 200, 200),
            font=font,
        )
    sheet.save(out)


def _row(m: dict) -> dict:
    return {
        "rank": m.get("rank"),
        "seed": m["seed"],
        "score": m["score"],
        "hard_fail": m["hard_fail"],
        "red": m["red"],
        "red_l1": m["red_l1"],
        "red_l2": m["red_l2"],
        "l1_cells": m["l1_cells"],
        "l2_cells": m["l2_cells"],
        "l2_caps": m["l2_caps"],
        "run_violations": m["run_violations"],
        "l1_shape": m["l1_shape"],
        "l2_shapes": ",".join(m["l2_shapes"]) if isinstance(m["l2_shapes"], list) else m["l2_shapes"],
    }


def evolve(root, out_dir: Path, round_n: int = 1, n: int = 30, keep: int = 3,
           width: int = DEFAULT_SIZE[0], height: int = DEFAULT_SIZE[1],
           seed0: int = 1000) -> dict:
    root = _root(root)
    out_dir = Path(out_dir)
    rdir = out_dir / "round{}".format(round_n)
    rdir.mkdir(parents=True, exist_ok=True)
    ase = at.load_ase(root)
    r1 = at.load_rules("l1", root, ase)
    r2 = at.load_rules("l2", root, ase)
    templates = {"l1": library_masks(ase, "l1"), "l2": library_masks(ase, "l2", min_cells=50)}
    gens = []
    rows = []
    for i in range(n):
        seed = int(seed0) + i
        g = generate(seed, (width, height), root, r1, r2, ase, templates)
        gens.append(g)
        rows.append({k: g[k] for k in (
            "seed", "score", "hard_fail", "red", "red_l1", "red_l2",
            "l1_cells", "l2_cells", "l2_caps", "run_violations", "l1_shape", "l2_shapes",
        )})
        print("seed {} score {} red {} viol {} l1 {} l2 {} caps {} fail {}".format(
            seed, g["score"], g["red"], g["run_violations"], g["l1_cells"],
            g["l2_cells"], g["l2_caps"], g["hard_fail"]), flush=True)
    rows.sort(key=lambda m: (m["hard_fail"], m["score"], m["red"], m["run_violations"]))
    for i, m in enumerate(rows):
        m["rank"] = i + 1
    # prefer 0-red maps for the top K
    clean = [m for m in rows if not m["hard_fail"]]
    top = clean[:keep] if len(clean) >= keep else (clean + [m for m in rows if m["hard_fail"]])[:keep]
    by_seed = {g["seed"]: g for g in gens}
    for m in top:
        g = by_seed[m["seed"]]
        ase_p = rdir / "seed{}.aseprite".format(m["seed"])
        png_p = rdir / "seed{}.png".format(m["seed"])
        write_ase(ase_p, ase, g["l1"], g["l2"])
        render_with_red(ase, g, scale=2).save(png_p)
        m["png"] = str(png_p)
        m["aseprite"] = str(ase_p)
    _contact_sheet(top, rdir / "contact_sheet.png")
    with open(rdir / "scores.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(_row(m) for m in rows)
    serial = []
    for m in rows:
        d = _row(m)
        if "png" in m:
            d["png"] = m["png"]
            d["aseprite"] = m["aseprite"]
        serial.append(d)
    (rdir / "scores.json").write_text(json.dumps(serial, indent=1))
    summary = {
        "n": n,
        "keep": keep,
        "size": [width, height],
        "zero_red": sum(1 for m in rows if m["red"] == 0),
        "no_hard_fail": sum(1 for m in rows if not m["hard_fail"]),
        "red_mean": round(float(np.mean([m["red"] for m in rows])), 2),
        "top": [m["seed"] for m in top],
        "l1_exact_keys": len(r1["exact"]),
        "l2_exact_keys": len(r2["exact"]),
        "unused_l1": r1["unused_nonempty_tiles"],
        "unused_l2": r2["unused_nonempty_tiles"],
    }
    (rdir / "summary.json").write_text(json.dumps(summary, indent=1))
    appr = rdir / "approvals.json"
    if not appr.exists():
        appr.write_text(json.dumps({
            "how": "per-layer verdicts: set l1/l2 to approve or reject. "
                   "next `mappie evolve` copies approved layers to assets/training/approved/",
            "maps": {"seed{}".format(m["seed"]): {"l1": "pending", "l2": "pending"} for m in top},
        }, indent=1))
    print("wrote {}".format(rdir), flush=True)
    return summary


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mappie")
    sub = p.add_subparsers(dest="cmd", required=True)
    pe = sub.add_parser("evolve", help="generate, score, keep top K for review")
    pe.add_argument("--out", type=Path, default=Path.home() / "Desktop" / "mappie-eval-main")
    pe.add_argument("--round", type=int, default=1)
    pe.add_argument("--n", type=int, default=30)
    pe.add_argument("--keep", type=int, default=3)
    pe.add_argument("--width", type=int, default=DEFAULT_SIZE[0])
    pe.add_argument("--height", type=int, default=DEFAULT_SIZE[1])
    pe.add_argument("--seed0", type=int, default=1000)
    pe.add_argument("--root", type=Path, default=None)
    pe.add_argument("--model", type=Path, default=None,
                    help="optional learned L1 next-tile model (.npz from main_model train); round 2+")
    pe.add_argument("--model-tau", type=float, default=None,
                    help="override the model's confidence gate")
    pe.add_argument("--contact", type=Path, default=None,
                    help="optional extra contact-sheet path (round 2+)")
    pp = sub.add_parser("parts-preview", help="label each catalog part and write previews")
    pp.add_argument("--root", type=Path, default=None)
    pp.add_argument("--out-l1", type=Path, default=Path("/workspace/mappie/main_parts_l1.png"))
    pp.add_argument("--out-l2", type=Path, default=Path("/workspace/mappie/main_parts_l2.png"))
    pl = sub.add_parser("learn", help="(re)learn autotile rules from the main tileset")
    pl.add_argument("--root", type=Path, default=None)
    pk = sub.add_parser("pack-sheet", help="pack a round of maps into one editable .aseprite grid")
    pk.add_argument("--round-dir", type=Path, required=True,
                    help="folder with seedXXXX.aseprite and scores.json")
    pk.add_argument("--out", type=Path, required=True)
    pk.add_argument("--cols", type=int, default=SHEET_COLS)
    pk.add_argument("--gap", type=int, default=SHEET_GAP)
    ps = sub.add_parser("split-sheet", help="split an edited packed sheet back into per-seed files")
    ps.add_argument("--in", dest="src", type=Path, required=True)
    ps.add_argument("--out", type=Path, required=True,
                    help="output folder for seedXXXX.aseprite (e.g. round4/fixed)")
    ps.add_argument("--scores", type=Path, default=None)
    args = p.parse_args(argv)
    if args.cmd == "parts-preview":
        from tilemap_generator import main_parts as mp
        argv = ["preview"]
        if args.root:
            argv += ["--root", str(args.root)]
        argv += ["--out-l1", str(args.out_l1), "--out-l2", str(args.out_l2)]
        return mp.main(argv)
    if args.cmd == "pack-sheet":
        meta = pack_sheet(args.round_dir, args.out, cols=args.cols, gap=args.gap)
        print("wrote {}  {} maps  canvas {}x{} px".format(
            args.out, len(meta["slices"]), meta["canvas_px"][0], meta["canvas_px"][1]))
        return 0
    if args.cmd == "split-sheet":
        written = split_sheet(args.src, args.out, scores=args.scores)
        print("wrote {} files to {}".format(len(written), args.out))
        for pth in written:
            print("  {}".format(pth))
        return 0
    if args.cmd == "learn":
        ase = at.load_ase(args.root)
        for level in ("l1", "l2"):
            rules = at.learn(level, args.root, ase)
            cov = at.coverage_report(rules, ase, level)
            print(json.dumps({k: cov[k] for k in (
                "level", "painted", "match", "agree", "red", "red_frac",
                "exact_keys", "unused_tiles", "interior_tiles",
            )}, indent=1))
            print("roles:", json.dumps(cov["roles"], indent=1))
            print("run_rules:", json.dumps(cov["run_rules"], indent=1))
        return 0
    if args.cmd == "evolve":
        if args.round >= 2:
            from tilemap_generator import main_parts as mp
            # new assembler: parts catalog + bitmask stamp. keep 28e9cf9 generate() for r1.
            kw = dict(root=args.root, out_dir=args.out, round_n=args.round, n=args.n,
                      keep=args.keep, width=args.width, height=args.height, seed0=args.seed0)
            if args.contact:
                kw["contact_copy"] = args.contact
            if args.model:
                from tilemap_generator import main_model as mmod
                kw["model"] = mmod.load_model(args.model)
                if args.model_tau is not None:
                    kw["model"]["tau"] = args.model_tau
            # default size is larger than r1 diamonds
            if args.width == DEFAULT_SIZE[0] and args.height == DEFAULT_SIZE[1]:
                kw["width"], kw["height"] = mp.DEFAULT_SIZE
            mp.evolve(**kw)
            return 0
        evolve(args.root, args.out, args.round, args.n, args.keep, args.width, args.height, args.seed0)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
