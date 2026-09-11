#!/usr/bin/env python3
"""Extract GotchiCraft POI/walkability sidecars from a Mappie ASCII map."""
from __future__ import annotations
import argparse
import json
from collections import Counter, deque
from pathlib import Path

MARKERS = {
    "S": "townhall_spawn",
    "M": "gold_mine",
    "C": "creep_zone",
    "H": "shop",
    "J": "join_point",
    "D": "dead_end",
    "N": "secret_npc",
}
WALK = {
    "G": True, ".": True, "B": True, "L": True, "R": True, "I": True,
    "~": False, "`": False, "T": False, "F": False, "P": True,
    "S": True, "J": True, "M": True, "H": True, "C": True, "D": True, "N": True,
}


def cluster_centers(cells: list[tuple[int, int]]) -> list[tuple[int, int, int]]:
    remaining = set(cells)
    centers = []
    while remaining:
        start = remaining.pop()
        q = deque([start])
        comp = [start]
        while q:
            x, y = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (x + dx, y + dy)
                if n in remaining:
                    remaining.remove(n)
                    q.append(n)
                    comp.append(n)
        cx = sum(p[0] for p in comp) // len(comp)
        cy = sum(p[1] for p in comp) // len(comp)
        centers.append((cx, cy, len(comp)))
    return centers


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ascii", required=True)
    ap.add_argument("--legend", required=True)
    ap.add_argument("--seed", type=int, default=1001)
    ap.add_argument("--map-mode", default="island")
    args = ap.parse_args()
    ascii_path = Path(args.ascii)
    legend_path = Path(args.legend)
    lines = [ln for ln in ascii_path.read_text().splitlines() if ln]
    h, w = len(lines), len(lines[0])
    legend = json.loads(legend_path.read_text())
    pois = {v: [] for v in MARKERS.values()}
    for y, row in enumerate(lines):
        for x, ch in enumerate(row):
            if ch not in MARKERS:
                continue
            entry = {"x": x, "y": y, "tile": ch, "type": MARKERS[ch]}
            if ch == "S":
                entry["id"] = f"P{len(pois['townhall_spawn'])+1}"
                entry["player"] = len(pois["townhall_spawn"]) + 1
                entry["radius"] = 4
            elif ch == "M":
                entry["id"] = f"G{len(pois['gold_mine'])+1}"
                entry["gold"] = 25000
                entry["radius"] = 2
            elif ch == "C":
                entry["id"] = f"C{len(pois['creep_zone'])+1}"
                entry["radius"] = 2
            pois[MARKERS[ch]].append(entry)

    creep_cells = [(c["x"], c["y"]) for c in pois["creep_zone"]]
    centers = []
    for i, (cx, cy, n) in enumerate(cluster_centers(creep_cells), 1):
        centers.append({"x": cx, "y": cy, "tile": "C", "type": "creep_zone_center", "id": f"CZ{i}", "radius": 2, "cells": n})

    poi_out = {
        "townhall_spawns": pois["townhall_spawn"],
        "gold_mines": pois["gold_mine"],
        "creep_zones": pois["creep_zone"],
        "creep_zone_centers": centers,
        "shops": pois["shop"],
        "join_points": pois["join_point"],
        "dead_ends": pois["dead_end"],
        "secret_npcs": pois["secret_npc"],
        "seed": args.seed,
        "map_mode": args.map_mode,
        "size": {"width": w, "height": h},
        "source": "Aseprite-Mappie ascii_map_gen",
    }
    if pois["townhall_spawn"] and centers:
        s0 = pois["townhall_spawn"][0]
        farthest = max(centers, key=lambda c: (c["x"] - s0["x"]) ** 2 + (c["y"] - s0["y"]) ** 2)
        poi_out["enemy_spawn"] = {**farthest, "type": "enemy_spawn"}
        if pois["dead_ends"]:
            beacon = min(pois["dead_ends"], key=lambda d: (d["x"] - s0["x"]) ** 2 + (d["y"] - s0["y"]) ** 2)
            poi_out["beacon"] = {**beacon, "type": "beacon"}

    stem = ascii_path.with_suffix("")
    # Prefer *.ascii.txt companion
    ascii_out = stem.with_name(stem.name + ".ascii.txt") if not str(ascii_path).endswith(".ascii.txt") else ascii_path
    if ascii_out != ascii_path:
        ascii_out.write_text("\n".join(lines) + "\n")
    stem.with_suffix(".points_of_interest.json").write_text(json.dumps(poi_out, indent=2) + "\n")
    walkability = {
        "by_symbol": {k: WALK.get(k, True) for k in legend},
        "by_tile_id": {str(tid): WALK.get(ch, True) for ch, tid in legend.items()},
        "source": {k: "mappie_default" for k in legend},
    }
    stem.with_suffix(".walkability.json").write_text(json.dumps(walkability, indent=2) + "\n")
    stem.with_suffix(".walkability.txt").write_text("\n".join(f"{ch}={'1' if WALK.get(ch, True) else '0'}" for ch in legend) + "\n")
    order = sorted(legend.items(), key=lambda kv: kv[1])
    stem.with_suffix(".symbol_order.txt").write_text("\n".join(ch for ch, _ in order) + "\n")
    print(f"size {w}x{h} counts={dict(Counter(''.join(lines)))}")
    print(f"wrote sidecars next to {stem}")


if __name__ == "__main__":
    main()
