#!/usr/bin/env python3
"""Carve P paths so AOI hubs on a GotchiCraft-style map share one path network."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tilemap_generator.map_gen_cli import (
    PATH_CHAR,
    Point,
    carve_path,
    find_perlin_path,
    neighbors4,
)

# Hard blockers: water only. Trees/hills may be cleared along the route.
HARD_BLOCK = frozenset("~`")
KEEP_MARKERS = frozenset("SJMHCDN")
CLEARABLE = frozenset("TFGI.")  # can become P along a route

HUB_KEYS = (
    "townhall_spawns",
    "gold_mines",
    "shops",
    "join_points",
    "dead_ends",
    "creep_zone_centers",
)


def load_hubs(poi: dict) -> list[tuple[Point, str]]:
    hubs: list[tuple[Point, str]] = []
    seen: set[Point] = set()
    for key in HUB_KEYS:
        for entry in poi.get(key) or []:
            p = (int(entry["x"]), int(entry["y"]))
            if p not in seen:
                seen.add(p)
                hubs.append((p, str(entry.get("id", key))))
    return hubs


def manhattan(a: Point, b: Point) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def on_network(start: Point, grid: list[list[str]]) -> set[Point]:
    h, w = len(grid), len(grid[0])
    pathish = KEEP_MARKERS | {PATH_CHAR}
    stack = [start]
    seen = {start}
    while stack:
        x, y = stack.pop()
        for nx, ny in neighbors4(x, y, w, h):
            if (nx, ny) not in seen and grid[ny][nx] in pathish:
                seen.add((nx, ny))
                stack.append((nx, ny))
    return seen


def carve_route(
    grid: list[list[str]],
    route: list[Point],
    path_width: int,
    path_cells: set[Point],
) -> int:
    """Carve path; clear trees/hills on the route so AOI links survive demotion."""
    h, w = len(grid), len(grid[0])
    radius = max(0, path_width // 2)
    carved = 0
    for cx, cy in route:
        for y in range(cy - radius, cy + radius + 1):
            if y < 0 or y >= h:
                continue
            for x in range(cx - radius, cx + radius + 1):
                if x < 0 or x >= w:
                    continue
                ch = grid[y][x]
                if ch in KEEP_MARKERS:
                    continue
                if ch in HARD_BLOCK:
                    continue
                if ch != PATH_CHAR:
                    grid[y][x] = PATH_CHAR
                    carved += 1
                path_cells.add((x, y))
    return carved


def connect_hubs(
    grid: list[list[str]],
    hubs: list[tuple[Point, str]],
    *,
    path_width: int,
    seed: int,
    scale: float,
    weight: float,
) -> int:
    h, w = len(grid), len(grid[0])
    # Only water is forbidden for A*; trees along the route are cleared when carving.
    forbidden = {(x, y) for y in range(h) for x in range(w) if grid[y][x] in HARD_BLOCK}
    path_cells = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == PATH_CHAR}
    if len(hubs) < 2:
        return 0

    carved = 0
    points = [p for p, _ in hubs]
    reached = {points[0]}
    remaining = set(points[1:])
    link_seed = seed

    while remaining:
        best_pair: tuple[int, Point, Point] | None = None
        for dest in remaining:
            for src in reached:
                d = manhattan(src, dest)
                if best_pair is None or d < best_pair[0]:
                    best_pair = (d, src, dest)
        assert best_pair is not None
        _, src, dest = best_pair

        if dest in on_network(src, grid):
            remaining.remove(dest)
            reached.add(dest)
            continue

        route = find_perlin_path(src, dest, w, h, forbidden, link_seed, scale, weight)
        link_seed += 31
        if len(route) < 2:
            remaining.remove(dest)
            reached.add(dest)
            continue

        carved += carve_route(grid, route, path_width, path_cells)
        remaining.remove(dest)
        reached.add(dest)

    return carved


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ascii", required=True)
    ap.add_argument("--poi", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--path-width", type=int, default=1)
    ap.add_argument("--seed", type=int, default=1001)
    ap.add_argument("--path-perlin-scale", type=float, default=8.0)
    ap.add_argument("--path-perlin-weight", type=float, default=1.2)
    args = ap.parse_args()

    lines = [ln for ln in Path(args.ascii).read_text().splitlines() if ln]
    grid = [list(row) for row in lines]
    poi = json.loads(Path(args.poi).read_text())
    hubs = load_hubs(poi)
    carved = connect_hubs(
        grid,
        hubs,
        path_width=max(1, args.path_width),
        seed=args.seed,
        scale=args.path_perlin_scale,
        weight=args.path_perlin_weight,
    )
    out = Path(args.out)
    out.write_text("\n".join("".join(row) for row in grid) + "\n", encoding="utf-8")

    # Report connectivity
    pathish = KEEP_MARKERS | {PATH_CHAR}
    if hubs:
        start = hubs[0][0]
        stack = [start]
        seen = {start}
        while stack:
            x, y = stack.pop()
            for nx, ny in neighbors4(x, y, len(grid[0]), len(grid)):
                if (nx, ny) not in seen and grid[ny][nx] in pathish:
                    seen.add((nx, ny))
                    stack.append((nx, ny))
        reached = [hid for p, hid in hubs if p in seen]
        missing = [hid for p, hid in hubs if p not in seen]
        print(f"hubs={len(hubs)} carved={carved} reached={len(reached)}/{len(hubs)} -> {out}")
        if missing:
            print(f"missing: {missing}")
    else:
        print(f"hubs=0 carved={carved} -> {out}")


if __name__ == "__main__":
    main()
