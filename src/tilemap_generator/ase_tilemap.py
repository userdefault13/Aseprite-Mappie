"""Read tilemap layers from an .aseprite file by their STORED tile indices.

A tilemap cel stores, per cell, an index into the tileset chunk embedded in the
same file (not into ``cliff_mountains.png``). Tile 0 is the empty tile and is
stored as element 0 of the tileset, so index ``i`` is ``tileset[i]`` with no
``-1`` shift. The low bits of each cell are the tile id (``id_mask``); the high
bits are x-flip / y-flip / diagonal flags and are reported, never dropped.

Slicing rendered pixels and matching them against a sheet is NOT how his
numbering is read. Use ``read`` then ``tilemap_grid``; map his tileset onto
``cliff_mountains.png`` only per *tile* (``tileset_to_sheet``), never per cell.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

CHUNK_LAYER = 0x2004
CHUNK_CEL = 0x2005
CHUNK_CEL_EXTRA = 0x2006
CHUNK_SLICE = 0x2022
CHUNK_PALETTE = 0x2019
CHUNK_TILESET = 0x2023

LAYER_IMAGE, LAYER_GROUP, LAYER_TILEMAP = 0, 1, 2
CEL_RAW, CEL_LINKED, CEL_COMPRESSED, CEL_TILEMAP = 0, 1, 2, 3


@dataclass
class Tileset:
    id: int
    tile_w: int
    tile_h: int
    tiles: np.ndarray  # (ntiles, h, w, 4) RGBA; tiles[0] is the empty tile
    name: str = ""


@dataclass
class Layer:
    index: int
    name: str
    type: int
    flags: int
    tileset_id: Optional[int] = None


@dataclass
class Cel:
    layer: int
    frame: int
    x: int
    y: int
    type: int
    ids: Optional[np.ndarray] = None    # (h, w) int64 tile ids (flag bits removed)
    flags: Optional[np.ndarray] = None  # (h, w) uint32 raw flag bits (x/y flip, diagonal)
    image: Optional[np.ndarray] = None  # (h, w, 4) for image cels


@dataclass
class Slice:
    name: str
    x: int
    y: int
    w: int
    h: int
    frame: int = 0


@dataclass
class AseFile:
    width: int
    height: int
    depth: int
    layers: List[Layer] = field(default_factory=list)
    tilesets: Dict[int, Tileset] = field(default_factory=dict)
    cels: List[Cel] = field(default_factory=list)
    slices: List[Slice] = field(default_factory=list)
    palette: Optional[np.ndarray] = None  # (256, 4) RGBA when a palette chunk is present

    def tilemap(self, name: Optional[str] = None) -> Tuple[Cel, Layer, Tileset]:
        for cel in self.cels:
            lay = self.layers[cel.layer]
            if cel.type == CEL_TILEMAP and (name is None or lay.name == name):
                return cel, lay, self.tilesets[lay.tileset_id]
        raise KeyError("no tilemap cel{}".format(" on layer {!r}".format(name) if name else ""))


def _string(b: bytes, o: int) -> Tuple[str, int]:
    n = struct.unpack_from("<H", b, o)[0]
    return b[o + 2 : o + 2 + n].decode("utf-8"), o + 2 + n


def _palette(body: bytes) -> np.ndarray:
    pal = np.zeros((256, 4), np.uint8)
    nents, first, _last = struct.unpack_from("<III", body, 0)
    p = 20
    for e in range(nents):
        flags = struct.unpack_from("<H", body, p)[0]
        p += 2
        pal[first + e] = tuple(body[p : p + 4])
        p += 4
        if flags & 1:
            _name, p = _string(body, p)
    return pal


def _tiles_from_raw(raw: bytes, ntiles: int, th: int, tw: int, pal: Optional[np.ndarray]) -> np.ndarray:
    """Expand embedded tileset pixels to (ntiles, th, tw, 4) RGBA.

    Aseprite writes the tileset in the sprite's colour depth: 32-bit RGBA,
    8-bit indexed (needs the palette), or 16-bit grayscale. Length of the
    decompressed blob is the discriminator. Desktop saves of our stamps are
    indexed, so this must not assume RGBA.
    """
    npx = ntiles * th * tw
    if len(raw) == npx * 4:
        return np.frombuffer(raw, np.uint8).copy().reshape(ntiles, th, tw, 4)
    if len(raw) == npx:
        if pal is None:
            raise ValueError("indexed tileset but the file has no palette")
        idx = np.frombuffer(raw, np.uint8).reshape(ntiles, th, tw)
        return pal[idx]
    if len(raw) == npx * 2:
        ga = np.frombuffer(raw, np.uint8).reshape(ntiles, th, tw, 2)
        tiles = np.empty((ntiles, th, tw, 4), np.uint8)
        tiles[..., 0] = ga[..., 0]
        tiles[..., 1] = ga[..., 0]
        tiles[..., 2] = ga[..., 0]
        tiles[..., 3] = ga[..., 1]
        return tiles
    raise ValueError(
        "tileset pixels ({}) do not match RGBA/indexed/grayscale for {} tiles of {}x{}".format(
            len(raw), ntiles, tw, th
        )
    )


def read(path) -> AseFile:
    data = Path(path).read_bytes()
    if struct.unpack_from("<H", data, 4)[0] != 0xA5E0:
        raise ValueError("not an .aseprite file")
    nframes, w, h, depth = struct.unpack_from("<HHHH", data, 6)
    out = AseFile(width=w, height=h, depth=depth)
    pending_tilesets: List[Tuple[int, int, int, str, bytes, int]] = []
    o = 128
    for fi in range(nframes):
        _size, magic, n_old, _dur, _res, n_new = struct.unpack_from("<IHHHHI", data, o)
        if magic != 0xF1FA:
            raise ValueError("bad frame magic")
        nchunks = n_new or n_old
        o += 16
        for _ in range(nchunks):
            csize, ctype = struct.unpack_from("<IH", data, o)
            body = data[o + 6 : o + csize]
            if ctype == CHUNK_PALETTE:
                out.palette = _palette(body)
            elif ctype == CHUNK_LAYER:
                flags, typ = struct.unpack_from("<HH", body, 0)
                name, p = _string(body, 16)
                tsid = struct.unpack_from("<I", body, p)[0] if typ == LAYER_TILEMAP else None
                out.layers.append(Layer(len(out.layers), name, typ, flags, tsid))
            elif ctype == CHUNK_TILESET:
                tsid, tflags, ntiles = struct.unpack_from("<III", body, 0)
                tw, th = struct.unpack_from("<HH", body, 12)
                name, p = _string(body, 32)
                if tflags & 1:
                    p += 8
                tiles = np.zeros((ntiles, th, tw, 4), np.uint8)
                if tflags & 2:
                    dlen = struct.unpack_from("<I", body, p)[0]
                    raw = zlib.decompress(body[p + 4 : p + 4 + dlen])
                    pending_tilesets.append((tsid, tw, th, name, raw, ntiles))
                else:
                    out.tilesets[tsid] = Tileset(tsid, tw, th, tiles, name)
            elif ctype == CHUNK_SLICE:
                nkeys, sflags, _res = struct.unpack_from("<III", body, 0)
                sname, p = _string(body, 12)
                for _k in range(nkeys):
                    frame, sx, sy, sw, sh = struct.unpack_from("<IiiII", body, p)
                    p += 20
                    if sflags & 1:  # 9-patch center
                        p += 16
                    if sflags & 2:  # pivot
                        p += 8
                    out.slices.append(Slice(sname, int(sx), int(sy), int(sw), int(sh), int(frame)))
                    # only the first key is needed for a still sheet
                    break
            elif ctype == CHUNK_CEL:
                layer, x, y, _op, ctt, _z = struct.unpack_from("<HhhBHh", body, 0)
                p = 16
                cel = Cel(layer, fi, x, y, ctt)
                if ctt == CEL_TILEMAP:
                    cw, ch, bpp = struct.unpack_from("<HHH", body, p)
                    id_mask, xf, yf, df = struct.unpack_from("<IIII", body, p + 6)
                    p += 6 + 16 + 10
                    if bpp != 32:
                        raise ValueError("only 32-bit tilemap cells are supported")
                    cells = np.frombuffer(zlib.decompress(body[p:]), np.uint32).reshape(ch, cw)
                    cel.ids = (cells & id_mask).astype(np.int64)
                    cel.flags = (cells & ~np.uint32(id_mask)).astype(np.uint32)
                elif ctt in (CEL_RAW, CEL_COMPRESSED):
                    cw, ch = struct.unpack_from("<HH", body, p)
                    px = body[p + 4 :]
                    if ctt == CEL_COMPRESSED:
                        px = zlib.decompress(px)
                    if depth == 32:
                        cel.image = np.frombuffer(px, np.uint8).reshape(ch, cw, 4).copy()
                out.cels.append(cel)
            o += csize
    # Tileset chunks can appear before the palette; expand once both are known.
    for tsid, tw, th, name, raw, ntiles in pending_tilesets:
        tiles = _tiles_from_raw(raw, ntiles, th, tw, out.palette)
        out.tilesets[tsid] = Tileset(tsid, tw, th, tiles, name)
    return out


def place_tilemap(ase: AseFile, name: Optional[str] = None) -> np.ndarray:
    """Full-canvas tile-id grid. Accounts for a cel's pixel origin (Aseprite may crop)."""
    cel, lay, ts = ase.tilemap(name)
    tw, th = ts.tile_w, ts.tile_h
    H, W = ase.height // th, ase.width // tw
    ids = np.zeros((H, W), np.int64)
    if cel.ids is None:
        return ids
    ox, oy = cel.x // tw, cel.y // th
    ch, cw = cel.ids.shape
    y0, x0 = max(0, oy), max(0, ox)
    y1, x1 = min(H, oy + ch), min(W, ox + cw)
    ids[y0:y1, x0:x1] = cel.ids[y0 - oy: y1 - oy, x0 - ox: x1 - ox]
    return ids


def tilemap_grid(ase: AseFile, name: Optional[str] = None) -> np.ndarray:
    """The stored tile indices of the tilemap cel, as an (h, w) int array. 0 = empty."""
    cel, _lay, _ts = ase.tilemap(name)
    return cel.ids.copy()


def render_tilemap(ase: AseFile, name: Optional[str] = None) -> np.ndarray:
    """RGBA render of a tilemap cel straight from the stored indices (no flips)."""
    cel, _lay, ts = ase.tilemap(name)
    if cel.flags is not None and cel.flags.any():
        raise ValueError("tilemap uses flip/rotate flags; not supported by this renderer")
    th, tw = ts.tile_h, ts.tile_w
    h, w = cel.ids.shape
    img = np.zeros((h * th, w * tw, 4), np.uint8)
    for r in range(h):
        for c in range(w):
            i = int(cel.ids[r, c])
            if i:
                img[r * th : (r + 1) * th, c * tw : (c + 1) * tw] = ts.tiles[i]
    return img


def _empty(tile: np.ndarray) -> bool:
    return int(tile[:, :, 3].max()) == 0


def tileset_to_sheet(ts: Tileset, sheet: np.ndarray, cell: int = 8) -> Dict[int, Optional[int]]:
    """Per-TILE identity map: his tileset index -> first cliff_mountains id whose
    8x8 pixels are byte-identical (all 64 pixels, after palette expansion,
    alpha included). None = not in the sheet and must be appended as a new
    ID. Never near-match / fuzzy-match. Index 0 maps to 0.

    This maps tile images, once each; it never slices the map picture.
    """
    cols = sheet.shape[1] // cell
    known: Dict[bytes, int] = {}
    for r in range(sheet.shape[0] // cell):
        for c in range(cols):
            t = sheet[r * cell : (r + 1) * cell, c * cell : (c + 1) * cell]
            if not _empty(t):
                known.setdefault(t.tobytes(), r * cols + c)
    out: Dict[int, Optional[int]] = {0: 0}
    for i in range(1, ts.tiles.shape[0]):
        t = ts.tiles[i]
        out[i] = 0 if _empty(t) else known.get(t.tobytes())
    return out
