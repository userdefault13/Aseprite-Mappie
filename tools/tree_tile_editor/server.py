#!/usr/bin/env python3
"""Mappie Tree Lab — Flask workspace for authored tree stamps + MAP QA."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]  # Aseprite-Mappie worktree root
STATIC = ROOT / "static"
LEARNED = ROOT / "learned_remap.json"
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
COMPOSE_PNG = OUT / "compose.png"
COMPOSE_PRINT = OUT / "compose_print.png"
MAP_PREVIEW = OUT / "map_preview.png"

sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(ROOT))

import packer as tree_packer  # noqa: E402
import builder as stamp_builder  # noqa: E402

# 2x2 configs: N slot, S slot, (dy,dx) from N→S on hex lattice
CONFIGS = {
    "FOUR": {
        "label": "TL TR / BL BR  (4 trees)",
        "n_slot": "TL",
        "s_slot": "BR",
        "dy": 5,
        "dx": 3,
        "mode": "four",
    },
    "FOUR_GF": {
        "label": "TL TR / BL BR  (4 trees GAP_FRONT)",
        "n_slot": "TL",
        "s_slot": "BR",
        "dy": 6,
        "dx": 3,
        "mode": "four",
    },
    "TR_BL": {
        "label": "TR=N · BL=S  (SW)",
        "n_slot": "TR",
        "s_slot": "BL",
        "dy": 5,
        "dx": -3,
    },
    "TR_BL_GF": {
        "label": "TR=N · BL=S  (SW GAP_FRONT)",
        "n_slot": "TR",
        "s_slot": "BL",
        "dy": 6,
        "dx": -3,
    },
    "TL_BR": {
        "label": "TL=N · BR=S  (SE)",
        "n_slot": "TL",
        "s_slot": "BR",
        "dy": 5,
        "dx": 3,
    },
    "TL_BR_GF": {
        "label": "TL=N · BR=S  (SE GAP_FRONT)",
        "n_slot": "TL",
        "s_slot": "BR",
        "dy": 6,
        "dx": 3,
    },
    "TR_BR": {
        "label": "TR=N · BR=S  (right col)",
        "n_slot": "TR",
        "s_slot": "BR",
        "dy": 5,
        "dx": 0,
    },
    "MAP": {
        "label": "seed1213 map · master stamps",
        "n_slot": "TL",
        "s_slot": "BR",
        "dy": 5,
        "dx": 3,
        "mode": "map",
    },
}

ROW_DX = 6
HH, HW = 10, 8
PRINTER = "HP_ENVY_Photo_6200_series"

app = Flask(__name__, static_folder=str(STATIC), template_folder=str(ROOT / "templates"))
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True


def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text())
    return default


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")


def overrides_path(cfg: str) -> Path:
    return ROOT / f"overrides_{cfg}.json"


def pair_origins(cfg: dict):
    dy, dx = cfg["dy"], cfg["dx"]
    n_slot, s_slot = cfg["n_slot"], cfg["s_slot"]
    ny_l, nx_l = 0, 0
    sy_l, sx_l = dy, dx
    slots = {"N": (ny_l, nx_l), "S": (sy_l, sx_l)}
    if n_slot == "TR" and s_slot == "BL":
        slots.update({"TL": (0, -ROW_DX), "TR": (0, 0), "BL": (dy, dx), "BR": (dy, 0)})
    elif n_slot == "TL" and s_slot == "BR":
        slots.update({"TL": (0, 0), "TR": (0, ROW_DX), "BL": (dy, 0), "BR": (dy, dx)})
    elif n_slot == "TR" and s_slot == "BR":
        slots.update({"TL": (0, -ROW_DX), "TR": (0, 0), "BL": (dy, -ROW_DX), "BR": (dy, 0)})
    else:
        slots.update({"TL": (0, 0), "TR": (0, ROW_DX), "BL": (dy, 0), "BR": (dy, dx)})
    return slots, (ny_l, nx_l), (sy_l, sx_l)


def map_grid_meta():
    data = load_json(STATIC / "map_grid.json", {})
    return {
        "rows": int(data.get("rows") or 0),
        "cols": int(data.get("cols") or 0),
        "label": data.get("label") or CONFIGS["MAP"]["label"],
        "source": data.get("source") or str(tree_packer.DEFAULT_MAP_ASE),
        "master": data.get("master") or str(tree_packer.DEFAULT_MASTER),
        "counts": data.get("counts") or {},
        "alive": data.get("alive"),
        "nz": data.get("nz"),
        "placements": data.get("placements") or [],
        "keeps": data.get("keeps") or [
            p["keeps"][0] for p in (data.get("placements") or []) if p.get("keeps")
        ],
        "notes": data.get("notes") or tree_packer.repack.__doc__,
    }


def map_grid():
    """Full 120×120 restamped seed1213 Trees grid (click-edit)."""
    data = load_json(STATIC / "map_grid.json", {"rows": 0, "cols": 0, "grid": []})
    rows, cols = int(data.get("rows") or 0), int(data.get("cols") or 0)
    grid = data.get("grid") or []
    overrides = load_json(overrides_path("MAP"), {})
    cells = []
    for gy in range(rows):
        row = grid[gy] if gy < len(grid) else []
        for gx in range(cols):
            tid = int(row[gx]) if gx < len(row) else 0
            key = f"{gy},{gx}"
            if key in overrides:
                tid = int(overrides[key])
            cells.append(
                {
                    "y": gy,
                    "x": gx,
                    "tid": tid,
                    "owner": 1 if tid else 0,
                    "role": "MAP",
                    "oy": gy,
                    "ox": gx,
                    "slot": "MAP",
                    "key": key,
                }
            )
    # Dense grid with overrides applied (for 5×5 hover tip).
    dense = []
    for gy in range(rows):
        row = grid[gy] if gy < len(grid) else []
        out_row = []
        for gx in range(cols):
            key = f"{gy},{gx}"
            tid = int(overrides[key]) if key in overrides else (int(row[gx]) if gx < len(row) else 0)
            out_row.append(tid)
        dense.append(out_row)
    meta = map_grid_meta()
    return {
        "cfg": "MAP",
        "label": meta["label"],
        "n_slot": "MAP",
        "s_slot": "MAP",
        "rows": rows,
        "cols": cols,
        "ny": 0,
        "nx": 0,
        "sy": 0,
        "sx": 0,
        "dy": 0,
        "dx": 0,
        "HH": rows,
        "HW": cols,
        "cells": cells,
        "grid": dense,
        "overrides": overrides,
        "slots": {"MAP": {"y": 0, "x": 0, "h": rows, "w": cols}},
        "cell_px": 8,
        "mode": "map",
        "source": meta["source"],
        "master": meta["master"],
        "counts": meta["counts"],
        "alive": meta["alive"],
        "nz": meta["nz"],
        "placements": meta["placements"],
        "keeps": meta.get("keeps") or [],
        "notes": [
            "Prefer authored sheet stamps over ISO+overlay hacks.",
            "1/2/1 mixed GF+GB shifts north +1 so front KEEP stays.",
            "1N+3S = 1n_2s + authored triple; match before plain 1n_2s.",
            "1-3-3 = single → SE → R2 triple → SW → R3 triple last.",
            "South canopy paints last (sort by southmost KEEP y).",
        ],
        "preview_url": "/out/map_preview.png",
    }


def base_grid(cfg_name: str = "FOUR"):
    if cfg_name == "MAP" or CONFIGS.get(cfg_name, {}).get("mode") == "map":
        return map_grid()
    cfg = CONFIGS[cfg_name]
    iso = load_json(STATIC / "iso_ns.json", [])
    dy, dx = cfg["dy"], cfg["dx"]
    slots, (ny_l, nx_l), (sy_l, sx_l) = pair_origins(cfg)
    pad = 1
    all_origins = list(slots.values()) + [(ny_l, nx_l), (sy_l, sx_l)]
    min_y = min(o[0] for o in all_origins)
    min_x = min(o[1] for o in all_origins)
    max_y = max(o[0] for o in all_origins) + HH
    max_x = max(o[1] for o in all_origins) + HW
    rows = (max_y - min_y) + 2 * pad
    cols = (max_x - min_x) + 2 * pad

    def to_grid(oy, ox):
        return pad + (oy - min_y), pad + (ox - min_x)

    ny, nx = to_grid(ny_l, nx_l)
    sy, sx = to_grid(sy_l, sx_l)

    grid = [[0 for _ in range(cols)] for _ in range(rows)]
    owner = [[0 for _ in range(cols)] for _ in range(rows)]

    def stamp(oy0, ox0, stamp_ids, who):
        for oy in range(HH):
            for ox in range(HW):
                tid = int(stamp_ids[oy][ox])
                if tid <= 0:
                    continue
                grid[oy0 + oy][ox0 + ox] = tid
                owner[oy0 + oy][ox0 + ox] = who

    mode = cfg.get("mode", "pair")
    four_slots = None
    if mode == "four":
        four_slots = {
            "TL": (0, 0),
            "TR": (0, ROW_DX),
            "BL": (dy, 3),
            "BR": (dy, ROW_DX + 3),
        }
        min_y = min(o[0] for o in four_slots.values())
        min_x = min(o[1] for o in four_slots.values())
        max_y = max(o[0] for o in four_slots.values()) + HH
        max_x = max(o[1] for o in four_slots.values()) + HW
        rows = (max_y - min_y) + 2 * pad
        cols = (max_x - min_x) + 2 * pad

        def to_grid(oy, ox):
            return pad + (oy - min_y), pad + (ox - min_x)

        grid = [[0 for _ in range(cols)] for _ in range(rows)]
        owner = [[0 for _ in range(cols)] for _ in range(rows)]
        origins = {name: to_grid(oy, ox) for name, (oy, ox) in four_slots.items()}
        ny, nx = origins["TL"]
        sy, sx = origins["BR"]
        for name, who in (("TL", 1), ("TR", 1), ("BL", 2), ("BR", 2)):
            oy0, ox0 = origins[name]
            stamp(oy0, ox0, iso, who)

        def stamp_owner(gy, gx, painted):
            hits = []
            for name, who in (("TL", 1), ("TR", 1), ("BL", 2), ("BR", 2)):
                oy0, ox0 = origins[name]
                if oy0 <= gy < oy0 + HH and ox0 <= gx < ox0 + HW:
                    hits.append(who)
            if 2 in hits:
                return 2
            if 1 in hits:
                return 1
            return painted

        def role_for(gy, gx):
            for name, who in (("BR", 2), ("BL", 2), ("TR", 1), ("TL", 1)):
                oy0, ox0 = origins[name]
                if oy0 <= gy < oy0 + HH and ox0 <= gx < ox0 + HW:
                    return ("N" if who == 1 else "S"), gy - oy0, gx - ox0, who, name
            return "empty", None, None, 0, None
    else:
        stamp(ny, nx, iso, 1)
        stamp(sy, sx, iso, 2)

        def in_n(gy, gx):
            return ny <= gy < ny + HH and nx <= gx < nx + HW

        def in_s(gy, gx):
            return sy <= gy < sy + HH and sx <= gx < sx + HW

        def stamp_owner(gy, gx, painted):
            sn, ss = in_n(gy, gx), in_s(gy, gx)
            if sn and ss:
                return 2
            if ss:
                return 2
            if sn:
                return 1
            return painted

        def role_for(gy, gx):
            who = stamp_owner(gy, gx, owner[gy][gx])
            if who == 1:
                return "N", gy - ny, gx - nx, 1, cfg["n_slot"]
            if who == 2:
                return "S", gy - sy, gx - sx, 2, cfg["s_slot"]
            return "empty", None, None, 0, None

    overrides = load_json(overrides_path(cfg_name), {})
    for key, tid in overrides.items():
        gy, gx = map(int, key.split(","))
        if 0 <= gy < rows and 0 <= gx < cols:
            grid[gy][gx] = int(tid)
            who = stamp_owner(gy, gx, owner[gy][gx])
            if who:
                owner[gy][gx] = who

    cells = []
    for gy in range(rows):
        for gx in range(cols):
            role, oy, ox, who, slot_name = role_for(gy, gx)
            who = stamp_owner(gy, gx, owner[gy][gx]) if who == 0 else who
            if who == 1 and role == "empty":
                role, oy, ox = "N", gy - ny, gx - nx
            elif who == 2 and role == "empty":
                role, oy, ox = "S", gy - sy, gx - sx
            tid = grid[gy][gx]
            cells.append(
                {
                    "y": gy,
                    "x": gx,
                    "tid": tid,
                    "owner": who,
                    "role": role,
                    "oy": oy,
                    "ox": ox,
                    "slot": slot_name,
                    "key": f"{gy},{gx}",
                }
            )

    slot_boxes = {}
    if mode == "four" and four_slots is not None:
        for name, (oy, ox) in four_slots.items():
            gy, gx = to_grid(oy, ox)
            slot_boxes[name] = {"y": gy, "x": gx, "h": HH, "w": HW}
    else:
        for name, (oy, ox) in slots.items():
            gy, gx = to_grid(oy, ox)
            slot_boxes[name] = {"y": gy, "x": gx, "h": HH, "w": HW}

    return {
        "cfg": cfg_name,
        "label": cfg["label"],
        "n_slot": cfg["n_slot"],
        "s_slot": cfg["s_slot"],
        "rows": rows,
        "cols": cols,
        "ny": ny,
        "nx": nx,
        "sy": sy,
        "sx": sx,
        "dy": dy,
        "dx": dx,
        "HH": HH,
        "HW": HW,
        "cells": cells,
        "overrides": overrides,
        "slots": slot_boxes,
        "cell_px": 56,
        "mode": mode,
    }


def render_compose_png(cfg_name: str = "FOUR") -> Path:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    state = base_grid(cfg_name)
    TW, scale = 8, (2 if state.get("mode") == "map" else 5)
    rows, cols = state["rows"], state["cols"]
    canvas = np.zeros((rows * TW, cols * TW, 4), dtype=np.uint8)
    canvas[:] = (20, 24, 48, 255)

    def blit(tid, py, px):
        if tid <= 0:
            return
        p = STATIC / "tiles" / f"{tid}.png"
        if not p.exists():
            return
        tile = np.asarray(Image.open(p).convert("RGBA"), dtype=np.float32)
        a = tile[..., 3:4] / 255.0
        dst = canvas[py : py + TW, px : px + TW].astype(np.float32)
        out = tile * a + dst * (1.0 - a)
        out[..., 3] = np.maximum(tile[..., 3], dst[..., 3])
        canvas[py : py + TW, px : px + TW] = out.astype(np.uint8)

    for c in state["cells"]:
        blit(int(c["tid"]), c["y"] * TW, c["x"] * TW)

    img = Image.fromarray(canvas, "RGBA").convert("RGB")
    img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    draw = ImageDraw.Draw(img)
    s = TW * scale
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 11)
        font_title = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 18)
    except Exception:
        font = ImageFont.load_default()
        font_title = font
    for r in range(rows + 1):
        draw.line([(0, r * s), (cols * s, r * s)], fill=(255, 255, 255), width=1)
    for c in range(cols + 1):
        draw.line([(c * s, 0), (c * s, rows * s)], fill=(255, 255, 255), width=1)

    if state.get("mode") != "map":
        ny, nx, sy, sx = state["ny"], state["nx"], state["sy"], state["sx"]
        for oy0, ox0, col in ((ny, nx, (255, 0, 220)), (sy, sx, (0, 220, 255))):
            x0, y0 = ox0 * s, oy0 * s
            for t in range(2):
                draw.rectangle(
                    [x0 - t, y0 - t, x0 + HW * s - 1 + t, y0 + HH * s - 1 + t],
                    outline=col,
                )

    ov = set(state["overrides"].keys())
    map_mode = state.get("mode") == "map"
    for c in state["cells"]:
        if map_mode and c["key"] not in ov:
            continue
        tid = int(c["tid"])
        px, py = c["x"] * s + 2, c["y"] * s + 2
        changed = c["key"] in ov
        if tid == 0:
            color = (90, 90, 110)
        elif changed:
            color = (0, 255, 120)
        elif c["owner"] == 2:
            color = (255, 255, 0)
        else:
            color = (255, 180, 255)
        text = str(tid)
        for ddx, ddy in ((-1, 0), (1, 0), (0, -1), (0, 1), (0, 0)):
            draw.text(
                (px + ddx, py + ddy),
                text,
                fill=(0, 0, 0) if (ddx or ddy) else color,
                font=font,
            )

    margin_l, margin_t = 12, 40
    sheet = Image.new(
        "RGB", (img.width + margin_l * 2, img.height + margin_t + 24), (12, 12, 24)
    )
    sheet.paste(img, (margin_l, margin_t))
    d = ImageDraw.Draw(sheet)
    d.text(
        (12, 10),
        f"{state['label']}  overrides={len(ov)}",
        fill=(240, 240, 240),
        font=font_title,
    )
    sheet.save(COMPOSE_PNG)
    print_img = sheet.resize((sheet.width * 2, sheet.height * 2), Image.NEAREST)
    print_img.save(COMPOSE_PRINT)
    return COMPOSE_PRINT


def learn_from_overrides(cfg_name: str = "FOUR") -> dict:
    state = base_grid(cfg_name)
    learned = {
        "cfg": cfg_name,
        "label": state["label"],
        "n_remap": {},
        "s_remap": {},
        "raw_overrides": state["overrides"],
    }
    if state.get("mode") == "map":
        # MAP: persist painted cells + formation snapshot (no N/S remap).
        meta = map_grid_meta()
        learned["map_cells"] = {
            k: int(v) for k, v in sorted(state["overrides"].items())
        }
        learned["n_remap"] = {}
        learned["s_remap"] = {}
        learned["counts"] = meta.get("counts") or {}
        learned["placements"] = meta.get("placements") or []
        learned["source"] = meta.get("source")
        learned["notes"] = state.get("notes") or []
        learned["n_cells"] = len(learned["map_cells"])
    else:
        by_key = {c["key"]: c for c in state["cells"]}
        for key, tid in state["overrides"].items():
            c = by_key.get(key)
            if not c or c["role"] not in ("N", "S") or c["oy"] is None:
                continue
            slot = "n_remap" if c["role"] == "N" else "s_remap"
            learned[slot][f"{c['oy']},{c['ox']}"] = int(tid)
    out = ROOT / f"learned_{cfg_name}.json"
    save_json(out, learned)
    save_json(LEARNED, learned)
    return learned


def envy_print(path: Path) -> str:
    r = subprocess.run(
        [
            "lp",
            "-d",
            PRINTER,
            "-o",
            "fit-to-page",
            "-o",
            "media=Letter",
            "-o",
            "ColorModel=RGB",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    return (r.stdout or r.stderr or "").strip()


@app.get("/")
def index():
    page = request.args.get("page") or "map"
    if page not in ("map", "builder", "stamps", "combos", "learn"):
        page = "map"
    default = request.args.get("cfg") or ("MAP" if page == "map" else "FOUR")
    if default not in CONFIGS:
        default = "FOUR"
    return render_template(
        "index.html",
        configs=CONFIGS,
        default_cfg=default,
        page=page,
    )


@app.get("/api/configs")
def api_configs():
    return jsonify(CONFIGS)


@app.get("/api/grid")
def api_grid():
    cfg = request.args.get("cfg", "FOUR")
    if cfg not in CONFIGS:
        return jsonify({"error": f"unknown cfg {cfg}"}), 400
    return jsonify(base_grid(cfg))


@app.get("/api/tiles")
def api_tiles():
    return jsonify(load_json(STATIC / "tiles_meta.json", {"tile_ids": []}))


@app.get("/api/anatomy")
def api_anatomy():
    """Granular single-tree tile breakdown (mid-canopy complete bands)."""
    path = STATIC / "tree_anatomy.json"
    if not path.exists():
        return jsonify({"ok": False, "error": "tree_anatomy.json missing"}), 404
    return jsonify(load_json(path, {}))


@app.get("/api/stamps")
def api_stamps():
    cat = load_json(STATIC / "stamps_catalog.json", [])
    if not cat or not (STATIC / "stamps").exists():
        try:
            tree_packer.ensure_stamp_assets()
            cat = load_json(STATIC / "stamps_catalog.json", [])
        except Exception as e:
            return jsonify({"error": str(e), "stamps": []}), 500
    return jsonify({"stamps": cat, "n": len(cat)})


@app.get("/api/stamps/<name>")
def api_stamp_detail(name: str):
    path = STATIC / "stamps" / f"{name}_grid.json"
    if not path.exists():
        try:
            tree_packer.ensure_stamp_assets()
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    if not path.exists():
        return jsonify({"error": f"unknown stamp {name}"}), 404
    return jsonify(load_json(path, {}))


@app.post("/api/override")
def api_override():
    data = request.get_json(force=True)
    cfg = data.get("cfg", "FOUR")
    key = data["key"]
    tid = int(data["tid"])
    path = overrides_path(cfg)
    overrides = load_json(path, {})
    if tid < 0:
        overrides.pop(key, None)
    else:
        overrides[key] = tid
    save_json(path, overrides)
    return jsonify({"ok": True, "overrides": overrides})


@app.post("/api/clear")
def api_clear():
    data = request.get_json(force=True) if request.is_json else {}
    cfg = data.get("cfg", "FOUR")
    save_json(overrides_path(cfg), {})
    return jsonify({"ok": True})


@app.post("/api/learn_reprint")
def api_learn_reprint():
    data = request.get_json(force=True) if request.is_json else {}
    cfg = data.get("cfg", "FOUR")
    do_print = bool(data.get("print", True))
    open_preview = bool(data.get("preview", True))
    learned = learn_from_overrides(cfg)
    path = None
    job = None
    if do_print or open_preview:
        path = render_compose_png(cfg)
    if open_preview and path is not None:
        subprocess.run(["open", "-a", "Preview", str(path)], check=False)
    if do_print and path is not None:
        job = envy_print(path)
    return jsonify(
        {"ok": True, "learned": learned, "png": str(path or ""), "print": job}
    )


@app.post("/api/replace_stamp")
def api_replace_stamp():
    """Replace one packed stamp group with another sheet stamp (same origin)."""
    data = request.get_json(force=True) if request.is_json else {}
    try:
        idx = int(data.get("placement_index"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "placement_index required"}), 400
    new_stamp = data.get("new_stamp") or data.get("stamp")
    if not new_stamp:
        return jsonify({"ok": False, "error": "new_stamp required"}), 400
    meta = map_grid_meta()
    ov = load_json(overrides_path("MAP"), {})
    try:
        result = tree_packer.replace_placement_stamp(
            placement_index=idx,
            new_stamp=str(new_stamp),
            master_path=Path(meta["master"]) if meta.get("master") else None,
            map_ase=Path(meta["source"]) if meta.get("source") else None,
            grid_out=STATIC / "map_grid.json",
            preview_out=MAP_PREVIEW,
            overrides=ov,
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    result["preview_url"] = "/out/map_preview.png"
    return jsonify(result)


@app.post("/api/builder/compose")
def api_builder_compose():
    """Compose a stamp from KEEP positions; return preview + borders + overlaps."""
    data = request.get_json(force=True) if request.is_json else {}
    keeps = data.get("keeps") or [[0, 0]]
    apply_joins = data.get("apply_joins", True)
    try:
        parsed = [(int(k[0]), int(k[1])) for k in keeps]
    except (TypeError, ValueError, IndexError):
        return jsonify({"ok": False, "error": "keeps must be [[y,x],…]"}), 400
    if not parsed:
        parsed = [(0, 0)]
    try:
        result = stamp_builder.compose_keeps(parsed, apply_joins=bool(apply_joins))
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify(result)


@app.post("/api/builder/apply_overlap")
def api_builder_apply_overlap():
    """Paint a granular combo into a highlighted overlap zone."""
    data = request.get_json(force=True) if request.is_json else {}
    keeps = data.get("keeps") or [[0, 0]]
    overlap_id = data.get("overlap_id")
    combo_id = data.get("combo_id")
    if not overlap_id or not combo_id:
        return jsonify({"ok": False, "error": "overlap_id and combo_id required"}), 400
    try:
        parsed = [(int(k[0]), int(k[1])) for k in keeps]
    except (TypeError, ValueError, IndexError):
        return jsonify({"ok": False, "error": "keeps must be [[y,x],…]"}), 400
    try:
        result = stamp_builder.apply_overlap_combo(parsed, str(overlap_id), str(combo_id))
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    if not result.get("ok", True) and result.get("error"):
        return jsonify(result), 400
    result["ok"] = True
    return jsonify(result)


@app.get("/api/builder/dirs")
def api_builder_dirs():
    return jsonify({
        "ok": True,
        "dirs": [{"name": n, "dy": dy, "dx": dx} for n, dy, dx in stamp_builder.BORDER_DIRS],
        "note": "GAP_BACK dy=5 neighbors — available border slots around placed trees",
    })


@app.post("/api/shift_stamp")
def api_shift_stamp():
    """Nudge one stamp group up/down/left/right by tile steps."""
    data = request.get_json(force=True) if request.is_json else {}
    try:
        idx = int(data.get("placement_index"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "placement_index required"}), 400
    try:
        dy = int(data.get("dy", 0))
        dx = int(data.get("dx", 0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "dy/dx must be ints"}), 400
    meta = map_grid_meta()
    ov = load_json(overrides_path("MAP"), {})
    try:
        result = tree_packer.shift_placement_stamp(
            placement_index=idx,
            dy=dy,
            dx=dx,
            master_path=Path(meta["master"]) if meta.get("master") else None,
            map_ase=Path(meta["source"]) if meta.get("source") else None,
            grid_out=STATIC / "map_grid.json",
            preview_out=MAP_PREVIEW,
            overrides=ov,
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    result["preview_url"] = "/out/map_preview.png"
    return jsonify(result)


@app.post("/api/paint_builder")
def api_paint_builder():
    """Repaint the map trees with the builder rules."""
    data = request.get_json(force=True) if request.is_json else {}
    map_ase = data.get("map_ase") or data.get("source")
    master = data.get("master")
    try:
        result = tree_packer.paint_with_builder(
            map_ase=Path(map_ase) if map_ase else None,
            master_path=Path(master) if master else None,
            grid_out=STATIC / "map_grid.json",
            preview_out=MAP_PREVIEW,
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    # Old click-edits were fixes for the sheet stamper. Drop them so the
    # builder paint is what the map shows.
    save_json(overrides_path("MAP"), {})
    result["preview_url"] = "/out/map_preview.png"
    return jsonify(result)


@app.post("/api/repack")
def api_repack():
    data = request.get_json(force=True) if request.is_json else {}
    map_ase = data.get("map_ase") or data.get("source")
    master = data.get("master")
    keep_overrides = data.get("keep_overrides", True)
    rebuild_preview = data.get("preview", True)
    ov = load_json(overrides_path("MAP"), {}) if keep_overrides else {}
    try:
        result = tree_packer.repack(
            map_ase=Path(map_ase) if map_ase else None,
            master_path=Path(master) if master else None,
            overrides=ov,
            grid_out=STATIC / "map_grid.json",
            preview_out=MAP_PREVIEW if rebuild_preview else None,
            apply_user_overrides=keep_overrides,
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    # Attach keeps list for sidebar
    data_grid = load_json(STATIC / "map_grid.json", {})
    result["keeps"] = data_grid.get("keeps") or [
        p["keeps"][0] for p in data_grid.get("placements", []) if p.get("keeps")
    ]
    result["preview_url"] = "/out/map_preview.png"
    return jsonify(result)


@app.post("/api/reload_grid")
def api_reload_grid():
    """Re-read map_grid.json and refresh terrain+trees preview."""
    data = request.get_json(force=True) if request.is_json else {}
    meta = map_grid_meta()
    map_ase = data.get("map_ase") or meta.get("source")
    master = data.get("master") or meta.get("master")
    try:
        path = tree_packer.rebuild_preview_from_grid(
            map_ase=Path(map_ase) if map_ase else None,
            master_path=Path(master) if master else None,
            preview_out=MAP_PREVIEW,
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    state = map_grid()
    return jsonify(
        {
            "ok": True,
            "preview_url": "/out/map_preview.png",
            "preview_path": str(path),
            "label": state["label"],
            "counts": state.get("counts"),
            "alive": state.get("alive"),
            "nz": state.get("nz"),
            "source": state.get("source"),
        }
    )


@app.post("/api/map_preview")
def api_map_preview():
    """Rebuild preview only (current grid + overrides applied in compose sense)."""
    data = request.get_json(force=True) if request.is_json else {}
    do_print = bool(data.get("print", False))
    open_preview = bool(data.get("open", True))
    meta = map_grid_meta()
    # Apply MAP overrides onto grid for preview
    import numpy as np

    raw = load_json(STATIC / "map_grid.json", {})
    grid = np.asarray(raw.get("grid") or [], dtype=np.int64)
    ov = load_json(overrides_path("MAP"), {})
    if ov and grid.size:
        grid = tree_packer.apply_overrides(grid, ov)
    try:
        path = tree_packer.rebuild_preview_from_grid(
            map_ase=Path(meta["source"]) if meta.get("source") else None,
            master_path=Path(meta["master"]) if meta.get("master") else None,
            grid=grid,
            preview_out=MAP_PREVIEW,
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    job = None
    if open_preview:
        subprocess.run(["open", "-a", "Preview", str(path)], check=False)
    if do_print:
        from PIL import Image

        print_path = OUT / "map_preview_print.png"
        im = Image.open(path)
        im.resize((im.width * 2, im.height * 2), Image.NEAREST).save(print_path)
        job = envy_print(print_path)
    return jsonify(
        {
            "ok": True,
            "preview_url": "/out/map_preview.png",
            "preview_path": str(path),
            "print": job,
        }
    )


@app.get("/tiles/<path:name>")
def tiles(name: str):
    return send_from_directory(STATIC / "tiles", name)


@app.get("/stamps/<path:name>")
def stamps_static(name: str):
    return send_from_directory(STATIC / "stamps", name)


@app.get("/out/<path:name>")
def out_files(name: str):
    return send_from_directory(OUT, name)


def main():
    for name in CONFIGS:
        p = overrides_path(name)
        if not p.exists():
            save_json(p, {})
    # Ensure stamp PNGs exist for Stamps page
    if not (STATIC / "stamps_catalog.json").exists() or not (STATIC / "stamps").exists():
        try:
            tree_packer.ensure_stamp_assets()
        except Exception as e:
            print(f"stamp assets deferred: {e}")
    if not MAP_PREVIEW.exists() and (STATIC / "map_grid.json").exists():
        try:
            tree_packer.rebuild_preview_from_grid(preview_out=MAP_PREVIEW)
        except Exception as e:
            print(f"map preview deferred: {e}")
    port = int(__import__("os").environ.get("PORT", "8765"))
    print(f"Mappie Tree Lab → http://127.0.0.1:{port}  (tools/tree_tile_editor)")
    print(f"  pages: /?page=map | builder | stamps | combos | learn")
    print(f"  MAP grid: {STATIC / 'map_grid.json'}")
    app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
