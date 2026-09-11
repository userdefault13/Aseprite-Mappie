from tilemap_generator.map_gen_cli import GRASS_CHAR, WATER_CHAR, carve_coast_noise


def _grass_grid(w: int, h: int) -> list[list[str]]:
    return [[GRASS_CHAR for _ in range(w)] for _ in range(h)]


def test_coast_noise_only_touches_outer_band_and_skips_protected():
    w = h = 24
    grid = _grass_grid(w, h)
    protected = {(0, 5), (1, 5), (2, 5)}
    converted = carve_coast_noise(grid, w, h, protected, seed=123, max_depth=4, scale=4.0)
    assert converted > 0
    for y in range(h):
        for x in range(w):
            edge_dist = min(x, y, w - 1 - x, h - 1 - y)
            if grid[y][x] == WATER_CHAR:
                assert edge_dist < 4
                assert (x, y) not in protected
    for cell in protected:
        assert grid[cell[1]][cell[0]] == GRASS_CHAR


def test_coast_noise_is_deterministic_and_off_at_zero_depth():
    a = _grass_grid(20, 20)
    b = _grass_grid(20, 20)
    carve_coast_noise(a, 20, 20, set(), seed=7, max_depth=3)
    carve_coast_noise(b, 20, 20, set(), seed=7, max_depth=3)
    assert a == b
    c = _grass_grid(20, 20)
    assert carve_coast_noise(c, 20, 20, set(), seed=7, max_depth=0) == 0
    assert c == _grass_grid(20, 20)


def test_promote_land_adjacent_to_lake_water_marks_only_inland_water_neighbours():
    from tilemap_generator.paint_map_png import promote_land_adjacent_to_lake_water

    lines = [
        "~~~~~~",
        "~BBBB~",
        "~BGL~~",   # (2,2) G touches ocean-connected water? no: E is L. Stays G.
        "~BG~L~",   # (2,3) G touches inland water at (3,3) -> L
        "~BBBB~",
        "~~~~~~",
    ]
    ocean = {(x, y) for y in range(6) for x in range(6) if lines[y][x] == "~" and (x in (0, 5) or y in (0, 5))}
    ocean |= {(4, 2)}  # treat the inlet cell as ocean-connected
    out = promote_land_adjacent_to_lake_water(lines, ocean, 6, 6)
    assert out[3][2] == "L"
    assert out[2][2] == "G"
    assert out[1] == "~BBBB~"
