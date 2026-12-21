# Mappie Tree Lab

Flask workspace for authored `trees_master` stamps and seed1213 MAP QA.

## Run

From the worktree root (`Aseprite-Mappie-worktrees/main-tileset`):

```bash
PYTHONPATH=src .venv-torch/bin/python tools/tree_tile_editor/server.py
# or: make tree-editor
```

Open http://127.0.0.1:8765/?page=map

`PORT` overrides the port (default 8765).

## Pages

| Page | URL | What |
|------|-----|------|
| Map | `/?page=map` | Terrain+trees preview, click-edit cells, Repack / Reload / Preview / Print |
| Stamps | `/?page=stamps` | All 11 authored sheet stamps + KEEP offsets |
| Combos | `/?page=combos` | 2×2 FOUR / TR_BL / TL_BR / … click editor |
| Learn | `/?page=learn` | Persist MAP cell overrides or combo N/S remaps |

## Layout

- `server.py` — Flask app (Mappie Tree Lab)
- `packer.py` — KEEP hex → authored stamp packer (1-3-3, 1N+3S, 1/2/1 mixed gaps, …)
- `templates/index.html` — multi-page UI
- `static/tiles/` — PNG tiles 0–90 from `~/Desktop/trees_master_tilemap.aseprite` tileset 1
- `static/stamps/` — stamp preview PNGs + per-stamp grids
- `static/stamps_catalog.json` — stamp atlas metadata
- `static/map_grid.json` — current 120×120 Trees grid (session; gitignored)
- `overrides_*.json` / `learned_*.json` — click edits (gitignored)
- `out/` — Preview/print compose + `map_preview.png` (gitignored)

## Packer

`POST /api/repack` rebuilds Trees from KEEP hexes on the world aseprite using sheet stamps:

1. Prefer authored stamps over ISO+overlay hacks
2. 1/2/1 mixed GF+GB → shift north +1
3. 1N+3S = `1n_2s` + authored triple (before plain 1n_2s)
4. 1-3-3 = single → SE → R2 triple → SW → R3 triple last (before 1n_3s)
5. Blit order: southmost KEEP y last

Tileset source: `~/Desktop/trees_master_tilemap.aseprite`.  
Default map aseprite: `~/Desktop/mappie-eval-main/round38_v38_1n2m1s_seed1213/…_v381n2m1s.aseprite`.
