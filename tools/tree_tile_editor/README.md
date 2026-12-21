# Tree tile editor

Click-to-edit Flask app for `trees_master_tilemap` tiles (tileset 1) and the seed1213 MAP grid.

## Run

From the worktree root (`Aseprite-Mappie-worktrees/main-tileset`):

```bash
PYTHONPATH=src .venv-torch/bin/python tools/tree_tile_editor/server.py
```

Then open http://127.0.0.1:8765/?cfg=MAP

`PORT` overrides the port (default 8765).

## Layout

- `server.py` — Flask app
- `templates/index.html` — 2×2 combo configs + MAP mode
- `static/tiles/` — PNG tiles 0–90 from `~/Desktop/trees_master_tilemap.aseprite` tileset 1
- `static/map_grid.json` — current 120×120 Trees grid (session; gitignored)
- `overrides_*.json` / `learned_*.json` — click edits (gitignored)
- `out/` — Preview/print compose PNGs (gitignored)

Tileset source: `~/Desktop/trees_master_tilemap.aseprite`.
