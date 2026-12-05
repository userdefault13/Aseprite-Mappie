"""Mountain parts catalog + bitmask assembler (Julius 2026-11-30 file).

The file is a parts catalog, not example maps. Each 4-connected block of
nonempty stored tile indices is one part. Core roles were taken from the
exploded 3x3 on each layer and from exact-ID placement into his assemblies.
L2 #06 is the SW outer corner (his red box).

Alignment, from those assemblies:

L1 pitch 2. NW/NE 5x4, N edge 2x2, W/E 3x2, SW/SE 4x6, S face 2x5.
NW is 1 tile wider than SW, so a range has one more S unit than N units.
S faces sit 1 tile below the top of SW/SE. Mid W/E/fill are 2 tiles tall.
A solid rectangle is width=10+2*n_n, height=10+2*n_mid.

L2 pitch 4. NW/NE 5x3, N 4x3, W/E 5x4, SW/SE 5x9, S 4x9.
n_s == n_n. A solid rectangle is width=10+4*n_n, height=12+4*n_mid.
No standalone L2 interior fill: wide+tall caps would leave a mid gap, so
generated L2 ranges are wide-and-short (n_mid=0) or narrow-and-tall (n_n=0).
"""
from __future__ import annotations

import argparse
import csv
import base64
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from tilemap_generator.ase_tilemap import AseFile, Tileset, read
from tilemap_generator import main_autotile as at
from tilemap_generator import main_gen as mg

REF_CANDIDATES = (
    "julius_main_tileset_walkable_2026-11-30.aseprite",
    "mountain_parts_2026-11-30b.aseprite",
    "julius_main_tileset_2026-11-30.aseprite",
)
WALKABLE_L1 = (15, 16, 101)  # stored L1 ids: pathway / plateau top

# Round 9b (Julius t182u, 2026-12-04): walkable flat mountain plateau for ALL levels, stored L1
# (main tileset, tileset 0) ids.  Corners frame the plateau, 15/16 checker the interior, 101 is
# the plain flat plateau fill (single tan colour, no speckle; the third walkable swatch).
PLATEAU_TILES = {
    14: "NW corner",
    17: "NE corner",
    37: "SW corner",
    38: "SE corner",
    15: "interior checker A",
    16: "interior checker B",
    101: "interior plain fill",
}

# 4-neighbor bits: N=1 E=2 S=4 W=8
NBIT, EBIT, SBIT, WBIT = 1, 2, 4, 8
MASK_NW, MASK_NE, MASK_SW, MASK_SE = 6, 12, 3, 9   # S|E, S|W, N|E, N|W
MASK_N, MASK_E, MASK_S, MASK_W = 14, 13, 11, 7
MASK_FILL = 15
MASK_THIN_EW, MASK_THIN_NS = 10, 5

# role -> human label for previews
L1_ROLES = {
    0: "NW outer",
    1: "N edge",
    2: "NE outer",
    3: "assembly (hole)",
    4: "assembly (plus-hole)",
    5: "fill (plus sample)",
    6: "W edge",
    7: "E edge",
    8: "SW outer",
    9: "SE outer",
    10: "S face (2-pitch)",
    11: "45 SE-facing",
    12: "45 SW-facing",
    13: "N edge",
    14: "S face",
    15: "compound 45 pair",
    16: "45 SW-facing",
    17: "45 NE-facing",
    18: "compound 45 pair",
    19: "S face",
    20: "N edge",
    21: "fill strip",
    22: "W edge",
    23: "W edge",
    24: "E edge",
    25: "E edge",
    26: "45 thin",
    27: "S face",
    28: "45 thin",
    29: "45 NW-facing",
    30: "inner NW (45 cut)",
    31: "inner NE (45 cut)",
    32: "45 NE-facing",
    33: "S face",
    34: "S face",
    35: "N edge",
    36: "N edge",
    37: "45 SW jog",
    38: "S face",
    39: "45 SE jog",
    40: "E edge",
    41: "W edge",
}

L2_ROLES = {
    0: "assembly (full cap)",
    1: "NW outer",
    2: "N edge",
    3: "NE outer",
    4: "W edge",
    5: "E edge",
    6: "SW outer",          # Julius's red box
    7: "S face",
    8: "SE outer",
    9: "assembly (U)",
    10: "bent W wall",
    11: "assembly (N V-notch)",
    12: "bent E wall",
    13: "45 W stairs",
    14: "45 E stairs",
    15: "thin vertical",
    16: "S face",
    17: "thin vertical",
    18: "thin vertical",
    19: "thin vertical",
    20: "45 SW stairs",
    21: "S face",
    22: "45 SE stairs",
    23: "assembly (N peak)",
    24: "assembly (large U)",
}

ROLE_COLOR = {
    "NW outer": (80, 180, 255),
    "NE outer": (80, 180, 255),
    "SW outer": (255, 80, 80),
    "SE outer": (255, 80, 80),
    "N edge": (120, 220, 120),
    "S face": (255, 180, 60),
    "S face (2-pitch)": (255, 180, 60),
    "W edge": (200, 140, 255),
    "E edge": (200, 140, 255),
    "fill (plus sample)": (220, 200, 80),
    "fill strip": (220, 200, 80),
    "inner NW (45 cut)": (255, 120, 200),
    "inner NE (45 cut)": (255, 120, 200),
}


def _role_color(name: str) -> Tuple[int, int, int]:
    if name in ROLE_COLOR:
        return ROLE_COLOR[name]
    if name.startswith("assembly"):
        return (160, 160, 160)
    if name.startswith("45") or name.startswith("bent") or name.startswith("compound") or name.startswith("thin"):
        return (100, 200, 200)
    return (220, 220, 220)


def _font(size: int):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Supplemental/Courier New.ttf",
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if Path(p).is_file():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def ref_file(root=None) -> Path:
    root = at._root(root)
    dirs = [
        root / "assets" / "reference",
        Path("/workspace/mappie/ref"),
    ]
    # Prefer the walkable main in every known location before older catalogs.
    for name in REF_CANDIDATES:
        for d in dirs:
            p = d / name
            if p.is_file():
                return p
    raise FileNotFoundError("mountain parts .aseprite not found under {}".format(dirs[0]))


def load_catalog_ase(root=None) -> AseFile:
    return read(ref_file(root))


# ---------------------------------------------------------------------------
# segmentation
# ---------------------------------------------------------------------------

@dataclass
class Part:
    index: int
    level: str
    x: int
    y: int
    ids: np.ndarray  # (h, w), 0 = empty within bbox
    role: str
    n: int

    @property
    def w(self) -> int:
        return int(self.ids.shape[1])

    @property
    def h(self) -> int:
        return int(self.ids.shape[0])


def segment_layer(ids: np.ndarray, level: str, roles: Dict[int, str]) -> List[Part]:
    H, W = ids.shape
    seen = np.zeros((H, W), dtype=bool)
    out: List[Part] = []
    for y in range(H):
        for x in range(W):
            if ids[y, x] == 0 or seen[y, x]:
                continue
            st = [(y, x)]
            seen[y, x] = True
            cells = []
            while st:
                cy, cx = st.pop()
                cells.append((cy, cx))
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < H and 0 <= nx < W and ids[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        st.append((ny, nx))
            ys = [c[0] for c in cells]
            xs = [c[1] for c in cells]
            y0, x0, y1, x1 = min(ys), min(xs), max(ys) + 1, max(xs) + 1
            block = np.zeros((y1 - y0, x1 - x0), dtype=ids.dtype)
            for cy, cx in cells:
                block[cy - y0, cx - x0] = ids[cy, cx]
            i = len(out)
            out.append(Part(
                index=i, level=level, x=x0, y=y0, ids=block,
                role=roles.get(i, "unlabeled"), n=len(cells),
            ))
    return out


@dataclass
class Catalog:
    ase: AseFile
    l1: List[Part]
    l2: List[Part]
    l1_cel: np.ndarray
    l2_cel: np.ndarray
    l1_ox: int  # cel origin in tiles
    l1_oy: int
    l2_ox: int
    l2_oy: int
    # assembler pools (lists of id blocks)
    pools: Dict[str, Dict[str, List[np.ndarray]]] = field(default_factory=dict)
    ovr: Optional["FixOverrides"] = None
    walkable_l1: Tuple[int, int, int] = WALKABLE_L1
    walkable_l2: Tuple[int, int, int] = WALKABLE_L1
    inner_se: Optional[np.ndarray] = None  # 45° SE-facing inner (old #18)
    inner_sw: Optional[np.ndarray] = None  # 45° SW-facing inner (old #15)
    l1_patches: List[dict] = field(default_factory=list)  # learned rewrite rules (round-4 fixes)
    l1_patches_r10: List[dict] = field(default_factory=list)  # round-10 fix: replayed in a second pass, after l1_patches
    learned_pairs_r10: dict = field(default_factory=dict)  # round-10 learned L1 adjacency pairs (load only)
    oct: Optional[dict] = None  # learned chamfered-cap grammar, ids already mapped to this tileset
    learned_l2: Dict[int, int] = field(default_factory=dict)  # canonical new-tile id -> tileset id
    l2_patches: List[dict] = field(default_factory=list)  # round-6 feathering patches (L2, stored ids)
    l1_in_l2: Dict[int, int] = field(default_factory=dict)  # L1 S-face id -> pixel-exact copy id in the L2 tileset
    foot_templates: List[dict] = field(default_factory=list)  # round-7 octagon foot templates (L2, stored ids)
    bottom_row: Optional[dict] = None  # round-7 grass-free south-row rule
    bump_templates: List[dict] = field(default_factory=list)  # round-7d bump-out templates (L1+L2, stored ids)
    fixed_seeds: Dict[int, dict] = field(default_factory=dict)  # round-7d hand-fixed seeds replayed verbatim
    u_templates: Dict[str, dict] = field(default_factory=dict)  # round-8m/8p approved L2 U-mountain templates (stored ids); load only, never auto-placed
    plateau_l1: Dict[int, str] = field(default_factory=dict)  # round-9b PLATEAU_TILES (L1 ids -> role), all levels
    plateau_l2: Dict[int, Optional[int]] = field(default_factory=dict)  # L1 plateau id -> pixel-exact L2 tileset id (None if absent; nothing appended)
    diag_l2_to_l1: Optional[dict] = None  # round-9c L2->L1 diagonal elevation-change tiles (ids 272-291); load only, never auto-placed
    diag_l2_to_l1_superseded: Optional[dict] = None  # 272-291 are tileset 0 ids 110-129; ca4e525 files kept
    diag_elev_templates: Dict[str, dict] = field(default_factory=dict)  # round-9d combo A (diag elevation change)
    south_templates: Dict[str, dict] = field(default_factory=dict)  # round-9d combo B (south tiles)

    def parts(self, level: str) -> List[Part]:
        return self.l1 if level == "l1" else self.l2


def _split_h(block: np.ndarray, unit: int) -> List[np.ndarray]:
    h, w = block.shape
    if w % unit != 0:
        return [block]
    return [block[:, i: i + unit].copy() for i in range(0, w, unit)]


def _split_v(block: np.ndarray, unit: int) -> List[np.ndarray]:
    h, w = block.shape
    if h % unit != 0:
        return [block]
    return [block[i: i + unit, :].copy() for i in range(0, h, unit)]


def build_catalog(root=None) -> Catalog:
    ase = load_catalog_ase(root)
    c1, c2 = ase.cels[0], ase.cels[1]
    tw, th = ase.tilesets[0].tile_w, ase.tilesets[0].tile_h
    l1 = segment_layer(c1.ids, "l1", {})
    l2 = segment_layer(c2.ids, "l2", L2_ROLES)
    l1 = _assign_l1_roles(l1)
    cat = Catalog(
        ase=ase, l1=l1, l2=l2,
        l1_cel=c1.ids, l2_cel=c2.ids,
        l1_ox=c1.x // tw, l1_oy=c1.y // th,
        l2_ox=c2.x // tw, l2_oy=c2.y // th,
    )
    # pools of stampable atomic blocks
    def by_role(parts, *names):
        return [p.ids for p in parts if p.role in names]

    l1_n = by_role(l1, "N edge")
    l1_s = []
    for p in l1:
        if p.role == "S face" and p.w == 2 and p.h == 5:
            l1_s.append(p.ids)
        elif p.role == "S face (2-pitch)" and p.w == 4 and p.h == 5:
            l1_s.extend(_split_h(p.ids, 2))
    l1_w = by_role(l1, "W edge")
    l1_e = by_role(l1, "E edge")
    l1_fill = []
    for p in l1:
        if p.role == "fill strip" and p.h == 2:
            l1_fill.extend(_split_h(p.ids, 2))
    cat.pools = {
        "l1": {
            "NW": by_role(l1, "NW outer"),
            "NE": by_role(l1, "NE outer"),
            "SW": by_role(l1, "SW outer"),
            "SE": by_role(l1, "SE outer"),
            "N": l1_n,
            "S": l1_s,
            "W": l1_w,
            "E": l1_e,
            "FILL": l1_fill,
        },
        "l2": {
            "NW": by_role(l2, "NW outer"),
            "NE": by_role(l2, "NE outer"),
            "SW": by_role(l2, "SW outer"),
            "SE": by_role(l2, "SE outer"),
            "N": by_role(l2, "N edge"),
            "S": by_role(l2, "S face"),
            "W": by_role(l2, "W edge"),
            "E": by_role(l2, "E edge"),
            "FILL": [],  # none at pitch 4
        },
    }
    # L1 S-face A/B from the 4-wide catalog part (#10), for a stable ABAB wall
    for p_ in l1:
        if p_.role == "S face (2-pitch)" and p_.w == 4 and p_.h == 5:
            cat.pools["l1"]["S_AB"] = _split_h(p_.ids, 2)
            break
    attach_fix_overrides(cat, root)
    attach_walkable_and_inners(cat)
    attach_learned(cat)
    attach_learned_r6(cat)
    attach_l1_copies(cat)
    attach_learned_r7(cat)
    attach_learned_r7d(cat)
    attach_learned_r8_u(cat)
    attach_plateau(cat)
    attach_diag_l2_to_l1(cat)
    attach_learned_r9(cat)
    attach_learned_r10_fix(cat)
    return cat


# ---------------------------------------------------------------------------
# Julius's seed-4006 fix, turned into assembler rules + new L2 tiles
# ---------------------------------------------------------------------------

FIX_NAME = "julius_seed4006_fixed_2026-11-30.aseprite"

# Catalog L2 ids whose top/grass fringe he painted over with plateau tan
# when the cap sits inland on L1 (learned from the west N-rim of seed 4006).
L2_INLAND_N_SRC = (1, 2, 3, 4, 5, 7)


@dataclass
class FixOverrides:
    """New L2 tiles + id remaps learned from his stored indices on seed 4006."""
    replace: Dict[int, int] = field(default_factory=dict)  # catalog id -> new id
    s2: Optional[np.ndarray] = None  # (9, 2) preferred L2 S-face variant unit
    sw_tip: Optional[int] = None
    se_tip: Optional[int] = None
    new_from: Optional[Path] = None


def _fix_path(root=None) -> Optional[Path]:
    root = at._root(root)
    for pth in (
        root / "assets" / "reference" / FIX_NAME,
        Path("/workspace/mappie/ref") / FIX_NAME,
    ):
        if pth.is_file():
            return pth
    return None



def _assign_l1_roles(parts: List[Part]) -> List[Part]:
    """Keep catalog role indices stable if the walkable 101 swatch is part #00."""
    off = 0
    if parts and parts[0].n == 1 and int(parts[0].ids[0, 0]) == 101:
        parts[0].role = "walkable swatch"
        off = 1
    for i, p in enumerate(parts):
        if i < off:
            continue
        p.role = L1_ROLES.get(i - off, "unlabeled")
    return parts


def _append_tiles(cat: Catalog, ts_id: int, tiles: List[np.ndarray]) -> List[int]:
    """Append pixel-new tiles to a tileset; return the new (or existing) ids.

    Existing tiles that already match a candidate pixel-for-pixel are reused.
    His art is never modified.
    """
    if not tiles:
        return []
    ts = cat.ase.tilesets[ts_id]
    inv = {ts.tiles[i].tobytes(): i for i in range(ts.tiles.shape[0])}
    ids = []
    appended = []
    n0 = int(ts.tiles.shape[0])
    for tile in tiles:
        sig = tile.tobytes()
        if sig in inv:
            ids.append(inv[sig])
            continue
        new_id = n0 + len(appended)
        appended.append(tile.copy())
        inv[sig] = new_id
        ids.append(new_id)
    if appended:
        ext = np.concatenate([ts.tiles, np.stack(appended, axis=0)], axis=0)
        cat.ase.tilesets[ts_id] = Tileset(
            id=ts.id, tile_w=ts.tile_w, tile_h=ts.tile_h, tiles=ext, name=ts.name,
        )
    return ids


def attach_walkable_and_inners(cat: Catalog) -> None:
    """Copy L1 walkable 15/16/101 onto the L2 tileset and cache inner-corner parts.

    L2's own ids 15, 16 and 101 are different art (cliff/grass). If the L2
    tileset has no pixel-exact copy of the L1 walkable tiles, append copies.
    """
    l1_ts = cat.ase.tilesets[0].tiles
    wanted = []
    for i in WALKABLE_L1:
        if i >= l1_ts.shape[0]:
            raise RuntimeError("L1 tileset is missing walkable id {}".format(i))
        wanted.append(l1_ts[i])
    l2_ids = _append_tiles(cat, 1, wanted)
    cat.walkable_l1 = WALKABLE_L1
    cat.walkable_l2 = tuple(l2_ids)
    # old catalog #15 = SW-facing compound 45, #18 = SE-facing compound 45
    # (role indices after the optional 101 swatch offset)
    se = sw = None
    for p in cat.l1:
        if p.role != "compound 45 pair":
            continue
        ids = set(int(v) for v in p.ids.ravel() if v)
        if 90 in ids and 94 in ids:
            # left 6-col unit of the SE-facing pair
            se = p.ids[:, :6].copy() if p.w >= 6 else p.ids.copy()
        elif 87 in ids and 89 in ids:
            # right 5-col unit of the SW-facing pair
            sw = p.ids[:, -5:].copy() if p.w >= 5 else p.ids.copy()
    cat.inner_se = se
    cat.inner_sw = sw



# ---------------------------------------------------------------------------
# Round-4 hand fixes (mined by main_learn.py): L1 rewrite patches + octagon cap
# ---------------------------------------------------------------------------

LEARNED_NAME = "main_learned_r4.json"

# --- floor-contact ids (Julius, 2026-12-01): tiles that touch the ground of their level.
# L1: outer ring on grass.  L2: outer ring on the L1 plateau.  Where the two floors meet,
# the junction must be bridged by a 45 deg diagonal, never a square step.
FLOOR_L1 = frozenset({1, 2, 3, 4, 23, 28, 29, 34, 49, 60, 73, 74, 75, 76})
FLOOR_L2 = frozenset({1, 2, 3, 16, 25, 33, 34, 38, 68, 79, 23, 28, 29, 6, 7, 111, 112})
# 2026-12-02 (Julius, "yes add tiles"): L1 75/76 (S-face bottom row of the other pitch) join FLOOR_L1; L2 6/7/111/112
# (NW/NE outer counterparts of 16, S-face bottom row) and 23/28/29 (34 was already there) join FLOOR_L2.
# Formerly flagged, now used: L1 75/76 are the
# S-face bottom row of the other pitch (100% grass-below, 280 uses each); L2 111/112 are the
# S-face bottom row, 6/7 the NW outer counterparts of 16.
FLOOR_L1_FLAGGED = frozenset()   # 75/76 promoted into FLOOR_L1 on 2026-12-02
FLOOR_L2_FLAGGED = frozenset()   # 6/7/111/112 promoted into FLOOR_L2 on 2026-12-02
WALL_L2 = frozenset({25, 34, 33, 38})   # vertical W/E wall floor tiles
WING_L2 = frozenset({68, 79})           # 45 deg S-wing floor tiles (already diagonal)
RIM_L2 = frozenset({1, 2, 3, 16})       # N rim floor tiles


def attach_learned(cat: Catalog) -> None:
    """Load the mined fixes; append his new L2 tiles pixel-exact (never edited)."""
    path = Path(__file__).with_name(LEARNED_NAME)
    if not path.exists():
        return
    d = json.loads(path.read_text())
    shp = cat.ase.tilesets[1].tiles.shape[1:]
    tiles = [np.frombuffer(base64.b64decode(t["rgba_b64"]), np.uint8).reshape(shp).copy()
             for t in d.get("new_tiles", [])]
    ids = _append_tiles(cat, 1, tiles)
    cat.learned_l2 = {int(t["id"]): int(i) for t, i in zip(d.get("new_tiles", []), ids)}

    def m(v: int) -> int:
        return cat.learned_l2.get(int(v), int(v)) if v else 0

    patches = []
    for q in d.get("l1_patches", []):
        fx = np.array(q["fixed"], dtype=np.int64)
        patches.append(dict(id=q["id"], ctx=np.array(q["ctx"], dtype=np.int64),
                            fixed=fx, chg=fx >= 0, n=int((fx >= 0).sum())))
    patches.sort(key=lambda q: (-q["n"], q["id"]))
    cat.l1_patches = patches
    og = d.get("oct")
    if og:
        rows = []
        for r in og["rows"]:
            rows.append(dict(l_off=r["l_off"], left=[m(v) for v in r["left"]],
                             pair=[m(v) for v in r["pair"]],
                             r_off=r["r_off"], right=[m(v) for v in r["right"]], end=m(r["end"])))
        cat.oct = dict(rows=rows)


def apply_l1_patches(l1: np.ndarray, patches: List[dict], trio: Tuple[int, int, int]) -> int:
    """Replay his L1 fixes: wherever the generated ids (walkable-normalised, 1-tile ring)
    equal what he fixed, copy his ids into the cells he changed. Walkable ids keep the
    3-wide phase. No part is invented; every id is one he placed."""
    from numpy.lib.stride_tricks import sliding_window_view
    if not patches:
        return 0
    norm = l1.copy()
    norm[np.isin(norm, WALKABLE_L1)] = WALKABLE_L1[0]
    H, W = l1.shape
    used = np.zeros((H, W), dtype=bool)
    n = 0
    for q in patches:
        h, w = q["ctx"].shape
        if h > H or w > W:
            continue
        win = sliding_window_view(norm, (h, w))
        hit = (win == q["ctx"]).all(axis=(2, 3))
        for y, x in zip(*np.where(hit)):
            y, x = int(y), int(x)
            if used[y:y + h, x:x + w].any():
                continue
            for dy, dx in zip(*np.where(q["chg"])):
                v = int(q["fixed"][dy, dx])
                l1[y + dy, x + dx] = walkable_at(y + dy, x + dx, trio) if v in WALKABLE_L1 else v
            used[y:y + h, x:x + w] = True
            n += 1
    return n


LEARNED_R6_NAME = "main_learned_r6.json"


def attach_learned_r6(cat: Catalog) -> None:
    """Round-6 feathering (seed 6018): append his 29 new L2 tiles pixel-exact, load the L2 patches.

    Ids >= 2000 in the json are indices into its own new_tiles list (r4 uses 1000+)."""
    path = Path(__file__).with_name(LEARNED_R6_NAME)
    if not path.exists():
        return
    d = json.loads(path.read_text())
    shp = cat.ase.tilesets[1].tiles.shape[1:]
    tiles = [np.frombuffer(base64.b64decode(t["rgba_b64"]), np.uint8).reshape(shp).copy()
             for t in d.get("new_tiles", [])]
    ids = _append_tiles(cat, 1, tiles)
    for t, i in zip(d.get("new_tiles", []), ids):
        cat.learned_l2[int(t["id"])] = int(i)

    def m(v: int) -> int:
        return cat.learned_l2.get(int(v), int(v)) if v >= 2000 else int(v)

    patches = []
    for q in d.get("l2_patches", []):
        fx = np.array([[m(v) if v >= 0 else -1 for v in row] for row in q["fixed"]], dtype=np.int64)
        patches.append(dict(id=q["id"], ctx=np.array(q["ctx"], dtype=np.int64), fixed=fx,
                            chg=fx >= 0, n=int((fx >= 0).sum())))
    patches.sort(key=lambda q: (-q["n"], q["id"]))
    cat.l2_patches = patches


# ---------------------------------------------------------------------------
# Round 7: two-band L2 walls + feathering the wall foot with L1 art (Julius, 2026-12-01)
# ---------------------------------------------------------------------------
# An L2 cap is a two-band stack standing on the L1 plateau.  Bands, from his marks on seed 7002:
#   W wall  : bottom band (outer, dark vertical wall, marked 5) = ids 25 26 27 34 (+68 at the foot);
#             top band (inner diagonal wall, marked 4)         = ids 35 39 41 136 138 (+42 46 47 52 53)
#   S face  : top band (marked 2)    = octagon rows 6-9  (ids 43 44 91 92 94 95 97 98)
#             bottom band (marked 3) = octagon rows 10-14 (ids 101 100 104 105 108 109 97 98 111 112)
#   E wall  : bottom band = 186 188 214 215 (+84 77 79 at the foot); top band = 185 187 30 31 45 40 48-51 54-57
# Where the whole stack stands on the L1 floor the bottom band meets L1's own S-face bands.
L2_BANDS = {
    "W_bottom": frozenset({25, 26, 27, 34, 68}),
    "W_top": frozenset({35, 39, 41, 42, 46, 47, 52, 53, 136, 138}),
    "E_bottom": frozenset({186, 188, 214, 215, 84, 77, 79}),
    "E_top": frozenset({185, 187, 30, 31, 45, 40, 48, 49, 50, 51, 54, 55, 56, 57}),
}
OCT_S_TOP_ROWS = (6, 7, 8, 9)            # rows of the learned octagon grammar (cat.oct["rows"])
OCT_S_BOTTOM_ROWS = (10, 11, 12, 13, 14)
# L1 straight S-face band ids (rows of the 5-row wave face); corners are not copied
L1_SFACE_STRAIGHT = (44, 45, 53, 54, 55, 56, 63, 64, 65, 66, 69, 70, 71, 72, 73, 74, 75, 76)
TOP_BAND_IDS = L2_BANDS["W_top"] | L2_BANDS["E_top"]


def attach_l1_copies(cat: Catalog) -> None:
    """Append pixel-exact copies of the L1 straight S-face tiles to the L2 tileset (L1 itself untouched)."""
    l1t = cat.ase.tilesets[0].tiles
    ids = _append_tiles(cat, 1, [l1t[i].copy() for i in L1_SFACE_STRAIGHT])
    cat.l1_in_l2 = {int(i): int(j) for i, j in zip(L1_SFACE_STRAIGHT, ids)}


def l2_band_stats(l2: np.ndarray) -> Dict[str, int]:
    """Cell counts per wall band (id based) for reporting."""
    out = {}
    for k, v in L2_BANDS.items():
        out[k] = int(np.isin(l2, list(v)).sum())
    return out


def feather_l2_feet_with_l1(l1: np.ndarray, l2: np.ndarray, cat: Catalog,
                            frozen: Optional[np.ndarray] = None) -> dict:
    """Where an L2 wall's foot comes down on the L1 south face, paint L1 art on layer 2.

    A foot cell is the W/E-most cell of an L2 run whose L1 tile underneath is a straight S-face band
    tile and whose outward neighbour is an exposed L1 S-face band tile (no L2).  The cell is replaced
    by the L2-tileset copy of the L1 id under it, so the L1 wave bands run into the 45 deg wall instead
    of being cut by the wall's bottom-band edge.  Top-band cells, walkable cells and cells replayed by a
    learned patch (`frozen`) are never touched.  L1 is not modified."""
    H, W = l2.shape
    sface = set(L1_SFACE_STRAIGHT)
    rng_l1 = set(range(44, 77))
    walk = set(cat.walkable_l2)
    done, unresolved = [], []
    for y in range(H):
        xs = np.where(l2[y] != 0)[0]
        if xs.size == 0:
            continue
        # run extremes
        starts = [int(x) for x in xs if x == 0 or l2[y, x - 1] == 0]
        ends = [int(x) for x in xs if x == W - 1 or l2[y, x + 1] == 0]
        for side, x, nx in [("W", x_, x_ - 1) for x_ in starts] + [("E", x_, x_ + 1) for x_ in ends]:
            if not (0 <= nx < W):
                continue
            v = int(l2[y, x])
            u = int(l1[y, x])
            if u not in rng_l1 or l2[y, nx] != 0 or int(l1[y, nx]) not in rng_l1:
                continue                      # not a foot on the S face
            if v in walk or v in TOP_BAND_IDS or (frozen is not None and frozen[y, x]):
                continue
            if u in sface and int(l1[y, nx]) in sface and u in cat.l1_in_l2:
                done.append((y, x, side, v, u))
            else:
                unresolved.append((y, x, side, v, u))
    for y, x, side, v, u in done:
        l2[y, x] = cat.l1_in_l2[u]
    # group into feet (8-connected, same side)
    cells = {(y, x) for y, x, *_ in done}
    seen, feet = set(), 0
    for c in sorted(cells):
        if c in seen:
            continue
        feet += 1
        st = [c]
        seen.add(c)
        while st:
            cy, cx = st.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    n = (cy + dy, cx + dx)
                    if n in cells and n not in seen:
                        seen.add(n)
                        st.append(n)
    return dict(feet=feet, cells=len(done), W=sum(1 for d in done if d[2] == "W"),
                E=sum(1 for d in done if d[2] == "E"), unresolved=len(unresolved),
                unresolved_cells=[(y, x, side, v, u) for y, x, side, v, u in unresolved],
                done=[(y, x, side, v, u) for y, x, side, v, u in done])


# ---------------------------------------------------------------------------
# Round 7c: Julius's hand fix of the octagon wall feet (seed 7002), learned as cap-anchored templates
# ---------------------------------------------------------------------------
LEARNED_R7_NAME = "main_learned_r7.json"
# Seeds whose complete round-6 hand fix is stored as patches: the round-7 foot templates leave them verbatim
# (the new octagon rule would otherwise re-edit cap A's E shoulder, 46 cells, and 6018 would stop reproducing).
R6_HAND_FIXED_SEEDS = frozenset({6018})


def attach_learned_r7(cat: Catalog) -> None:
    """Append his 2 edited L2 tiles pixel-exact (json ids >= 3000) and load the foot templates."""
    path = Path(__file__).with_name(LEARNED_R7_NAME)
    if not path.exists():
        return
    d = json.loads(path.read_text())
    shp = cat.ase.tilesets[1].tiles.shape[1:]
    tiles = [np.frombuffer(base64.b64decode(t["rgba_b64"]), np.uint8).reshape(shp).copy()
             for t in d.get("new_tiles", [])]
    ids = _append_tiles(cat, 1, tiles)
    mp_ = {int(t["id"]): int(i) for t, i in zip(d.get("new_tiles", []), ids)}

    def m(v: int) -> int:
        return mp_.get(int(v), int(v)) if v >= 3000 else int(v)

    cat.foot_templates = []
    for q in d.get("foot_templates", []):
        fx = np.array([[m(v) if v >= 0 else -1 for v in row] for row in q["fixed"]], dtype=np.int64)
        cat.foot_templates.append(dict(
            id=q["id"], side=q["side"], y_off=int(q["y_off"]), x_off=int(q["x_off"]),
            ctx_l2=np.array(q["ctx_l2"], dtype=np.int64), ctx_l1=np.array(q["ctx_l1"], dtype=np.int64),
            fixed=fx, chg=fx >= 0, n=int((fx >= 0).sum())))
    br = d.get("bottom_row")
    if br:
        cat.bottom_row = dict(oct_row=int(br["oct_row"]), min_n_n=int(br["min_n_n"]),
                              map={int(k): m(v) for k, v in br["map"].items()})


def apply_foot_templates(l1: np.ndarray, l2: np.ndarray, cat: Catalog,
                         octs: List[Tuple[int, int, int]],
                         touched: Optional[np.ndarray] = None) -> dict:
    """Replay his foot fix on every octagon cap whose foot matches (stored ids, no pixels).

    How he fixed it (seed 7002): the outer dark wall stub that sticks out over the plateau above the
    foot is deleted, and the cells where the wall comes down on the L1 south face are rebuilt as a
    45 deg wedge of band-textured tiles so the L1 wave bands run into the wedge.  The south row of a
    wide cap swaps to grass-free bottoms.  Templates are anchored to the cap (W: left edge, E: right
    edge, rows from the cap top), and only fire where the generated L2 (walkable-normalised, one ring
    around the changed cells) and the L1 under the changed cells equal what he edited (cells he replaced only need to hold some L2 tile).  Octagons only:
    peak caps (rect stamps) are never touched.  All templates match against the pre-pass state, i.e. on top of the r6 patches (they were learned there)."""
    rep = dict(feet=0, cells=0, W=0, E=0, unresolved=0, unresolved_cells=[], done=[], bottom=0)
    if not cat.foot_templates:
        return rep
    walk2, walk1 = cat.walkable_l2, cat.walkable_l1
    n2 = l2.copy(); n2[np.isin(n2, walk2)] = walk2[0]
    n1 = l1.copy(); n1[np.isin(n1, walk1)] = walk1[0]
    H, Wd = l2.shape
    used = np.zeros((H, Wd), dtype=bool)
    hits = []
    for (x0, y0, wtot) in octs:
        for q in cat.foot_templates:
            ax = x0 if q["side"] == "W" else x0 + wtot - 1
            by, bx = y0 + q["y_off"], ax + q["x_off"]
            h, w = q["ctx_l2"].shape
            if by < 0 or bx < 0 or by + h > H or bx + w > Wd:
                continue
            c2 = q["ctx_l2"]; w2 = n2[by:by + h, bx:bx + w]
            any_ = c2 == -3
            k2 = (c2 >= 0)
            if not ((w2[k2] == c2[k2]).all() and (w2[any_] != 0).all()):
                continue
            c1 = q["ctx_l1"]; w1 = n1[by:by + h, bx:bx + w]
            pin = (c1 >= 0) & (c1 < 1000); pres = c1 >= 1000
            if not (w1[pin] == c1[pin]).all():
                continue
            if not ((w1[pres] != 0) == ((c1[pres] - 1000) != 0)).all():
                continue
            hits.append((q, by, bx, (x0, y0, wtot)))
    for q, by, bx, cap in hits:
        h, w = q["chg"].shape
        ys, xs = np.where(q["chg"])
        if used[by + ys, bx + xs].any():
            continue
        l2[by + ys, bx + xs] = q["fixed"][ys, xs]
        used[by + ys, bx + xs] = True
        rep["feet"] += 1
        rep["cells"] += int(len(ys))
        rep[q["side"]] += 1
        rep["done"].append((q["id"], cap[0], cap[1]))
    br = cat.bottom_row
    if br:
        for (x0, y0, wtot) in octs:
            if (wtot - 10) // 4 < br["min_n_n"]:
                continue
            y = y0 + br["oct_row"]
            if y >= H:
                continue
            for x in range(x0, min(Wd, x0 + wtot)):
                v = int(l2[y, x])
                if v in br["map"] and not used[y, x]:
                    l2[y, x] = br["map"][v]
                    used[y, x] = True
                    rep["bottom"] += 1
                    rep["cells"] += 1
    if touched is not None:
        touched |= used
    return rep


# ---------------------------------------------------------------------------
# Round 7d: bump-outs where an L2 mountain sits on the L1 plateau (Julius, 2026-12-02)
# ---------------------------------------------------------------------------
LEARNED_R7D_NAME = "main_learned_r7d.json"
BUMP_MIN_CELLS = 3


def attach_learned_r7d(cat: Catalog) -> None:
    """Append his new tiles pixel-exact (json ids 4000+ = new L1 tiles, 5000+ = new L2 tiles), load the
    cap-anchored bump-out templates and the per-seed verbatim fixes."""
    path = Path(__file__).with_name(LEARNED_R7D_NAME)
    if not path.exists():
        return
    d = json.loads(path.read_text())
    idmap: Dict[int, int] = {}
    for lv in (1, 2):
        ts = cat.ase.tilesets[lv - 1]
        shp = ts.tiles.shape[1:]
        nts = [t for t in d.get("new_tiles", []) if int(t["level"]) == lv]
        tiles = [np.frombuffer(base64.b64decode(t["rgba_b64"]), np.uint8).reshape(shp).copy() for t in nts]
        for t, i in zip(nts, _append_tiles(cat, lv - 1, tiles)):
            idmap[int(t["id"])] = int(i)

    def m(v: int) -> int:
        return idmap.get(int(v), int(v)) if v >= 4000 else int(v)

    cat.bump_templates = []
    for q in d.get("bump_templates", []):
        f2 = np.array([[m(v) if v >= 0 else -1 for v in row] for row in q["fixed_l2"]], dtype=np.int64)
        f1 = np.array([[m(v) if v >= 0 else -1 for v in row] for row in q["fixed_l1"]], dtype=np.int64)
        if int((f2 >= 0).sum() + (f1 >= 0).sum()) < BUMP_MIN_CELLS:
            continue
        cat.bump_templates.append(dict(
            id=q["id"], kind=q["kind"], side=q["side"], y_off=int(q["y_off"]), x_off=int(q["x_off"]),
            group=q["id"].split("_", 2)[2], ctx_l2=np.array(q["ctx_l2"], dtype=np.int64), ctx_l1=np.array(q["ctx_l1"], dtype=np.int64),
            fixed_l2=f2, fixed_l1=f1))
    cat.fixed_seeds = {int(k): dict(l1=[(y, x, m(v)) for y, x, v in e["l1"]], l2=[(y, x, m(v)) for y, x, v in e["l2"]])
                       for k, e in d.get("fixed_seeds", {}).items()}


# Round 8p: 9 approved U templates (W/N/S/E, both variations each; superset of the 8m and 8o files).
LEARNED_R8_U_NAME = "main_learned_r8_u_east.json"


def attach_learned_r8_u(cat: Catalog) -> None:
    """Load Julius's approved level-2 U-mountain maps (2026-12-04) as stored-id templates in cat.u_templates.
    Load only: nothing in generate() places them.  Horizontal mirror is valid; no rotation, no vertical mirror."""
    path = Path(__file__).with_name(LEARNED_R8_U_NAME)
    if not path.exists():
        return
    d = json.loads(path.read_text())
    if d.get("auto_placement", False):
        raise ValueError(f"{LEARNED_R8_U_NAME}: auto_placement must stay false (U templates are load-only)")
    cat.u_templates = {
        t["name"]: dict(t, ids=np.array(t["ids"], dtype=np.int64))
        for t in d.get("u_templates", [])
    }


def attach_plateau(cat: Catalog) -> None:
    """Expose PLATEAU_TILES on the catalog (load only; topography fills level cells with these later).
    plateau_l2 maps each L1 id to a pixel-exact copy already in the L2 tileset; never appends tiles."""
    cat.plateau_l1 = dict(PLATEAU_TILES)
    l1_ts = cat.ase.tilesets[0].tiles
    l2_ts = cat.ase.tilesets[1].tiles
    out: Dict[int, Optional[int]] = {}
    for i in PLATEAU_TILES:
        hit = None
        if i < l1_ts.shape[0]:
            eq = np.nonzero((l2_ts == l1_ts[i]).reshape(l2_ts.shape[0], -1).all(1))[0]
            hit = int(eq[0]) if len(eq) else None
        out[i] = hit
    cat.plateau_l2 = out


DIAG_L2_TO_L1_NAME = "diag_l2_to_l1.json"
DIAG_L2_TO_L1_STRIP = "diag_l2_to_l1_tiles.png"


def attach_diag_l2_to_l1(cat: Catalog) -> None:
    """Load the 20-tile L2-to-L1 diagonal elevation-change set (Julius t183u).

    Ids 272-291 are defined relative to seed7002 tileset 1 (272 tiles + these appended).
    Load only: nothing is appended to the live L2 tileset and generate() does not place them.
    Use only where L2 meets L1 along a diagonal. auto_placement stays false.
    """
    path = Path(__file__).with_name(DIAG_L2_TO_L1_NAME)
    if not path.exists():
        cat.diag_l2_to_l1 = None
        return
    d = json.loads(path.read_text())
    if d.get("auto_placement", False):
        raise ValueError(f"{DIAG_L2_TO_L1_NAME}: auto_placement must stay false (diag L2->L1 is load-only)")
    strip = Path(__file__).with_name(d.get("strip", DIAG_L2_TO_L1_STRIP))
    tiles = None
    if strip.exists():
        from PIL import Image
        im = np.array(Image.open(strip).convert("RGBA"))
        assert im.shape == (8, 160, 4), im.shape
        tiles = {272 + i: im[:, i * 8:(i + 1) * 8].copy() for i in range(20)}
    cat.diag_l2_to_l1 = dict(
        d,
        tiles_rgba=tiles,
        auto_placement=False,
        pairs=set(tuple(p) for p in d.get("pairs", [])),
    )


LEARNED_R9_DIAG_ELEV = "main_learned_r9_diag_elev.json"
LEARNED_R9_SOUTH = "main_learned_r9_south.json"
DIAG_L2_TO_L1_SUPERSEDED = "diag_l2_to_l1_superseded.json"


def _load_template_file(name: str) -> dict:
    path = Path(__file__).with_name(name)
    if not path.exists():
        return {}
    d = json.loads(path.read_text())
    if d.get("auto_placement", False):
        raise ValueError(f"{name}: auto_placement must stay false (load-only)")
    out = {}
    for t in d.get("templates", []):
        out[t["name"]] = dict(t, ids=np.array(t["ids"], dtype=np.int64), auto_placement=False)
    return out


def attach_learned_r9(cat: Catalog) -> None:
    """Load combo A (diag L2-to-L1 elevation change) and combo B (south tiles). Load only.

    Also mark Catalog.diag_l2_to_l1 as superseded: the 20 tiles stored as 272-291 are
    tileset 0 ids 110-129. The ca4e525 json/png are not rewritten.
    """
    cat.diag_elev_templates = _load_template_file(LEARNED_R9_DIAG_ELEV)
    cat.south_templates = _load_template_file(LEARNED_R9_SOUTH)
    path = Path(__file__).with_name(DIAG_L2_TO_L1_SUPERSEDED)
    if path.exists():
        cat.diag_l2_to_l1_superseded = json.loads(path.read_text())
        if cat.diag_l2_to_l1 is not None:
            cat.diag_l2_to_l1 = dict(cat.diag_l2_to_l1, superseded=True,
                                     superseded_by=DIAG_L2_TO_L1_SUPERSEDED)

LEARNED_R10_FIX = "main_learned_r10_fix.json"


def attach_learned_r10_fix(cat: Catalog) -> None:
    """Round 10: Julius's hand fix of the r10 700x700 range map (south bay with a straight back wall).

    Load only (auto_placement must be false). The patch context is the state *after* the round-4
    patches, so it is replayed in its own pass (apply_l1_patches on cat.l1_patches_r10)."""
    path = Path(__file__).with_name(LEARNED_R10_FIX)
    if not path.exists():
        return
    d = json.loads(path.read_text())
    if d.get("auto_placement"):
        raise ValueError("main_learned_r10_fix.json: auto_placement must be false (load only)")
    patches = []
    for q in d.get("l1_patches", []):
        fx = np.array(q["fixed"], dtype=np.int64)
        patches.append(dict(id=q["id"], ctx=np.array(q["ctx"], dtype=np.int64),
                            fixed=fx, chg=fx >= 0, n=int((fx >= 0).sum())))
    patches.sort(key=lambda q: (-q["n"], q["id"]))
    cat.l1_patches_r10 = patches
    lp = d.get("learned_pairs", {})
    cat.learned_pairs_r10 = dict(l1={tuple(p) for p in lp.get("pairs", [])})



def apply_bump_templates(l1: np.ndarray, l2: np.ndarray, cat: Catalog,
                         octs: List[Tuple[int, int, int]], rects: List[Tuple[int, int, int]],
                         seed: int) -> dict:
    """Replay his bump-out fix wherever an L2 mountain (octagon or peak/rect cap) matches what he fixed.

    Templates are anchored to the cap: octagons by the left (W) or right (E) edge and the cap top row, rect
    peaks by their left edge and south-face row.  A template fires when the generated L2 around the cells he
    changed (walkable-normalised; replaced cells only need to hold some L2 tile) and the L1 under them match
    what he edited; then his ids are copied onto L2 (and L1 where he changed L1 geometry).  Everything matches
    against the pre-pass state, after the r6/r7 passes.  Seeds he reviewed by hand skip the templates and replay verbatim."""
    rep = dict(templates=0, cells=0, done=[], verbatim=0)
    if not (cat.bump_templates or cat.fixed_seeds):
        return rep
    walk2, walk1 = cat.walkable_l2, cat.walkable_l1
    n2 = l2.copy(); n2[np.isin(n2, walk2)] = walk2[0]
    n1 = l1.copy(); n1[np.isin(n1, walk1)] = walk1[0]
    H, Wd = l2.shape
    used = np.zeros((H, Wd), dtype=bool)
    hits = []
    caps = [] if int(seed) in cat.fixed_seeds else [("oct", x0, y0, wtot) for (x0, y0, wtot) in octs] + [("rect", x0, ys, wtot) for (x0, ys, wtot) in rects]
    # seeds he fixed (or reviewed and left alone) replay verbatim only; templates are for every other seed
    for kind, x0, y0, wtot in caps:
        for q in cat.bump_templates:
            if q["kind"] != kind:
                continue
            ax = x0 + wtot - 1 if q["side"] == "E" else x0
            by, bx = y0 + q["y_off"], ax + q["x_off"]
            h, w = q["ctx_l2"].shape
            if by < 0 or bx < 0 or by + h > H or bx + w > Wd:
                continue
            c2 = q["ctx_l2"]; w2 = n2[by:by + h, bx:bx + w]
            any_ = c2 == -3; k2 = c2 >= 0
            if not ((w2[k2] == c2[k2]).all() and (w2[any_] != 0).all()):
                continue
            c1 = q["ctx_l1"]; w1 = n1[by:by + h, bx:bx + w]
            pin = (c1 >= 0) & (c1 < 1000); pres = c1 >= 1000
            if not (w1[pin] == c1[pin]).all():
                continue
            if not ((w1[pres] != 0) == ((c1[pres] - 1000) != 0)).all():
                continue
            hits.append((q, by, bx, (kind, x0, y0)))
    # both halves of a cap (W + E) fire together or not at all: a half-rebuilt cap would not match what he drew
    need = Counter(q["group"] for q in cat.bump_templates)
    got = Counter((q["group"], cap) for q, _by, _bx, cap in hits)
    hits = [h for h in hits if got[(h[0]["group"], h[3])] == need[h[0]["group"]]]
    for q, by, bx, cap in hits:
        y2, x2 = np.where(q["fixed_l2"] >= 0)
        y1, x1 = np.where(q["fixed_l1"] >= 0)
        cells = [(by + a, bx + b) for a, b in zip(y2, x2)] + [(by + a, bx + b) for a, b in zip(y1, x1)]
        if any(used[c] for c in cells):
            continue
        l2[by + y2, bx + x2] = q["fixed_l2"][y2, x2]
        l1[by + y1, bx + x1] = q["fixed_l1"][y1, x1]
        for c in cells:
            used[c] = True
        rep["templates"] += 1
        rep["cells"] += len(cells)
        rep["done"].append((q["id"],) + cap)
    fx = cat.fixed_seeds.get(int(seed))
    if fx:
        for y, x, v in fx["l2"]:
            if l2[y, x] != v:
                l2[y, x] = v
                rep["verbatim"] += 1
        for y, x, v in fx["l1"]:
            if l1[y, x] != v:
                l1[y, x] = v
                rep["verbatim"] += 1
    return rep


# ---------------------------------------------------------------------------
# Round 7f: south-face rule.  Where an L2 cap's foot meets the L1 floor along a south face, reuse his
# own 45 deg fixes (7002 wedge feet, 7005 diagonal band runs, 7003/7004 V tip, 7000/7001 feet) on every
# cap they have not already fired on, with the template slid a few tiles along the plateau edge.
# ---------------------------------------------------------------------------
SOUTH_MAX_SHIFT = 8


def _south_groups(cat: Catalog) -> List[dict]:
    """His stored south fixes as all-or-nothing groups: bump groups (W+E halves of one cap, or a peak) and
    the 7002 foot fixes (W wedge; E shoulder + E foot)."""
    out = []
    by: Dict[str, List[dict]] = {}
    for q in cat.bump_templates:
        by.setdefault("bump:" + q["group"] + ":" + q["kind"], []).append(dict(q, src="bump", cell_kind=q["kind"]))
    for k, v in by.items():
        out.append(dict(id=k, kind=v[0]["cell_kind"], templates=v))
    fw = [dict(q, src="foot", kind="oct") for q in cat.foot_templates if q["side"] == "W"]
    fe = [dict(q, src="foot", kind="oct") for q in cat.foot_templates if q["side"] == "E"]
    for nm, v in (("foot:W", fw), ("foot:E", fe)):
        if v:
            out.append(dict(id=nm, kind="oct", templates=v))
    return out


def _tmpl_fixed(q: dict) -> Tuple[np.ndarray, np.ndarray]:
    """(fixed_l2, fixed_l1), -1 where he did not touch the cell, for bump and foot templates alike."""
    if q["src"] == "bump":
        return q["fixed_l2"], q["fixed_l1"]
    return q["fixed"], np.full(q["fixed"].shape, -1, dtype=np.int64)


def _tmpl_match(q: dict, n1: np.ndarray, n2: np.ndarray, by: int, bx: int) -> bool:
    H, Wd = n2.shape
    h, w = q["ctx_l2"].shape
    if by < 0 or bx < 0 or by + h > H or bx + w > Wd:
        return False
    c2 = q["ctx_l2"]; w2 = n2[by:by + h, bx:bx + w]
    any_ = c2 == -3; k2 = c2 >= 0
    if not ((w2[k2] == c2[k2]).all() and (w2[any_] != 0).all()):
        return False
    c1 = q["ctx_l1"]; w1 = n1[by:by + h, bx:bx + w]
    pin = (c1 >= 0) & (c1 < 1000); pres = c1 >= 1000
    if not (w1[pin] == c1[pin]).all():
        return False
    return bool(((w1[pres] != 0) == ((c1[pres] - 1000) != 0)).all())


def apply_south_templates(l1: np.ndarray, l2: np.ndarray, cat: Catalog,
                          octs: List[Tuple[int, int, int]], rects: List[Tuple[int, int, int]],
                          prior: Optional[List[Tuple[int, int]]] = None, max_shift: int = SOUTH_MAX_SHIFT) -> dict:
    """South-face connector.  For every cap that none of his exact templates fired on, try each stored south
    fix (all halves of a group must match) slid by up to max_shift tiles in y and x from the cap anchor,
    smallest slide first.  The match is the same exact id/presence test the cap-anchored templates use, so it
    only fires on geometry he has already fixed; then his ids are copied (L2, and L1 where he changed it).
    Hand-fixed seeds never get here (they replay verbatim)."""
    rep = dict(templates=0, cells=0, done=[], caps=0)
    groups = _south_groups(cat)
    if not groups:
        return rep
    walk2, walk1 = cat.walkable_l2, cat.walkable_l1
    n2 = l2.copy(); n2[np.isin(n2, walk2)] = walk2[0]
    n1 = l1.copy(); n1[np.isin(n1, walk1)] = walk1[0]
    H, Wd = l2.shape
    used = np.zeros((H, Wd), dtype=bool)
    fired = {(int(a), int(b)) for a, b in (prior or [])}
    caps = [("oct", x0, y0, wtot) for (x0, y0, wtot) in octs] + [("rect", x0, ys, wtot) for (x0, ys, wtot) in rects]
    shifts = sorted(((dy, dx) for dy in range(-max_shift, max_shift + 1) for dx in range(-max_shift, max_shift + 1)),
                    key=lambda t: (abs(t[0]) + abs(t[1]), abs(t[0]), t[0], t[1]))
    for kind, x0, y0, wtot in caps:
        if (x0, y0) in fired:
            continue
        for g in groups:
            if g["kind"] != kind:
                continue
            picks = []
            for q in g["templates"]:
                ax = x0 + wtot - 1 if q["side"] == "E" else x0
                hit = None
                for dy, dx in shifts:
                    by, bx = y0 + q["y_off"] + dy, ax + q["x_off"] + dx
                    if _tmpl_match(q, n1, n2, by, bx):
                        hit = (by, bx, dy, dx); break
                if hit is None:
                    picks = None; break
                picks.append((q, hit))
            if not picks:
                continue
            plan = []
            ok = True
            for q, (by, bx, dy, dx) in picks:
                f2, f1 = _tmpl_fixed(q)
                y2, x2 = np.where(f2 >= 0); y1, x1 = np.where(f1 >= 0)
                cells = [(by + a, bx + b) for a, b in zip(y2, x2)] + [(by + a, bx + b) for a, b in zip(y1, x1)]
                if any(used[c] for c in cells) or any(not (0 <= c[0] < H and 0 <= c[1] < Wd) for c in cells):
                    ok = False; break
                plan.append((q, by, bx, dy, dx, f2, f1, y2, x2, y1, x1, cells))
            if not ok:
                continue
            for q, by, bx, dy, dx, f2, f1, y2, x2, y1, x1, cells in plan:
                l2[by + y2, bx + x2] = f2[y2, x2]
                l1[by + y1, bx + x1] = f1[y1, x1]
                for c in cells:
                    used[c] = True
                rep["templates"] += 1
                rep["cells"] += len(cells)
                rep["done"].append((q["id"], kind, x0, y0, dy, dx))
            rep["caps"] += 1
            break          # one south fix per cap
    return rep


def south_gaps(l1: np.ndarray, l2: np.ndarray) -> Dict[str, List[List[Tuple[int, int]]]]:
    """Classify the floor junctions that still sit on a south face after the passes (read-only report).
      square_wall_foot : vertical L2 wall (25/34/33/38) still stacked on the L1 floor, no 45 deg connector
      south_row_on_grass: L2 S-face bottom row (6/7/111/112) whose 3x3 holds L1 floor but no L1 under it
      wing_ok          : already a 45 deg S wing (68/79) on the L1 floor
    No template of his covers the first two for an arbitrary plateau edge; see the round-7f notes."""
    out: Dict[str, List[List[Tuple[int, int]]]] = {"square_wall_foot": [], "south_row_on_grass": [], "wing_ok": []}
    south_ids = {6, 7, 111, 112}
    for j in floor_junctions(l1, l2):
        ids = {int(l2[c]) for c in j["cells"]}
        if j["kind"] == "wall_foot":
            if _square_step(l2, j["cells"]):
                out["square_wall_foot"].append(j["cells"])
        elif ids & south_ids and not ids & WING_L2:
            under = [l1[min(l1.shape[0] - 1, y + 1), x] for (y, x) in j["cells"] if int(l2[y, x]) in south_ids]
            if under and all(int(u) == 0 for u in under):
                out["south_row_on_grass"].append(j["cells"])
        elif j["kind"] == "wing":
            out["wing_ok"].append(j["cells"])
    return out


def apply_l2_patches(l2: np.ndarray, patches: List[dict], walk: Tuple[int, int, int],
                     touched: Optional[np.ndarray] = None) -> int:
    """Replay his round-6 feathering: where the generated L2 ids (walkable-normalised) equal the
    window he fixed, copy his ids into the cells he changed. Stored ids only; the windows pin the
    wall geometry (a diagonal-flare replaces the square step the floor rule had left)."""
    from numpy.lib.stride_tricks import sliding_window_view
    if not patches:
        return 0
    norm = l2.copy()
    norm[np.isin(norm, walk)] = walk[0]
    H, W = l2.shape
    used = np.zeros((H, W), dtype=bool)
    n = 0
    for q in patches:
        h, w = q["ctx"].shape
        if h > H or w > W:
            continue
        win = sliding_window_view(norm, (h, w))
        hit = (win == q["ctx"]).all(axis=(2, 3))
        for y, x in zip(*np.where(hit)):
            y, x = int(y), int(x)
            if (used[y:y + h, x:x + w] & q["chg"]).any():
                continue
            for dy, dx in zip(*np.where(q["chg"])):
                l2[y + dy, x + dx] = int(q["fixed"][dy, dx])
            used[y:y + h, x:x + w] |= q["chg"]
            n += 1
    if touched is not None:
        touched |= used
    return n


def stamp_l2_octagon(dst: np.ndarray, cat: Catalog, x0: int, y0: int, n_n: int) -> bool:
    """Chamfered L2 cap (45 deg outer corners all round, L1 wrap on E/N/W, diagonal S wings).

    Same footprint width as the rect cap (10+4*n_n). Row 0 sits one tile above the rect rim;
    the cap is 15 rows tall (6 top + 4 N-band + 5 S-face), so the S face lands 2 tiles lower
    than the rect cap did, as in his hand-built versions. Middle columns repeat the learned
    pair; the left half is anchored to the left piece and the right half to the right piece.
    """
    if not cat.oct:
        return False
    H, W = dst.shape
    wtot = 10 + 4 * n_n
    top = y0 - 1
    if top < 0 or top + 15 > H or x0 < 0 or x0 + wtot > W:
        return False
    for r, row in enumerate(cat.oct["rows"]):
        y = top + r
        xl = x0 + row["l_off"]
        xr_end = x0 + wtot - row["r_off"]
        xr_start = xr_end - len(row["right"])
        for i, t in enumerate(row["left"]):
            if t and 0 <= xl + i < W:
                dst[y, xl + i] = t
        mid_l = xl + len(row["left"])
        n_mid = xr_start - mid_l
        a, b = row["pair"]
        other = a if row["end"] == b else b
        for k in range(max(0, n_mid)):
            x = mid_l + k
            if k < (n_mid + 1) // 2:
                t = (a, b)[k % 2]
            else:
                t = row["end"] if (n_mid - 1 - k) % 2 == 0 else other
            if t and 0 <= x < W:
                dst[y, x] = t
        for i, t in enumerate(row["right"]):
            if t and 0 <= xr_start + i < W:
                dst[y, xr_start + i] = t
    return True



def floor_junctions(l1: np.ndarray, l2: np.ndarray) -> List[dict]:
    """Clusters where an L2 floor-contact cell touches (3x3, same cell included) an L1
    floor-contact cell. kind: wall_foot (square step), wing (already 45 deg), n_rim."""
    f1 = np.isin(l1, list(FLOOR_L1))
    H, W = l1.shape
    P = np.pad(f1, 1)
    hit = np.zeros((H, W), dtype=bool)
    for y, x in zip(*np.where(np.isin(l2, list(FLOOR_L2)))):
        if P[y:y + 3, x:x + 3].any():
            hit[y, x] = True
    seen = np.zeros_like(hit)
    out = []
    for y in range(H):
        for x in range(W):
            if hit[y, x] and not seen[y, x]:
                st = [(y, x)]
                seen[y, x] = True
                cells = []
                while st:
                    cy, cx = st.pop()
                    cells.append((cy, cx))
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < H and 0 <= nx < W and hit[ny, nx] and not seen[ny, nx]:
                                seen[ny, nx] = True
                                st.append((ny, nx))
                ids = {int(l2[c]) for c in cells}
                if ids & WALL_L2:
                    kind = "wall_foot"
                elif ids & WING_L2:
                    kind = "wing"
                else:
                    kind = "n_rim"
                out.append(dict(kind=kind, cells=cells))
    return out


def _square_step(l2: np.ndarray, cells: List[Tuple[int, int]]) -> bool:
    """A wall_foot junction is a square step if >=2 vertically stacked L2 wall-floor tiles
    end on the L1 floor; the 45 deg connector leaves a run of 1 (the diagonal's foot)."""
    ws = {c for c in cells if int(l2[c]) in WALL_L2}
    return any((y - 1, x) in ws for (y, x) in ws)


def connect_floor_diagonals(l1: np.ndarray, l2: np.ndarray, octs: List[Tuple[int, int, int]],
                            cat: Catalog, rects: Optional[List[Tuple[int, int, int]]] = None) -> dict:
    """Where a cap's vertical W/E wall lands on the L1 floor, drop the vertical strips
    outside the cap's own 45 deg block so L1's south face meets the diagonal.
    Uses only tiles already in the cap (no new art).
    octs:  (x0, top, wtot) octagon caps; rects: (x0, ys, wtot) rect caps, ys = row of the
    SW/SE outer block (its 4 wall rows are ys..ys+3)."""
    rep = dict(detected=0, fixed=0, unresolved=0, by_kind={}, connectors=0, details=[])
    before = floor_junctions(l1, l2)
    sq_before = sum(1 for j in before if j["kind"] == "wall_foot" and _square_step(l2, j["cells"]))
    rep["detected"] = len(before)
    rep["square_steps_before"] = sq_before
    for j in before:
        rep["by_kind"][j["kind"]] = rep["by_kind"].get(j["kind"], 0) + 1
    F1 = np.isin(l1, list(FLOOR_L1))
    H, W = l2.shape
    jobs = []
    if cat.oct:
        for (x0, top, wtot) in octs:
            rows = cat.oct["rows"]
            w_cells = [(top + r, x0 + rows[r]["l_off"] + c) for r, n in ((6, 3), (7, 2), (8, 1)) for c in range(n)]
            e_cells = [(top + r, x0 + wtot - rows[r]["r_off"] - 1 - c) for r, n in ((6, 2), (7, 1), (8, 1)) for c in range(n)]
            jobs.append(("oct", "W", x0, top + 9, w_cells, top + 5))
            jobs.append(("oct", "E", x0 + wtot - 1, top + 9, e_cells, top + 5))
    for (x0, ys, wtot) in (rects or []):
        xr0 = x0 + wtot - 5
        w_cells = [(ys + r, x0 + c) for r, n in ((0, 3), (1, 2), (2, 1)) for c in range(n)]
        e_cells = [(ys + r, xr0 + 4 - c) for r, n in ((0, 3), (1, 2), (2, 1)) for c in range(n)]
        jobs.append(("rect", "W", x0, ys + 3, w_cells, ys - 1))
        jobs.append(("rect", "E", xr0 + 4, ys + 3, e_cells, ys - 1))
    for (mode, side, xs, yb, cells, ytop) in jobs:
        # the L1 floor line may cross the wall anywhere along the 4-row block (+2 rows below)
        if side == "W":
            zone = F1[max(0, ytop): yb + 3, max(0, xs - 2): xs + 2]
        else:
            zone = F1[max(0, ytop): yb + 3, max(0, xs - 1): xs + 3]
        if not zone.any():
            continue
        n = 0
        for (y, x) in cells:
            # only where L1 below is wall / S-face (not plateau top): the L2 wall keeps its
            # strips above L1's south-face top edge and turns diagonal from there down
            if (0 <= y < H and 0 <= x < W and l2[y, x] != 0 and l1[y, x] != 0
                    and int(l1[y, x]) not in WALKABLE_L1):
                l2[y, x] = 0
                n += 1
        if n:
            rep["connectors"] += 1
            rep["details"].append(dict(mode=mode, side=side, x=int(xs), y=int(yb), cleared=n))
    after = floor_junctions(l1, l2)
    bad = [j for j in after if j["kind"] == "wall_foot" and _square_step(l2, j["cells"])]
    rep["unresolved"] = len(bad)
    rep["unresolved_cells"] = [j["cells"][0] for j in bad]
    rep["fixed"] = max(0, sq_before - len(bad))
    rep["after_by_kind"] = {}
    for j in after:
        rep["after_by_kind"][j["kind"]] = rep["after_by_kind"].get(j["kind"], 0) + 1
    return rep


def walkable_at(y: int, x: int, trio: Tuple[int, int, int] = WALKABLE_L1) -> int:
    """3-wide repeating pathway: 15, 16, 101, row-shifted."""
    return int(trio[(x + y) % 3])


def _paint_walkable(dst: np.ndarray, trio: Tuple[int, int, int],
                    only: Optional[set] = None) -> int:
    """Repaint matching cells in-place with the 15/16/101 (or L2-copy) trio."""
    if only is None:
        only = set(trio)
    n = 0
    H, W = dst.shape
    for y in range(H):
        for x in range(W):
            if int(dst[y, x]) in only:
                dst[y, x] = walkable_at(y, x, trio)
                n += 1
    return n


def _paint_l2_cap_top(dst: np.ndarray, x0: int, y0: int, n_n: int, n_mid: int,
                      trio: Tuple[int, int, int]) -> None:
    """Paint a >=3-wide walkable top on an L2 cap (N-band + mid interior)."""
    wtot = 10 + 4 * n_n
    H, W = dst.shape
    # rows y0+1 and y0+2 (below the grass fringe) and mid-band interiors
    y_lo = y0 + 1
    y_hi = y0 + 3 + 4 * n_mid  # exclusive; S-face starts here
    x_lo = x0 + 2
    x_hi = x0 + wtot - 2
    if x_hi - x_lo < 3:
        x_lo, x_hi = x0 + 1, x0 + wtot - 1
    # Mid interior (between the 5-wide W/E walls) may be empty; fill it.
    mid_x0, mid_x1 = x0 + 5, x0 + wtot - 5
    for y in range(max(0, y_lo), min(H, y_hi)):
        for x in range(max(0, x_lo), min(W, x_hi)):
            # On the N-band, only repaint existing top tiles (keep grass fringe
            # at the true north edge, already handled by starting at y0+1).
            # In mid rows, also fill empty interior so wide+tall caps work.
            if dst[y, x] != 0 or (mid_x0 <= x < mid_x1 and y >= y0 + 3):
                dst[y, x] = walkable_at(y, x, trio)


def _apply_l1_unotch(dst: np.ndarray, mask: np.ndarray, ox: int, oy: int,
                     cat: Catalog, missing: Counter) -> None:
    """South U-notch / bite: 45° inner corners, fill shoulder holes, dirt diagonal.

    Learned from Julius's L1 fix of seed 4006. Never use outer SW/SE corners
    at a south-facing bay's shoulders.
    """
    m = np.asarray(mask, dtype=bool)
    if not m.any():
        return
    Hm, Wm = m.shape
    se_blk, sw_blk = cat.inner_se, cat.inner_sw
    if se_blk is None or sw_blk is None:
        missing["l1:unotch_parts_missing"] += 1
        return

    def occ(y, x):
        return 0 <= y < Hm and 0 <= x < Wm and bool(m[y, x])

    # S-start rows (same rule as stamp_l1_mask)
    s_start = np.zeros_like(m)
    for x in range(Wm):
        for y0, y1 in _v_runs(m[:, x]):
            if y1 - y0 + 1 < L1_MIN_H:
                continue
            s_start[y1 - 2, x] = True

    # A south U-notch is a gap between two same-row S-runs (the arms) with a
    # shorter S-run (the back wall) sitting north of that gap.
    notches = []
    rows = [y for y in range(Hm) if s_start[y].any()]
    for cy in rows:
        runs = _h_runs(s_start[cy])
        if len(runs) < 2:
            continue
        for i in range(len(runs) - 1):
            left, right = runs[i], runs[i + 1]
            gap0, gap1 = left[1] + 1, right[0] - 1
            if gap1 < gap0:
                continue
            back = None
            for ny in range(cy - 1, max(-1, cy - 5), -1):
                for x0, x1 in _h_runs(s_start[ny]):
                    # overlap the gap
                    if x1 < gap0 or x0 > gap1:
                        continue
                    back = (ny, x0, x1)
                    break
                if back:
                    break
            if back:
                notches.append((back, left, right, cy))

    for (by, bx0, bx1), left, right, arm_y in notches:
        ys = oy + by * 2
        # Holes sit ~3 tiles below the back wall's S-band top (seed 4006).
        hy = ys + 3
        if True:  # west shoulder: SE-facing inner
            hx = ox + bx0 * 2
            _stamp_unotch_se(dst, se_blk, hy, hx, missing)
        if True:  # east shoulder: SW-facing inner
            hx = ox + (bx1 + 1) * 2 - 1
            _stamp_unotch_sw(dst, sw_blk, hy, hx, missing)
        missing["l1:unotch_inner_corners"] += 1


def _in_bounds(dst, y, x) -> bool:
    return 0 <= y < dst.shape[0] and 0 <= x < dst.shape[1]


def _stamp_unotch_se(dst: np.ndarray, block: np.ndarray, hy: int, hx: int,
                     missing: Counter) -> None:
    """Place the SE inner so S-face 60 fills the west shoulder hole at (hy, hx)."""
    # Prefer a real 1-tile hole near the predicted spot.
    hy, hx = _find_shoulder_hole(dst, hy, hx, west=True)
    # block[6, 3] == 60 in the catalog unit
    # rows 0-1 of the catalog unit are E-wall tiles; skip them so they
    # are not stamped into the plateau above the shoulder.
    oy, ox = hy - 6, hx - 3
    _stamp_block_keep_walls(dst, block[2:], oy + 2, ox)
    if _in_bounds(dst, hy, hx):
        dst[hy, hx] = 60
    # dirt-top diagonal into the fill (38 stepping NW)
    for k in range(0, 6):
        y, x = hy - 3 - k, hx - k
        if not _in_bounds(dst, y, x):
            continue
        if int(dst[y, x]) in (0, 15, 16, 101, 38):
            dst[y, x] = 38
        # 46 / 43 sit on the step just east of 38 at the first two rungs
        if k <= 2 and _in_bounds(dst, y, x + 1) and int(dst[y, x + 1]) in (0, 15, 16, 101):
            dst[y, x + 1] = 46 if k == 0 else 43


def _stamp_unotch_sw(dst: np.ndarray, block: np.ndarray, hy: int, hx: int,
                     missing: Counter) -> None:
    """Place the SW inner so S-face 49 fills the east shoulder hole at (hy, hx)."""
    hy, hx = _find_shoulder_hole(dst, hy, hx, west=False)
    # block[6, 1] == 49 in the catalog unit
    oy, ox = hy - 6, hx - 1
    _stamp_block_keep_walls(dst, block[2:], oy + 2, ox)
    if _in_bounds(dst, hy, hx):
        dst[hy, hx] = 49
    for k in range(0, 6):
        y, x = hy - 3 - k, hx + k
        if not _in_bounds(dst, y, x):
            continue
        if int(dst[y, x]) in (0, 15, 16, 101, 43, 38):
            dst[y, x] = 43 if k else 38
        if k <= 2 and _in_bounds(dst, y, x - 1) and int(dst[y, x - 1]) in (0, 15, 16, 101):
            dst[y, x - 1] = 46 if k == 0 else 38


def _find_shoulder_hole(dst: np.ndarray, hy: int, hx: int, west: bool) -> Tuple[int, int]:
    """Snap to a 1-tile L1 hole (empty, L1 on N and on both sides) near the guess."""
    H, W = dst.shape
    best = (hy, hx)
    best_d = 99
    for y in range(max(0, hy - 2), min(H, hy + 3)):
        for x in range(max(0, hx - 4), min(W, hx + 5)):
            if dst[y, x] != 0:
                continue
            n = (y > 0 and dst[y - 1, x] != 0)
            w = (x > 0 and dst[y, x - 1] != 0)
            e = (x + 1 < W and dst[y, x + 1] != 0)
            s = (y + 1 < H and dst[y + 1, x] != 0)
            if n and w and e and not s:
                d = abs(y - hy) + abs(x - hx)
                if d < best_d:
                    best_d = d
                    best = (y, x)
    return best


def _stamp_block_keep_walls(dst: np.ndarray, block: np.ndarray, oy: int, ox: int) -> None:
    """Stamp a part, skipping zeros so we do not punch new holes."""
    h, w = block.shape
    H, W = dst.shape
    for r in range(h):
        for c in range(w):
            t = int(block[r, c])
            if t == 0:
                continue
            y, x = oy + r, ox + c
            if 0 <= y < H and 0 <= x < W:
                dst[y, x] = t


def attach_fix_overrides(cat: Catalog, root=None) -> None:
    """Append the new L2 tiles he painted and record inland-N / south-tip remaps.

    His saved tileset re-indexed many existing L2 tiles; we keep the catalog
    ids 0..n-1 stable and only *append* pixel-new tiles.
    """
    src = _fix_path(root)
    if src is None:
        return
    fx = read(src)
    cat_ts = cat.ase.tilesets[1].tiles
    fix_ts = fx.tilesets[1].tiles
    inv = {cat_ts[i].tobytes(): i for i in range(cat_ts.shape[0])}
    # used new tiles in his fix, in a stable order (skip unused drafts)
    used = set()
    for cel in fx.cels:
        if cel.layer == 1 and cel.ids is not None:
            used.update(int(v) for v in cel.ids.ravel() if v)
    # new tiles (no pixel in the catalog) that he actually stamped, plus
    # any of the inland-N source ids he replaced (fix id may be 1, 195, ...)
    new_blocks = []
    # map: catalog src id -> first appended copy of the tile he used in its place
    # We'll bind by the known (gen_id -> fix_id) replacements on seed 4006:
    #   1->fix1, 7->fix195, 2->fix196, 3->fix197, 4->fix198, 5->fix199
    #   SW tip was catalog 68 at (ys+4,x0) -> fix 194
    #   SE tip -> fix 193
    wanted_fix_ids = [1, 195, 196, 197, 198, 199, 194, 193]
    bind_src = {1: 1, 195: 7, 196: 2, 197: 3, 198: 4, 199: 5, 194: 68, 193: 79}
    replace: Dict[int, int] = {}
    tips = {}
    n0 = int(cat_ts.shape[0])
    appended = []
    for j in wanted_fix_ids:
        if j >= fix_ts.shape[0]:
            continue
        tile = fix_ts[j]
        sig = tile.tobytes()
        if sig in inv:
            new_id = inv[sig]
        else:
            new_id = n0 + len(appended)
            appended.append(tile.copy())
            inv[sig] = new_id
        src_id = bind_src[j]
        if j in (194, 193):
            tips[j] = new_id
        else:
            replace[src_id] = new_id
    if appended:
        ext = np.concatenate([cat_ts, np.stack(appended, axis=0)], axis=0)
        ts = cat.ase.tilesets[1]
        cat.ase.tilesets[1] = Tileset(
            id=ts.id, tile_w=ts.tile_w, tile_h=ts.tile_h, tiles=ext, name=ts.name,
        )
    # preferred L2 S-face: right 2 columns of catalog #16 / #21 (variant unit)
    s2 = None
    for p_ in cat.l2:
        if p_.role == "S face" and p_.w == 4 and p_.h == 9 and 91 in p_.ids:
            s2 = p_.ids[:, 2:4].copy()
            # stamp a 4-wide wall of the variant (not the default #07 pair)
            s4 = np.concatenate([s2, s2], axis=1)
            cat.pools["l2"]["S"] = [s4]
            cat.pools["l2"]["S2"] = [s2]
            break
    cat.ovr = FixOverrides(
        replace=replace, s2=s2,
        sw_tip=tips.get(194), se_tip=tips.get(193), new_from=src,
    )


def _pick_run(pool: List[np.ndarray], rng: random.Random, n: int) -> List[Optional[np.ndarray]]:
    """One part for the whole wall (no mid-run random swaps)."""
    if n <= 0:
        return []
    b = _pick(pool, rng)
    return [b] * n


def _apply_l2_inland_n(dst: np.ndarray, x0: int, y0: int, wtot: int, ovr: FixOverrides) -> None:
    """Replace grass-fringed L2 N-rim tiles with his inland (dirt-top) tiles."""
    if not ovr.replace:
        return
    H, W = dst.shape
    y1, x1 = min(H, y0 + 3), min(W, x0 + wtot)
    ys, xs = max(0, y0), max(0, x0)
    if y1 <= ys or x1 <= xs:
        return
    band = dst[ys: y1, xs: x1]
    for old, new in ovr.replace.items():
        band[band == old] = new


def _flatten_l2_south(dst: np.ndarray, x0: int, ys: int, wtot: int, ovr: FixOverrides) -> None:
    """Fill the 45-degree SW/SE cuts with the S-face variant; place his tip tiles.

    Lower 5 rows of the 9-tall south become a straight cliff (1-tile west indent
    kept on rows 5-8, matching his SW). Does not extend past the existing width.
    """
    s2 = ovr.s2
    if s2 is None or s2.shape[0] < 9:
        return
    H, W = dst.shape
    for row in range(4, 9):
        yy = ys + row
        if not (0 <= yy < H):
            continue
        for i in range(wtot):
            xx = x0 + i
            if not (0 <= xx < W):
                continue
            if row >= 5 and i == 0:
                continue
            # phase 0 at the first filled column (x0+1 on rows 5-8, x0 on row 4)
            phase = (i - 1) % 2 if row >= 5 else i % 2
            if row == 4 and i == 0:
                continue  # tip goes here after the loop
            dst[yy, xx] = int(s2[row, phase])
    yy = ys + 4
    if 0 <= yy < H:
        if ovr.sw_tip is not None and 0 <= x0 < W:
            dst[yy, x0] = int(ovr.sw_tip)
        if ovr.se_tip is not None and 0 <= x0 + wtot - 1 < W:
            dst[yy, x0 + wtot - 1] = int(ovr.se_tip)


# ---------------------------------------------------------------------------
# labeled previews
# ---------------------------------------------------------------------------

def _render_cel(ts, ids, scale: int, bg=(40, 42, 48, 255)) -> np.ndarray:
    th, tw = ts.tile_h, ts.tile_w
    H, W = ids.shape
    img = np.empty((H * th, W * tw, 4), np.uint8)
    img[:, :] = bg
    # faint checker on empty
    for r in range(H):
        for c in range(W):
            t = int(ids[r, c])
            y, x = r * th, c * tw
            if t:
                tile = ts.tiles[t]
                a = tile[:, :, 3:4].astype(np.float32) / 255.0
                patch = img[y: y + th, x: x + tw]
                patch[:] = (patch.astype(np.float32) * (1 - a) + tile.astype(np.float32) * a).astype(np.uint8)
            else:
                if (r + c) & 1:
                    img[y: y + th, x: x + tw, :3] = (36, 38, 44)
    if scale != 1:
        img = np.repeat(np.repeat(img, scale, 0), scale, 1)
    return img


def render_parts_preview(cat: Catalog, level: str, scale: int = 3) -> Image.Image:
    parts = cat.parts(level)
    ts = cat.ase.tilesets[0 if level == "l1" else 1]
    ids = cat.l1_cel if level == "l1" else cat.l2_cel
    tw, th = ts.tile_w, ts.tile_h
    pad = 28  # pixels at output scale, for labels above the top row
    base = _render_cel(ts, ids, scale=scale)
    H, W = base.shape[0] + pad, base.shape[1] + pad * 2
    canvas = Image.new("RGBA", (W, H), (28, 30, 34, 255))
    canvas.paste(Image.fromarray(base), (pad, pad))
    d = ImageDraw.Draw(canvas)
    font = _font(max(11, 7 + scale))
    font_sm = _font(max(10, 6 + scale))
    # boxes in cel-local tile coords
    for p in parts:
        x0 = pad + p.x * tw * scale
        y0 = pad + p.y * th * scale
        x1 = x0 + p.w * tw * scale - 1
        y1 = y0 + p.h * th * scale - 1
        col = _role_color(p.role)
        d.rectangle([x0, y0, x1, y1], outline=col + (255,), width=max(1, scale // 2))
        label = "#{:02d} {}".format(p.index, p.role)
        # place label just above the box when there is room, else inside
        ty = y0 - 13 if y0 >= pad else y0 + 2
        tx = x0 + 2
        # background strip
        try:
            bb = d.textbbox((tx, ty), label, font=font_sm)
        except Exception:
            bb = (tx, ty, tx + 8 * len(label), ty + 12)
        d.rectangle([bb[0] - 1, bb[1] - 1, bb[2] + 1, bb[3] + 1], fill=(0, 0, 0, 200))
        d.text((tx, ty), label, fill=col + (255,), font=font_sm)
    title = "{} parts  ({})  {} blocks".format(
        level.upper(), "Layer 1 / tileset 0" if level == "l1" else "Layer 2 / tileset 1",
        len(parts),
    )
    d.text((pad, 4), title, fill=(240, 240, 240, 255), font=font)
    return canvas.convert("RGB")


def write_previews(cat: Catalog, out_l1: Path, out_l2: Path) -> None:
    render_parts_preview(cat, "l1", scale=3).save(out_l1)
    render_parts_preview(cat, "l2", scale=2).save(out_l2)


# ---------------------------------------------------------------------------
# stamping / assembler
# ---------------------------------------------------------------------------

def stamp(dst: np.ndarray, block: np.ndarray, ty: int, tx: int,
          empty_overwrite: bool = False) -> None:
    """Stamp nonempty tiles of `block` at (ty, tx). Clips to dst."""
    if block is None:
        return
    h, w = block.shape
    H, W = dst.shape
    src_y0 = 0 if ty >= 0 else -ty
    src_x0 = 0 if tx >= 0 else -tx
    dst_y0 = max(ty, 0)
    dst_x0 = max(tx, 0)
    dst_y1 = min(ty + h, H)
    dst_x1 = min(tx + w, W)
    if dst_y1 <= dst_y0 or dst_x1 <= dst_x0:
        return
    src = block[src_y0: src_y0 + (dst_y1 - dst_y0), src_x0: src_x0 + (dst_x1 - dst_x0)]
    patch = dst[dst_y0: dst_y1, dst_x0: dst_x1]
    if empty_overwrite:
        patch[:] = src
    else:
        nz = src != 0
        patch[nz] = src[nz]


def _pick(pool: List[np.ndarray], rng: random.Random) -> Optional[np.ndarray]:
    if not pool:
        return None
    return pool[rng.randrange(len(pool))]


def _fill_unit(pool: List[np.ndarray], rng: random.Random, even: bool = True) -> Optional[np.ndarray]:
    """2x2 fill. `even` picks a phase of the 15/16 checker (row0 starts 16 or 15)."""
    if not pool:
        return None
    # all units from the strip already share one phase; flip if needed
    block = pool[rng.randrange(len(pool))].copy()
    if not even:
        # swap 15/16 if those are the tiles, else leave
        a, b = 15, 16
        swapped = block.copy()
        swapped[block == a] = b
        swapped[block == b] = a
        # only swap if both appear
        if a in block or b in block:
            block = swapped
    return block


# --- L1 rectangle + mask assembler -----------------------------------------

L1_MIN_W, L1_MIN_H = 5, 5  # coarse cells; 10x10 tiles
L2_MIN_W, L2_MIN_H = 3, 3  # coarse; 10+4*(w-3) wide? L2: n_n=Wc-? width=10+4*n_n so n_n=0 -> 10 tiles = how many coarse at pitch 4? 10/4 = 2.5. Use tile-rect API instead of "min 5".


def stamp_l1_rect(dst: np.ndarray, pools: Dict[str, List[np.ndarray]],
                  x0: int, y0: int, n_n: int, n_mid: int,
                  rng: random.Random, missing: Counter) -> Tuple[int, int]:
    """Stamp one solid L1 rectangle. Returns (width, height) in tiles."""
    n_n = max(0, n_n)
    n_mid = max(0, n_mid)
    wtot = 10 + 2 * n_n
    htot = 10 + 2 * n_mid

    def P(name):
        b = _pick(pools.get(name, []), rng)
        if b is None:
            missing["l1:missing_part:" + name] += 1
        return b

    stamp(dst, P("NW"), y0, x0)
    stamp(dst, P("NE"), y0, x0 + 5 + 2 * n_n)
    n_run = _pick_run(pools.get("N", []), rng, n_n)
    fu_run = _pick_run(pools.get("FILL", []), rng, n_n)
    for i in range(n_n):
        stamp(dst, n_run[i], y0, x0 + 5 + 2 * i)
        if fu_run[i] is not None:
            stamp(dst, fu_run[i], y0 + 2, x0 + 5 + 2 * i)
        else:
            missing["l1:missing_part:FILL"] += 1
    for j in range(n_mid):
        yy = y0 + 4 + 2 * j
        stamp(dst, P("W"), yy, x0)
        stamp(dst, P("E"), yy, x0 + wtot - 3)
        for i in range(n_n + 2):
            fu = _pick(pools.get("FILL", []), rng)
            if fu is not None:
                stamp(dst, fu, yy, x0 + 3 + 2 * i)
            else:
                missing["l1:missing_part:FILL"] += 1
    ys = y0 + 4 + 2 * n_mid
    stamp(dst, P("SW"), ys, x0)
    stamp(dst, P("SE"), ys, x0 + wtot - 4)
    ab = pools.get("S_AB")
    if ab and len(ab) == 2:
        s_run = [ab[i % 2] for i in range(n_n + 1)]
    else:
        s_run = _pick_run(pools.get("S", []), rng, n_n + 1)
    for i in range(n_n + 1):
        stamp(dst, s_run[i], ys + 1, x0 + 4 + 2 * i)
    # plug corner-hole / S-shoulder cells that the parts leave empty
    fu = _pick(pools.get("FILL", []), rng)
    if fu is not None:
        # NW bottom-right empty + NE bottom-left empty at y0+3
        stamp(dst, fu[:1, :1] if fu.shape[0] else fu, y0 + 3, x0 + 4)
        stamp(dst, fu[:1, 1:2] if fu.shape[1] > 1 else fu[:1, :1], y0 + 3, x0 + 5 + 2 * n_n)
        # S shoulder (top row of S band, between SW and SE) if no mid that covers it
        # mid last pixel row is y0+3+2*n_mid; S band starts at ys = y0+4+2*n_mid
        # always plug ys, x0+4 .. for n_n+1 units (SW ends at x0+3, SE starts at wtot-4)
        for i in range(n_n + 1):
            fu2 = _pick(pools.get("FILL", []), rng)
            if fu2 is not None:
                stamp(dst, fu2[:1, :], ys, x0 + 4 + 2 * i)
    return wtot, htot


def stamp_l2_rect(dst: np.ndarray, pools: Dict[str, List[np.ndarray]],
                  x0: int, y0: int, n_n: int, n_mid: int,
                  rng: random.Random, missing: Counter,
                  ovr: Optional[FixOverrides] = None) -> Tuple[int, int]:
    n_n = max(0, n_n)
    n_mid = max(0, n_mid)
    wtot = 10 + 4 * n_n
    htot = 12 + 4 * n_mid
    # mid interior is filled with walkable 15/16/101 copies (no catalog fill part)

    def P(name):
        b = _pick(pools.get(name, []), rng)
        if b is None:
            missing["l2:missing_part:" + name] += 1
        return b

    stamp(dst, P("NW"), y0, x0)
    stamp(dst, P("NE"), y0, x0 + 5 + 4 * n_n)
    n_run = _pick_run(pools.get("N", []), rng, n_n)
    for i in range(n_n):
        stamp(dst, n_run[i], y0, x0 + 5 + 4 * i)
    for j in range(n_mid):
        yy = y0 + 3 + 4 * j
        stamp(dst, P("W"), yy, x0)
        stamp(dst, P("E"), yy, x0 + wtot - 5)
        # n_n==0 here (guarded): W 5 + E 5 = 10, no interior gap
    ys = y0 + 3 + 4 * n_mid
    stamp(dst, P("SW"), ys, x0)
    stamp(dst, P("SE"), ys, x0 + wtot - 5)
    s_run = _pick_run(pools.get("S", []), rng, n_n)
    for i in range(n_n):
        stamp(dst, s_run[i], ys, x0 + 5 + 4 * i)
    if ovr is not None:
        _apply_l2_inland_n(dst, x0, y0, wtot, ovr)
        _flatten_l2_south(dst, x0, ys, wtot, ovr)
    return wtot, htot


def _h_runs(row: np.ndarray) -> List[Tuple[int, int]]:
    """Inclusive [x0, x1] runs of True in a 1d bool array."""
    runs = []
    x = 0
    n = row.shape[0]
    while x < n:
        if not row[x]:
            x += 1
            continue
        x0 = x
        while x < n and row[x]:
            x += 1
        runs.append((x0, x - 1))
    return runs


def _v_runs(col: np.ndarray) -> List[Tuple[int, int]]:
    return _h_runs(col)


def _open_min(mask: np.ndarray, min_w: int, min_h: int) -> np.ndarray:
    """Drop components / shrink until every h-run is >=min_w and v-run >=min_h."""
    m = np.asarray(mask, dtype=bool).copy()
    H, W = m.shape
    changed = True
    while changed:
        changed = False
        for y in range(H):
            for x0, x1 in _h_runs(m[y]):
                if x1 - x0 + 1 < min_w:
                    m[y, x0: x1 + 1] = False
                    changed = True
        for x in range(W):
            for y0, y1 in _v_runs(m[:, x]):
                if y1 - y0 + 1 < min_h:
                    m[y0: y1 + 1, x] = False
                    changed = True
    return m


def stamp_l1_mask(dst: np.ndarray, pools: Dict[str, List[np.ndarray]],
                  mask: np.ndarray, ox: int, oy: int,
                  rng: random.Random, missing: Counter) -> None:
    """Stamp an L1 occupancy mask at coarse pitch 2, min run 5x5.

    Column/row runs with length >= 5 use the rectangle alignment locally.
    Concave / inner-corner cells (4-cardinals set, diagonal empty) have no
    standalone 90-degree inner part; they receive fill (fallback).
    """
    m = _open_min(mask, L1_MIN_W, L1_MIN_H)
    if not m.any():
        missing["l1:mask_empty_after_open"] += 1
        return
    H, W = m.shape

    def occ(y, x):
        return 0 <= y < H and 0 <= x < W and bool(m[y, x])

    def P(name):
        b = _pick(pools.get(name, []), rng)
        if b is None:
            missing["l1:missing_part:" + name] += 1
        return b

    # vertical run lookup per cell
    run_of = {}  # (y,x) -> (y0,y1)
    for x in range(W):
        for y0, y1 in _v_runs(m[:, x]):
            for y in range(y0, y1 + 1):
                run_of[(y, x)] = (y0, y1)

    # N rims: cells at the top of a v-run, grouped by y0, then h-runs
    n_cells = np.zeros_like(m)
    s_cells = np.zeros_like(m)
    for (y, x), (y0, y1) in run_of.items():
        if y == y0:
            n_cells[y, x] = True
        if y == y1:  # mark the start row of the S band: y1-2
            pass
        if y == y1 - 2 or (y == y0 and y1 - y0 + 1 >= 5 and y == (y1 - 2)):
            s_cells[y1 - 2, x] = True

    # Mid W/E/fill: rows y0+2 .. y1-3 inclusive
    for x in range(W):
        for y0, y1 in _v_runs(m[:, x]):
            L = y1 - y0 + 1
            if L < L1_MIN_H:
                missing["l1:short_v_run<5"] += 1
                continue
            n_mid = L - 5
            for j in range(n_mid):
                cy = y0 + 2 + j
                yy = oy + cy * 2
                # W/E and fill are done per horizontal mid run, not here
            # recorded via mid_rows
    mid = np.zeros_like(m)
    for x in range(W):
        for y0, y1 in _v_runs(m[:, x]):
            if y1 - y0 + 1 < L1_MIN_H:
                continue
            mid[y0 + 2: y1 - 1, x] = True  # y1-2 is S-band start, exclude y1-2 and below

    # mid h-runs
    for cy in range(H):
        if not mid[cy].any():
            continue
        yy = oy + cy * 2
        for x0, x1 in _h_runs(mid[cy]):
            w = x1 - x0 + 1
            # a mid run can be narrower than 5 if a jog clips a row; still stamp W/E/fill
            tx = ox + x0 * 2
            wtot = 2 * w
            stamp(dst, P("W"), yy, tx)
            if wtot >= 3:
                stamp(dst, P("E"), yy, tx + wtot - 3)
            # fill from +3, 2-wide, while end <= wtot-3
            # number of units = max(0, (wtot-6)/2)
            nfill = max(0, (wtot - 6) // 2)
            for i in range(nfill):
                fu = _pick(pools.get("FILL", []), rng)
                if fu is None:
                    missing["l1:missing_part:FILL"] += 1
                else:
                    stamp(dst, fu, yy, tx + 3 + 2 * i)
            if nfill == 0 and w >= 2:
                # narrow mid: plug what we can between W and E
                missing["l1:narrow_mid_run (fill skipped, W/E only)"] += 1

    # N rims
    for cy in range(H):
        if not n_cells[cy].any():
            continue
        y0t = oy + cy * 2
        for x0, x1 in _h_runs(n_cells[cy]):
            w = x1 - x0 + 1
            if w < L1_MIN_W:
                missing["l1:short_N_run<5 (skipped; no thin endcap part)"] += 1
                continue
            n_n = w - 5
            tx = ox + x0 * 2
            stamp(dst, P("NW"), y0t, tx)
            stamp(dst, P("NE"), y0t, tx + 5 + 2 * n_n)
            n_run = _pick_run(pools.get("N", []), rng, n_n)
            fu_run = _pick_run(pools.get("FILL", []), rng, n_n)
            for i in range(n_n):
                stamp(dst, n_run[i], y0t, tx + 5 + 2 * i)
                if fu_run[i] is not None:
                    stamp(dst, fu_run[i], y0t + 2, tx + 5 + 2 * i)
            # plug NW/NE built-in empties
            fu = _pick(pools.get("FILL", []), rng)
            if fu is not None:
                stamp(dst, fu[:1, :1], y0t + 3, tx + 4)
                stamp(dst, fu[:1, -1:], y0t + 3, tx + 5 + 2 * n_n)

    # S rims: cells y1-2 of each v-run, grouped by that row
    s_start = np.zeros_like(m)
    for x in range(W):
        for y0, y1 in _v_runs(m[:, x]):
            if y1 - y0 + 1 < L1_MIN_H:
                continue
            s_start[y1 - 2, x] = True
    for cy in range(H):
        if not s_start[cy].any():
            continue
        ys = oy + cy * 2
        for x0, x1 in _h_runs(s_start[cy]):
            w = x1 - x0 + 1
            if w < L1_MIN_W:
                missing["l1:short_S_run<5 (skipped; no thin endcap part)"] += 1
                continue
            n_n = w - 5
            tx = ox + x0 * 2
            wtot = 10 + 2 * n_n
            stamp(dst, P("SW"), ys, tx)
            stamp(dst, P("SE"), ys, tx + wtot - 4)
            ab = pools.get("S_AB")
            if ab and len(ab) == 2:
                s_run = [ab[i % 2] for i in range(n_n + 1)]
            else:
                s_run = _pick_run(pools.get("S", []), rng, n_n + 1)
            for i in range(n_n + 1):
                stamp(dst, s_run[i], ys + 1, tx + 4 + 2 * i)
            fu = _pick(pools.get("FILL", []), rng)
            if fu is not None:
                for i in range(n_n + 1):
                    fu2 = _pick(pools.get("FILL", []), rng)
                    if fu2 is None:
                        fu2 = fu
                    if fu2 is not None:
                        stamp(dst, fu2[:1, :], ys, tx + 4 + 2 * i)

    # record inner-corner cells (cardinals full, a diagonal empty)
    for y in range(H):
        for x in range(W):
            if not m[y, x]:
                continue
            card = occ(y - 1, x) and occ(y + 1, x) and occ(y, x - 1) and occ(y, x + 1)
            if not card:
                continue
            for dy, dx, name in ((-1, -1, "NW"), (-1, 1, "NE"), (1, -1, "SW"), (1, 1, "SE")):
                if not occ(y + dy, x + dx):
                    missing["l1:inner_{} (no standalone 90-deg inner part; fill fallback)".format(name)] += 1


def stamp_l2_mask(dst: np.ndarray, pools: Dict[str, List[np.ndarray]],
                  mask: np.ndarray, ox: int, oy: int,
                  rng: random.Random, missing: Counter) -> None:
    """L2 occupancy at a conceptual coarse grid, stamped as horizontal bands.

    Because N is 3 tall, mid 4, S 9, a uniform pitch does not exist. We
    decompose the mask into maximal rectangles (or row-bands with the same
    vertical run) and stamp each as an L2 rect. Jogs become separate rects;
    inner corners are recorded as missing and not invented.
    """
    m = np.asarray(mask, dtype=bool)
    if not m.any():
        missing["l2:mask_empty"] += 1
        return
    # Use n_n / n_mid along each horizontal north run + matching south, but
    # Y is per vertical run (not a global pitch). We stamp by v-run groups
    # that share (y0, y1) and are contiguous in x — i.e. solid rectangles.
    H, W = m.shape
    seen = np.zeros_like(m)
    for y in range(H):
        for x in range(W):
            if not m[y, x] or seen[y, x]:
                continue
            # bounding box of 4-connected component, then take its filled bbox rect
            st = [(y, x)]
            seen[y, x] = True
            cells = []
            while st:
                cy, cx = st.pop()
                cells.append((cy, cx))
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        st.append((ny, nx))
            ys = [c[0] for c in cells]
            xs = [c[1] for c in cells]
            # decompose into horizontal slices of constant width that are solid
            # (row-by-row runs merged vertically when x-range matches)
            rows = {}
            for cy, cx in cells:
                rows.setdefault(cy, []).append(cx)
            # merge consecutive rows with identical (xmin,xmax) into bands
            bands = []
            for cy in sorted(rows):
                xs_ = sorted(rows[cy])
                # only handle a single run per row (reject holes)
                # split into runs
                runs = []
                i = 0
                while i < len(xs_):
                    x0 = xs_[i]
                    x1 = x0
                    while i + 1 < len(xs_) and xs_[i + 1] == x1 + 1:
                        i += 1
                        x1 = xs_[i]
                    runs.append((x0, x1))
                    i += 1
                for x0, x1 in runs:
                    if bands and bands[-1][1] + 1 == cy and bands[-1][2] == x0 and bands[-1][3] == x1:
                        bands[-1][1] = cy
                    else:
                        bands.append([cy, cy, x0, x1])
            for y0, y1, x0, x1 in bands:
                # interpret this band in L2 units: each coarse x is 4 tiles,
                # but a min-width cap is 10 tiles = 5+5 corners, n_n = ((x1-x0+1)*4 - 10)/4
                # We'll treat each coarse cell as 4 tiles, min 3 cells (12 tiles) or
                # special-case 3 cells as n_n from width.
                # Simpler: each coarse cell is one N-edge pitch (4 tiles). Corners add
                # 1 tile of overhang each side (5 vs 4). n_n = width_cells - 2? 
                # width tiles = 4*Wc + 2 overhang = 10+4*(Wc-2) so n_n = Wc-2, min Wc=2 (n_n=0).
                Wc = x1 - x0 + 1
                Hc = y1 - y0 + 1
                n_n = max(0, Wc - 2)
                # vertical: N 3 + S 9 = 12, mid 4 each. We cannot map Hc with a
                # uniform pitch. Treat the whole band as one rect: n_mid from a
                # chosen mapping. If we only generate L2 masks as single-row
                # (n_mid=0) or 2-row with n_n=0, keep it simple:
                if Hc == 1:
                    n_mid = 0
                elif Wc == 2:
                    n_mid = max(0, Hc - 1)  # tall narrow: each extra coarse row ~ one mid
                else:
                    # wide + multi-row: no fill
                    missing["l2:no_fill_part (band {}x{}; n_mid forced 0)".format(Wc, Hc)] += 1
                    n_mid = 0
                tx = ox + x0 * 4
                # Y: bands stacked with n_mid=0 are 12 tall, so we cannot use 4*y0.
                # Place this band at oy + y0 * 12 when n_mid=0 (ridge stacked?),
                # or oy + y0 * 4 with overlap risk.
                # Generators place a single band (or non-overlapping in y with gap).
                if n_mid == 0:
                    ty = oy + y0 * 12
                else:
                    ty = oy + y0 * 4
                stamp_l2_rect(dst, pools, tx, ty, n_n, n_mid, rng, missing)


# ---------------------------------------------------------------------------
# procedural coarse masks
# ---------------------------------------------------------------------------

def _rect(m, y0, x0, h, w, val=True):
    H, W = m.shape
    y1, x1 = max(0, y0), max(0, x0)
    y2, x2 = min(H, y0 + h), min(W, x0 + w)
    if y2 > y1 and x2 > x1:
        m[y1:y2, x1:x2] = val


def make_l1_mask(rng: random.Random, Hc: int, Wc: int) -> Tuple[np.ndarray, str]:
    """Long varied L1 ranges (not little diamonds). Coarse cells, min 5x5."""
    m = np.zeros((Hc, Wc), dtype=bool)
    kinds = (
        "long_ridge", "long_ridge", "long_ridge",
        "jog", "jog",
        "L", "L",
        "two_ridges", "wide_plateau", "U",
    )
    kind = kinds[rng.randrange(len(kinds))]
    # leave a 0-1 cell margin in the coarse grid; tile margin is added later

    def clamp_rect(h, w, maxh=None, maxw=None):
        h = max(5, min(h, (maxh or Hc) - 1))
        w = max(5, min(w, (maxw or Wc) - 1))
        return h, w

    if kind == "long_ridge":
        h, w = clamp_rect(rng.randint(6, 10), rng.randint(16, max(16, Wc - 2)))
        y = rng.randint(0, max(0, Hc - h))
        x = rng.randint(0, max(0, Wc - w))
        _rect(m, y, x, h, w)
    elif kind == "jog":
        h, w = clamp_rect(rng.randint(6, 9), rng.randint(14, max(14, Wc - 2)))
        jog = rng.choice((2, 2, 3))
        # two overlapping rects, vertical offset `jog` (keeps arms >=5)
        w1 = max(5, w // 2 + rng.randint(-1, 2))
        w2 = w - w1 + 5  # overlap 5 so the neck stays thick
        w2 = max(5, min(w2, w))
        y = rng.randint(0, max(0, Hc - h - jog))
        x = rng.randint(0, max(0, Wc - w))
        _rect(m, y, x, h, w1 + 2)
        _rect(m, y + jog, x + w1 - 5, h, min(Wc - (x + w1 - 5), w2 + 2))
    elif kind == "L":
        # bar + stem, both >=5
        bar_h, bar_w = clamp_rect(rng.randint(5, 7), rng.randint(14, max(14, Wc - 2)))
        stem_w = rng.randint(5, 8)
        stem_h = rng.randint(6, max(6, Hc - bar_h - 1))
        y = rng.randint(0, max(0, Hc - bar_h - stem_h + 5))
        x = rng.randint(0, max(0, Wc - bar_w))
        _rect(m, y, x, bar_h, bar_w)
        # stem under west or east end
        if rng.random() < 0.5:
            _rect(m, y + bar_h - 2, x, stem_h + 2, stem_w)
        else:
            _rect(m, y + bar_h - 2, x + bar_w - stem_w, stem_h + 2, stem_w)
        kind = "L"
    elif kind == "two_ridges":
        h1, w1 = clamp_rect(rng.randint(5, 7), rng.randint(10, max(10, Wc // 2 + 2)))
        h2, w2 = clamp_rect(rng.randint(5, 7), rng.randint(10, max(10, Wc // 2 + 2)))
        gap = 2
        y1 = rng.randint(0, max(0, Hc - h1 - h2 - gap))
        x1 = rng.randint(0, max(0, Wc - w1))
        y2 = y1 + h1 + gap
        if y2 + h2 > Hc:
            y2 = max(0, Hc - h2)
        x2 = rng.randint(0, max(0, Wc - w2))
        _rect(m, y1, x1, h1, w1)
        _rect(m, y2, x2, h2, w2)
    elif kind == "wide_plateau":
        h, w = clamp_rect(rng.randint(8, max(8, Hc - 2)), rng.randint(14, max(14, Wc - 2)))
        y = rng.randint(0, max(0, Hc - h))
        x = rng.randint(0, max(0, Wc - w))
        _rect(m, y, x, h, w)
        # irregular south / north bites of 0 (kept thick by opening)
        if rng.random() < 0.7 and h > 7 and w > 10:
            bite = rng.randint(5, min(8, w // 3))
            if rng.random() < 0.5:
                _rect(m, y, x + rng.randint(3, max(3, w - bite - 3)), 2, bite, False)
            else:
                _rect(m, y + h - 2, x + rng.randint(3, max(3, w - bite - 3)), 2, bite, False)
    elif kind == "stepped":
        # three descending terraces, each >=5, overlapping in x
        h = 5
        w = max(8, min(Wc - 2, rng.randint(10, 16)))
        y = rng.randint(0, max(0, Hc - (h * 2 + 2)))
        x = rng.randint(0, max(0, Wc - w - 4))
        _rect(m, y, x, h, w)
        _rect(m, y + 3, x + rng.randint(3, 6), h, max(5, w - 2))
        _rect(m, y + 6, x + rng.randint(6, 10), h, max(5, w - 4))
    else:  # U
        h, w = clamp_rect(rng.randint(8, 11), rng.randint(12, max(12, Wc - 2)))
        y = rng.randint(0, max(0, Hc - h))
        x = rng.randint(0, max(0, Wc - w))
        _rect(m, y, x, h, w)
        # bite a courtyard from the north, leaving arms and a south bar >=5
        arm = 5
        if w >= 12 and h >= 8:
            _rect(m, y, x + arm, h - 5, w - 2 * arm, False)

    m = _open_min(m, 5, 5)
    if not m.any():
        # fallback: one guaranteed long ridge
        kind = "long_ridge(fallback)"
        h, w = 6, min(Wc, max(16, Wc - 2))
        _rect(m, max(0, (Hc - h) // 2), max(0, (Wc - w) // 2), h, w)
        m = _open_min(m, 5, 5)
    return m, kind


def make_l2_on_l1(l1_tiles: np.ndarray, rng: random.Random,
                  margin: int = 4) -> Tuple[List[Tuple[int, int, int, int]], List[str]]:
    """Place L2 ranges on the L1 plateau (tile coords), with margin.

    Returns a list of (x0, y0, n_n, n_mid) rects in tile coordinates, and kind names.
    L2 size is 10+4*n_n by 12+4*n_mid. Only (n_mid=0 any n_n) or (n_n=0 any n_mid).
    """
    occ = l1_tiles != 0
    if margin > 0:
        # erode
        H, W = occ.shape
        er = occ.copy()
        ys, xs = np.where(occ)
        # a cell stays if all cells in a (2*margin+1) window that are... use simple
        from numpy.lib.stride_tricks import sliding_window_view
        # slower but fine: dilate the empty
        empty = ~occ
        dil = empty.copy()
        for y, x in zip(*np.where(empty)):
            dil[max(0, y - margin): min(H, y + margin + 1),
                max(0, x - margin): min(W, x + margin + 1)] = True
        plateau = occ & ~dil
    else:
        plateau = occ
    if plateau.sum() < 80:
        # relax margin
        return make_l2_on_l1(l1_tiles, rng, margin=max(0, margin - 2)) if margin > 0 else ([], [])

    ys, xs = np.where(plateau)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    ph, pw = y1 - y0, x1 - x0
    placed: List[Tuple[int, int, int, int]] = []
    kinds: List[str] = []
    # every map must have at least one L2 cap (no empty Layer 2)
    n_caps = 1 if rng.random() < 0.55 else (2 if rng.random() < 0.75 else 3)
    n_caps = max(1, n_caps)

    def fits(tx, ty, n_n, n_mid):
        w, h = 10 + 4 * n_n, 12 + 4 * n_mid
        if tx < 0 or ty < 0 or tx + w > l1_tiles.shape[1] or ty + h > l1_tiles.shape[0]:
            return False
        # require most of the L2 N-band + body (not the hanging S cliff) to sit on plateau
        body_h = 3 + 4 * n_mid  # N + mid; S may hang south
        region = plateau[ty: ty + body_h, tx: tx + w]
        if region.size == 0:
            return False
        return region.mean() >= 0.75

    for k in range(n_caps):
        mode = "ridge" if rng.random() < 0.7 else "peak"
        ok = False
        for _try in range(40):
            if mode == "ridge":
                max_nn = max(0, (pw - 10) // 4)
                if max_nn < 1:
                    mode = "peak"
                    continue
                n_n = rng.randint(1, max_nn)
                n_mid = 0
                kind = "l2_ridge"
            else:
                n_n = 0
                max_nm = max(0, (ph - 12) // 4)
                n_mid = rng.randint(0, max_nm) if max_nm else 0
                kind = "l2_peak"
            w, h = 10 + 4 * n_n, 12 + 4 * n_mid
            if w > pw or 3 + 4 * n_mid > ph:
                continue
            tx = rng.randint(x0, max(x0, x1 - w))
            # sit the L2 south tip on/near L1's south (S may cover L1's south face)
            l1ys = np.where(l1_tiles != 0)[0]
            l1_ymax = int(l1ys.max()) + 1 if l1ys.size else y0 + h
            ty_hi = max(y0, min(y1 - (3 + 4 * n_mid), l1_ymax - h + 1))
            if ty_hi < y0:
                continue
            ty_pref = int(np.clip(l1_ymax - h, y0, ty_hi))
            ty = ty_pref
            if not fits(tx, ty, n_n, n_mid):
                # fall back to a random in-range row
                found_ty = None
                for ty_try in range(ty_pref, y0 - 1, -1):
                    if fits(tx, ty_try, n_n, n_mid):
                        found_ty = ty_try
                        break
                if found_ty is None:
                    continue
                ty = found_ty
            # gap vs already placed
            clash = False
            for px, py, pnn, pnm in placed:
                pw_, ph_ = 10 + 4 * pnn, 12 + 4 * pnm
                if not (tx + w + 2 <= px or px + pw_ + 2 <= tx or ty + h + 2 <= py or py + ph_ + 2 <= ty):
                    clash = True
                    break
            if clash:
                continue
            placed.append((tx, ty, n_n, n_mid))
            kinds.append(kind)
            ok = True
            break
        if not ok:
            kinds.append("l2_unplaced")
    if not placed:
        # force a cap: try shrinking width, then a 10x12 peak, relax coverage
        candidates = []
        max_nn = max(0, (pw - 10) // 4)
        for n_n in range(max_nn, -1, -1):
            candidates.append((n_n, 0, "l2_ridge_forced" if n_n else "l2_peak_forced"))
        if (0, 0, "l2_peak_forced") not in candidates:
            candidates.append((0, 0, "l2_peak_forced"))
        orig_fits = fits

        def fits_relaxed(tx, ty, n_n, n_mid, need=0.45):
            w, h = 10 + 4 * n_n, 12 + 4 * n_mid
            if tx < 0 or ty < 0 or tx + w > l1_tiles.shape[1] or ty + 3 + 4 * n_mid > l1_tiles.shape[0]:
                return False
            body_h = 3 + 4 * n_mid
            region = plateau[ty: ty + body_h, tx: tx + w]
            return region.size > 0 and float(region.mean()) >= need

        for need in (0.75, 0.5, 0.3):
            found = False
            for n_n, n_mid, kind in candidates:
                w, h = 10 + 4 * n_n, 12 + 4 * n_mid
                best = None
                best_cov = -1.0
                ty_hi = max(y0, min(l1_tiles.shape[0] - (3 + 4 * n_mid), y1 - 1))
                tx_hi = max(x0, l1_tiles.shape[1] - w)
                for ty in range(0, max(1, l1_tiles.shape[0] - (3 + 4 * n_mid) + 1)):
                    for tx in range(0, max(1, l1_tiles.shape[1] - w + 1)):
                        if not fits_relaxed(tx, ty, n_n, n_mid, need):
                            continue
                        body_h = 3 + 4 * n_mid
                        cov = float(plateau[ty: ty + body_h, tx: tx + w].mean())
                        if cov > best_cov:
                            best_cov = cov
                            best = (tx, ty, n_n, n_mid, kind)
                if best is not None:
                    tx, ty, n_n, n_mid, kind = best
                    placed.append((tx, ty, n_n, n_mid))
                    kinds.append(kind)
                    found = True
                    break
            if found:
                break
    return placed, kinds


# ---------------------------------------------------------------------------
# generate a map
# ---------------------------------------------------------------------------

DEFAULT_SIZE = (80, 52)  # tiles (W, H) — large enough for long ranges
EDGE_MARGIN = 3


def generate(cat: Catalog, seed: int, size: Tuple[int, int] = DEFAULT_SIZE, model=None,
             floor_rule: bool = True, feather_l1: bool = True, south_rule: bool = True,
             l1_only: bool = False) -> dict:
    # Shape/placement stream is independent of part-picking so a seed keeps the
    # same coarse mask and cap position when stamp rules change.
    rng = random.Random(int(seed))
    rng_p = random.Random(int(seed) + 1_000_003)
    W, H = size
    l1 = np.zeros((H, W), dtype=np.int64)
    l2 = np.zeros((H, W), dtype=np.int64)
    missing: Counter = Counter()
    # coarse grid for L1: pitch 2, leave tile margin
    Wc = (W - 2 * EDGE_MARGIN) // 2
    Hc = (H - 2 * EDGE_MARGIN) // 2
    mask, kind = make_l1_mask(rng, Hc, Wc)
    ox, oy = EDGE_MARGIN, EDGE_MARGIN
    stamp_l1_mask(l1, cat.pools["l1"], mask, ox, oy, rng_p, missing)
    # Place L2 from the stamped L1 occupancy *before* U-notch hole-fills so
    # the cap position stays stable when stamp rules change.
    # L2 on the plateau (layer 2 only; L1 stays complete underneath)
    # l1_only (round 8): base mountain only, no L2 caps, so nothing on L1 depends on an L2 cap
    caps, l2_kinds = ([], []) if l1_only else make_l2_on_l1(l1, rng, margin=4)
    floors = []
    octs: List[Tuple[int, int, int]] = []
    rects: List[Tuple[int, int, int]] = []
    rng_f = random.Random(int(seed) + 2_000_003)
    for (tx, ty, n_n, n_mid) in caps:
        if n_n >= 1 and n_mid == 0 and stamp_l2_octagon(l2, cat, tx, ty, n_n):
            missing["l2:octagon_cap"] += 1
            octs.append((tx, ty - 1, 10 + 4 * n_n))
        else:
            stamp_l2_rect(l2, cat.pools["l2"], tx, ty, n_n, n_mid, rng_p, missing, ovr=cat.ovr)
            _paint_l2_cap_top(l2, tx, ty, n_n, n_mid, cat.walkable_l2)
            rects.append((tx, ty + 3 + 4 * n_mid, 10 + 4 * n_n))
        floors.append((tx, ty, n_n, n_mid, 2))
        # some 3-floor caps: extra cap + band/connector stacked on this one,
        # still on layer 2, inset on E/N/W, south face sitting on the lower band.
        if n_n >= 3 and rng_f.random() < 0.3:
            n_n3 = max(1, n_n - 2)
            n_mid3 = 0
            w3 = 10 + 4 * n_n3
            # inset 4 tiles each side (one L2 N unit); sit the upper south
            # face on the lower N/mid band when there is room, else same north.
            tx3 = tx + (10 + 4 * n_n - w3) // 2
            if n_mid >= 3:
                ty3 = ty + 4 * n_mid - 9
            else:
                ty3 = ty
            if ty3 >= 0 and tx3 >= 0 and tx3 + w3 <= l2.shape[1] and ty3 + 12 <= l2.shape[0]:
                if n_n3 >= 1 and stamp_l2_octagon(l2, cat, tx3, ty3, n_n3):
                    missing["l2:octagon_cap"] += 1
                    octs.append((tx3, ty3 - 1, 10 + 4 * n_n3))
                else:
                    stamp_l2_rect(l2, cat.pools["l2"], tx3, ty3, n_n3, n_mid3, rng_p, missing, ovr=cat.ovr)
                    _paint_l2_cap_top(l2, tx3, ty3, n_n3, n_mid3, cat.walkable_l2)
                    rects.append((tx3, ty3 + 3 + 4 * n_mid3, 10 + 4 * n_n3))
                floors.append((tx3, ty3, n_n3, n_mid3, 3))
                if l2_kinds:
                    l2_kinds = list(l2_kinds) + ["l3_cap"]
                missing["l2:3floor_cap"] += 1

    _apply_l1_unotch(l1, mask, ox, oy, cat, missing)
    _paint_walkable(l1, cat.walkable_l1, only={15, 16, 101})
    # round-4 hand fixes (concave junctions / V-notches / inner corners), replayed on L1
    l1_pre = l1.copy() if model is not None else None
    n_l1_patches = apply_l1_patches(l1, cat.l1_patches, cat.walkable_l1)
    n_l1_patches += apply_l1_patches(l1, cat.l1_patches_r10, cat.walkable_l1)
    n_l1_model = 0
    if model is not None:
        # optional learned next-tile pass (GDC-8). Rules stay hard: exact patch replays win,
        # the model only touches cells outside them and only with legal, already-seen swaps.
        from . import main_model as mmod
        fired = mmod.norm_ids(l1) != mmod.norm_ids(l1_pre)
        cand, _n = mmod.correct_l1(l1_pre, model, trio=cat.walkable_l1,
                                   frozen=mmod._dilate(fired), legal_ref=l1)
        take = (cand != l1_pre) & ~fired
        l1[take] = cand[take]
        n_l1_model = int(take.sum())
    # octagon cap fills use the 3-wide walkable phase too
    _paint_walkable(l2, cat.walkable_l2, only=set(cat.walkable_l2))
    # floor rule: L2 floor meets L1 floor -> 45 deg connector, then validate
    if floor_rule:
        floor_rep = connect_floor_diagonals(l1, l2, octs, cat, rects)
        # round-6: his feathering of the leftover square steps / cleared strips (stored-id patches)
        touched = np.zeros(l2.shape, dtype=bool)
        floor_rep["feather_patches"] = apply_l2_patches(l2, cat.l2_patches, cat.walkable_l2, touched)
        # round-7: L1 wave bands continue into the L2 wall foot (L1 art painted on layer 2)
        if feather_l1 and cat.foot_templates and int(seed) not in R6_HAND_FIXED_SEEDS:
            floor_rep["feather_l1"] = apply_foot_templates(l1, l2, cat, octs, touched)
        else:
            floor_rep["feather_l1"] = dict(feet=0, cells=0, W=0, E=0, unresolved=0, unresolved_cells=[], done=[])
        if feather_l1 and (cat.bump_templates or cat.fixed_seeds) and int(seed) not in R6_HAND_FIXED_SEEDS:
            floor_rep["bump"] = apply_bump_templates(l1, l2, cat, octs, rects, seed)
        else:
            floor_rep["bump"] = dict(templates=0, cells=0, done=[], verbatim=0)
        if (south_rule and feather_l1 and int(seed) not in R6_HAND_FIXED_SEEDS
                and int(seed) not in cat.fixed_seeds):
            # caps an exact template already fired on: foot done = (id, x0, y0), bump done = (id, kind, x0, y0)
            prior = [(int(d[1]), int(d[2])) for d in floor_rep["feather_l1"].get("done", [])]
            prior += [(int(d[2]), int(d[3])) for d in floor_rep["bump"].get("done", [])]
            floor_rep["south"] = apply_south_templates(l1, l2, cat, octs, rects, prior)
        else:
            floor_rep["south"] = dict(templates=0, cells=0, done=[], caps=0)
        floor_rep["bands"] = l2_band_stats(l2)
    else:
        floor_rep = connect_floor_diagonals(l1.copy(), l2.copy(), [], cat, [])
        floor_rep["rule_off"] = True
        floor_rep["feather_patches"] = 0
        floor_rep["feather_l1"] = dict(feet=0, cells=0, W=0, E=0, unresolved=0, unresolved_cells=[], done=[])
    l1_cells = int((l1 != 0).sum())
    l2_cells = int((l2 != 0).sum())
    # L2 off-plateau (body only is already constrained; count any L2 on empty L1)
    l2_off = int(((l2 != 0) & (l1 == 0)).sum())
    # "red" = we do not invent tiles; leftover is just empty grass, not a red cell.
    # Report inner/missing as metadata instead.
    red_l1 = 0
    red_l2 = 0
    # hard fail: almost empty, or L2 mostly off the plateau
    hard = l1_cells < 80 or l2_cells == 0 or (l2_cells > 0 and l2_off / max(1, l2_cells) > 0.45)
    # score: lower is better (evolve sorts ascending)
    # reward large elongated L1, some L2, penalize hard, off, missing
    aspect = 1.0
    ys, xs = np.where(l1 != 0)
    if len(xs) > 0:
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        aspect = max(bw, bh) / max(1, min(bw, bh))
    missing_n = sum(missing.values())
    score = (
        -0.015 * l1_cells
        - 0.008 * l2_cells
        - 1.5 * min(aspect, 6.0)
        - 0.8 * len(caps)
        + 4.0 * (1 if hard else 0)
        + 0.02 * l2_off
        + 0.01 * missing_n
    )
    return {
        "seed": int(seed),
        "l1": l1,
        "l2": l2,
        "l1_mask": l1 != 0,
        "l2_mask": l2 != 0,
        "l1_shape": kind,
        "l2_shapes": l2_kinds,
        "l2_caps": len(caps),
        "l1_cells": l1_cells,
        "l2_cells": l2_cells,
        "l2_off": l2_off,
        "red": 0,
        "red_l1": red_l1,
        "red_l2": red_l2,
        "run_violations": 0,
        "hard_fail": bool(hard),
        "score": round(float(score), 3),
        "missing": dict(missing),
        "aspect": round(float(aspect), 2),
        "l1_patches": int(n_l1_patches),
        "l1_model_changes": int(n_l1_model),
        "floor": floor_rep,
        "oct_caps": [tuple(int(v) for v in o) for o in octs],
        "rect_caps": [tuple(int(v) for v in r) for r in rects],
    }


def selftest(cat: Catalog) -> dict:
    """Reconstruct L2 #00 and L1 #03 (tight corners) from atomic parts."""
    rng = random.Random(0)
    missing: Counter = Counter()
    # L2 #00 is 10x12 at n_n=0, n_mid=0. Use first (canonical) part of each role,
    # not a random variant.
    pools_l2 = {k: (v[:1] if v else v) for k, v in cat.pools["l2"].items()}
    dst = np.zeros((12, 10), dtype=np.int64)
    stamp_l2_rect(dst, pools_l2, 0, 0, 0, 0, rng, missing)
    truth = next(p.ids for p in cat.l2 if p.role == "assembly (full cap)")
    l2_ok = truth.shape == dst.shape and np.array_equal(truth, dst)

    pools_l1 = {k: (v[:1] if v else v) for k, v in cat.pools["l1"].items()}
    dst1 = np.zeros((10, 10), dtype=np.int64)
    # for an exact #03 match, do NOT plug the built-in corner hole
    # so call the pieces directly
    p = pools_l1
    stamp(dst1, p["NW"][0], 0, 0)
    stamp(dst1, p["NE"][0], 0, 5)
    stamp(dst1, p["SW"][0], 4, 0)
    stamp(dst1, p["SE"][0], 4, 6)
    stamp(dst1, p["S"][0], 5, 4)
    truth1 = next(p.ids for p in cat.l1 if p.role == "assembly (hole)")
    l1_ok = truth1.shape == dst1.shape and np.array_equal(truth1, dst1)
    # #04 frame: W/E + corners (ignore plus-hole zeros in the middle)
    dst4 = np.zeros((12, 10), dtype=np.int64)
    stamp_l1_rect(dst4, pools_l1, 0, 0, 0, 1, rng, Counter())
    # compare only the frame tiles that #04 actually painted
    t4 = next(p.ids for p in cat.l1 if p.role == "assembly (plus-hole)")
    # #04 is 13 tall (extra painted tip); compare first 12 rows where t4 nonempty
    t4c = t4[:12]
    frame_ok = t4c.shape == dst4.shape
    if frame_ok:
        nz = t4c != 0
        frame_ok = bool(np.array_equal(t4c[nz], dst4[nz]))
    return {
        "l2_00_exact": bool(l2_ok),
        "l1_03_exact": bool(l1_ok),
        "l1_04_frame": bool(frame_ok),
        "l2_00_mismatch": int((truth != dst).sum()) if truth.shape == dst.shape else -1,
        "l1_03_mismatch": int((truth1 != dst1).sum()) if truth1.shape == dst1.shape else -1,
    }


# ---------------------------------------------------------------------------
# evolve / contact
# ---------------------------------------------------------------------------

COLS = [
    "rank", "seed", "score", "hard_fail", "red", "red_l1", "red_l2",
    "l1_cells", "l2_cells", "l2_caps", "l2_off", "aspect", "l1_shape", "l2_shapes",
]


def _grid_contact(items: List[dict], out: Path, cols: int = 6) -> None:
    ims = []
    for m in items:
        p = m.get("png")
        if p and Path(p).is_file():
            ims.append((m, Image.open(p).convert("RGB")))
    if not ims:
        return
    n = len(ims)
    cols = min(cols, n)
    rows = (n + cols - 1) // cols
    tw = 320
    th = int(tw * ims[0][1].height / max(1, ims[0][1].width))
    header = 36
    sheet = Image.new("RGB", (tw * cols, (th + header) * rows), (28, 28, 28))
    d = ImageDraw.Draw(sheet)
    font = _font(11)
    for i, (m, im) in enumerate(ims):
        r, c = divmod(i, cols)
        x, y = c * tw, r * (th + header)
        sheet.paste(im.resize((tw, th), Image.Resampling.NEAREST), (x, y + header))
        d.text(
            (x + 4, y + 2),
            "#{} s{}  {:.1f}  {}".format(i + 1, m["seed"], m["score"], m.get("l1_shape", "")),
            fill=(255, 255, 255), font=font,
        )
        d.text(
            (x + 4, y + 16),
            "L1 {} L2 {} caps {} asp {}".format(
                m["l1_cells"], m["l2_cells"], m["l2_caps"], m.get("aspect", "")
            ),
            fill=(190, 190, 190), font=font,
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)


def evolve(root, out_dir: Path, round_n: int = 2, n: int = 30, keep: int = 3,
           width: int = DEFAULT_SIZE[0], height: int = DEFAULT_SIZE[1],
           seed0: int = 4000, contact_copy: Optional[Path] = None, model=None, tag: str = "") -> dict:
    cat = build_catalog(root)
    out_dir = Path(out_dir)
    rdir = out_dir / "round{}{}".format(round_n, tag)
    rdir.mkdir(parents=True, exist_ok=True)
    gens = []
    rows = []
    all_missing: Counter = Counter()
    for i in range(n):
        seed = int(seed0) + i
        g = generate(cat, seed, (width, height), model=model)
        gens.append(g)
        all_missing.update(g["missing"])
        rows.append({k: g[k] for k in (
            "seed", "score", "hard_fail", "red", "red_l1", "red_l2",
            "l1_cells", "l2_cells", "l2_caps", "l2_off", "aspect",
            "l1_shape", "l2_shapes",
        )})
        fl = g["floor"]
        rows[-1].update(floor_detected=fl["detected"], floor_square_before=fl["square_steps_before"],
                        floor_connectors=fl["connectors"], floor_fixed=fl["fixed"],
                        floor_unresolved=fl["unresolved"], floor_feather=fl.get("feather_patches", 0),
                        feather_l1_feet=fl["feather_l1"]["feet"], feather_l1_cells=fl["feather_l1"]["cells"],
                        feather_l1_unresolved=fl["feather_l1"]["unresolved"])
        print("seed {} score {} l1 {} l2 {} caps {} off {} asp {} {} fail {}".format(
            seed, g["score"], g["l1_cells"], g["l2_cells"], g["l2_caps"],
            g["l2_off"], g["aspect"], g["l1_shape"], g["hard_fail"],
        ), flush=True)
    rows.sort(key=lambda m: (m["hard_fail"], m["score"]))
    for i, m in enumerate(rows):
        m["rank"] = i + 1
    clean = [m for m in rows if not m["hard_fail"]]
    top = (clean or rows)[:keep]
    by_seed = {g["seed"]: g for g in gens}
    # write ALL seeds
    for m in rows:
        g = by_seed[m["seed"]]
        ase_p = rdir / "seed{}.aseprite".format(m["seed"])
        png_p = rdir / "seed{}.png".format(m["seed"])
        mg.write_ase(ase_p, cat.ase, g["l1"], g["l2"])
        mg.render_layers(cat.ase, g["l1"], g["l2"], scale=2, mark_red=False).save(png_p)
        m["png"] = str(png_p)
        m["aseprite"] = str(ase_p)
    # contacts: all 30, plus a top-3 strip inside the round dir
    _grid_contact(rows, rdir / "contact_sheet.png", cols=6)
    top_items = [m for m in rows if m["seed"] in {t["seed"] for t in top}]
    top_items.sort(key=lambda m: m["rank"])
    _grid_contact(top_items, rdir / "contact_top.png", cols=3)
    if contact_copy:
        _grid_contact(rows, Path(contact_copy), cols=6)
    with open(rdir / "scores.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        wr.writeheader()
        wr.writerows({k: (m[k] if k != "l2_shapes" else (
            ",".join(m[k]) if isinstance(m[k], list) else m[k]
        )) for k in COLS} for m in rows)
    serial = []
    for m in rows:
        d = {k: m[k] for k in COLS if k in m}
        if isinstance(d.get("l2_shapes"), list):
            d["l2_shapes"] = ",".join(d["l2_shapes"])
        for k in ("floor_detected", "floor_square_before", "floor_connectors", "floor_fixed", "floor_unresolved",
                  "floor_feather", "feather_l1_feet", "feather_l1_cells", "feather_l1_unresolved"):
            d[k] = m.get(k)
        d["png"] = m.get("png")
        d["aseprite"] = m.get("aseprite")
        d["missing"] = by_seed[m["seed"]]["missing"]
        serial.append(d)
    (rdir / "scores.json").write_text(json.dumps(serial, indent=1))
    summary = {
        "n": n,
        "keep": keep,
        "size": [width, height],
        "seed0": seed0,
        "zero_red": n,  # assembler only stamps his tiles
        "no_hard_fail": sum(1 for m in rows if not m["hard_fail"]),
        "floor": {k: sum(m.get(k, 0) for m in rows) for k in (
            "floor_detected", "floor_square_before", "floor_connectors", "floor_fixed", "floor_unresolved",
            "floor_feather", "feather_l1_feet", "feather_l1_cells", "feather_l1_unresolved")},
        "top": [m["seed"] for m in top],
        "top_shapes": [by_seed[m["seed"]]["l1_shape"] for m in top],
        "missing_cases": dict(all_missing),
        "selftest": selftest(cat),
    }
    (rdir / "summary.json").write_text(json.dumps(summary, indent=1))
    (rdir / "missing_bitmasks.json").write_text(json.dumps({
        "note": "4-neighbor masks handled vs fallback. Inner corners are 8-neighbor (mask 15 + empty diagonal).",
        "handled": {
            "15": "fill (L1). L2 has no fill part.",
            "14": "N edge (repeat along the wall)",
            "13": "E edge",
            "11": "S face",
            "7": "W edge",
            "6": "NW outer corner",
            "12": "NE outer corner",
            "3": "SW outer corner",
            "9": "SE outer corner",
        },
        "missing_or_fallback": {
            "inner_* (mask 15 + empty diagonal)": "no standalone 90-deg inner part (inner corners exist only inside assemblies #03/#04 and L2 #24). L1 #30/#31 are 45-cut inner N corners, not used for 90-deg bends. Fallback: fill (L1) or leave (L2).",
            "10 thin E-W, 5 thin N-S, 1/2/4/8 endcaps, 0 isolated": "avoided by min run 5x5 (L1) / min 10x12 (L2). If a generated mask still had one, the run was skipped.",
            "l2 interior fill": "no pitch-4 fill part in the catalog. Fallback: only generate wide ridges (n_mid=0) or 10-wide tall peaks (n_n=0) so W/E or N/S close the interior.",
            "45-degree / bent / stair parts": "present in the catalog but not in the 4-neighbor table; not stamped (would need a diagonal assembler). Listed on the previews.",
        },
        "counts_this_round": dict(all_missing),
    }, indent=1))
    appr = rdir / "approvals.json"
    if not appr.exists():
        appr.write_text(json.dumps({
            "how": "per-layer verdicts: set l1/l2 to approve or reject.",
            "maps": {"seed{}".format(m["seed"]): {"l1": "pending", "l2": "pending"} for m in rows},
        }, indent=1))
    print("wrote {}".format(rdir), flush=True)
    print("top {}".format(summary["top"]), flush=True)
    print("missing {}".format(dict(all_missing)), flush=True)
    return summary


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mappie-parts")
    sub = p.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("preview")
    pp.add_argument("--root", type=Path, default=None)
    pp.add_argument("--out-l1", type=Path, default=Path("/workspace/mappie/main_parts_l1.png"))
    pp.add_argument("--out-l2", type=Path, default=Path("/workspace/mappie/main_parts_l2.png"))
    pf = sub.add_parser("floor-check", help="validate L1/L2 floor junctions in a round folder")
    pf.add_argument("--round-dir", type=Path, required=True)
    pt = sub.add_parser("selftest")
    pt.add_argument("--root", type=Path, default=None)
    pe = sub.add_parser("evolve")
    pe.add_argument("--root", type=Path, default=None)
    pe.add_argument("--out", type=Path, default=Path.home() / "Desktop" / "mappie-eval-main")
    pe.add_argument("--round", type=int, default=2)
    pe.add_argument("--tag", default="", help="suffix for the round folder, e.g. b -> round7b")
    pe.add_argument("--n", type=int, default=30)
    pe.add_argument("--keep", type=int, default=3)
    pe.add_argument("--width", type=int, default=DEFAULT_SIZE[0])
    pe.add_argument("--height", type=int, default=DEFAULT_SIZE[1])
    pe.add_argument("--seed0", type=int, default=4000)
    pe.add_argument("--contact", type=Path, default=None)
    pe.add_argument("--model", type=Path, default=None,
                    help="optional learned L1 next-tile model (.npz from main_model train)")
    pe.add_argument("--model-tau", type=float, default=None,
                    help="override the model's confidence gate (default: value stored in the .npz)")
    args = p.parse_args(argv)
    if args.cmd == "preview":
        cat = build_catalog(args.root)
        write_previews(cat, args.out_l1, args.out_l2)
        print("wrote {} {}".format(args.out_l1, args.out_l2))
        print("L1 parts:")
        for p_ in cat.l1:
            print("  #{:02d} {:>2}x{:<2} @({:>2},{:>2}) n={:<3} {}".format(
                p_.index, p_.w, p_.h, p_.x, p_.y, p_.n, p_.role))
        print("L2 parts:")
        for p_ in cat.l2:
            print("  #{:02d} {:>2}x{:<2} @({:>2},{:>2}) n={:<3} {}".format(
                p_.index, p_.w, p_.h, p_.x, p_.y, p_.n, p_.role))
        print("selftest", json.dumps(selftest(cat)))
        return 0
    if args.cmd == "floor-check":
        from tilemap_generator.ase_tilemap import place_tilemap
        tot = Counter()
        for f in sorted(Path(args.round_dir).glob("seed*.aseprite")):
            a = read(f)
            l1_ = place_tilemap(a, "Layer 1")
            try:
                l2_ = place_tilemap(a, "Layer 2")
            except Exception:       # layer-1-only files (round 8) have no Layer 2
                l2_ = np.zeros_like(l1_)
            js = floor_junctions(l1_, l2_)
            sq = [j for j in js if j["kind"] == "wall_foot" and _square_step(l2_, j["cells"])]
            kinds = Counter(j["kind"] for j in js)
            print("{} junctions {} (wall_foot {}, wing {}, n_rim {})  square steps left {}".format(
                f.stem, len(js), kinds["wall_foot"], kinds["wing"], kinds["n_rim"], len(sq)))
            sg = south_gaps(l1_, l2_)
            print("    south: square_wall_foot {}  south_row_on_grass {}  wing_ok {}".format(
                len(sg["square_wall_foot"]), len(sg["south_row_on_grass"]), len(sg["wing_ok"])))
            tot["south_square_wall_foot"] += len(sg["square_wall_foot"])
            tot["south_row_on_grass"] += len(sg["south_row_on_grass"])
            tot["junctions"] += len(js)
            tot["square_steps_left"] += len(sq)
        print("TOTAL", dict(tot))
        return 0
    if args.cmd == "selftest":
        cat = build_catalog(args.root)
        print(json.dumps(selftest(cat), indent=1))
        return 0
    if args.cmd == "evolve":
        model = None
        if args.model:
            from . import main_model as mmod
            model = mmod.load_model(args.model)
            if args.model_tau is not None:
                model["tau"] = args.model_tau
        evolve(args.root, args.out, args.round, args.n, args.keep,
               args.width, args.height, args.seed0, args.contact, model=model, tag=args.tag)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
