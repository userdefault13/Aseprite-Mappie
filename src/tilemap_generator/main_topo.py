"""Round 9 topography: a per-cell height plan for a mountain-range map, BEFORE any tiles are placed.

Levels: 0 ground, 1 level-1 plateau, 2 level-2 plateau.  A separate ridge mask marks walkable
connections (>= 3 wide): L1 ridges join two mountains' L1 plateaus; ramps join an L2 plateau to
its L1 plateau.  Slots record where a learned U template (Catalog.u_templates names) or an L
peninsula would fill an outline turn.

Constraints (Julius, t181u round):
  * L1 mountain >= 10x10; L2 >= 10 wide x 13 tall, on an L1 plateau, L2 south face on the L1
    south face (same bottom row), L1 wraps L2 on E/N/W (margin >= 3).
  * ridges/ramps >= 3 walkable wide; each mountain one connected piece; a range = several
    mountains, some joined by ridges.
  * straight outer runs are kept even-length (side walls tile in 2-tile periods, e.g. 4 5 4 5 /
    11 12 11 12); this is an assumption from the rim/wall pair lessons, not a checked tile rule.
No tile ids are placed here.
"""
from __future__ import annotations
import argparse, json, random
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Tuple
import numpy as np

W_DEF, H_DEF = 96, 64
U_NAMES = {
    ("W", "continue"): "u_west_continue6_then_NS", ("W", "out"): "u_west_NS_right_out",
    ("N", "continue"): "u_north_continue6_then_EW", ("N", "out"): "u_north_EW_right_out",
    ("S", "continue"): "u_south_continue_south_middle_doubleS", ("S", "mini"): "u_south_continue_south_mini_bottom",
    ("S", "out"): "u_south_EW_right_out",
    ("E", "continue"): "u_east_continue_east", ("E", "out"): "u_east_changes_NS",
}


@dataclass
class Slot:
    kind: str          # "U" or "L"
    name: str          # template name / peninsula label
    level: int
    side: str
    box: Tuple[int, int, int, int]  # y0, x0, y1, x1 (exclusive)


@dataclass
class Mountain:
    idx: int
    body: Tuple[int, int, int, int]
    l2: Tuple[int, int, int, int] | None = None
    slots: List[Slot] = field(default_factory=list)


def _even(n: int) -> int:
    return n - (n % 2)


def _rect(g, b, v):
    y0, x0, y1, x1 = b
    g[y0:y1, x0:x1] = v


def _make_mountain(rng, idx, y0, x0, h, w, want_l2):
    """One L1 mountain (body rect + optional L peninsula arm + U insets) and optional L2."""
    m = Mountain(idx, (y0, x0, y0 + h, x0 + w))
    l1 = [("add", m.body)]
    # L peninsula: an arm off one corner, width >= 6, length >= 6
    if rng.random() < 0.7:
        corner = rng.choice(["NE", "NW", "SE", "SW"])
        aw, al = _even(rng.randint(6, 8)), _even(rng.randint(6, 10))
        vertical = rng.random() < 0.5
        if vertical:   # arm sticks out N or S
            ay = y0 - al if corner[0] == "N" else y0 + h
            ax = x0 if corner[1] == "W" else x0 + w - aw
            arm = (ay, ax, ay + al, ax + aw)
        else:          # arm sticks out W or E
            ax = x0 - al if corner[1] == "W" else x0 + w
            ay = y0 if corner[0] == "N" else y0 + h - aw
            arm = (ay, ax, ay + aw, ax + al)
        l1.append(("add", arm))
        m.slots.append(Slot("L", f"L_peninsula_{corner}_{'NS' if vertical else 'EW'}", 1, corner, arm))
    return m, l1


def _u_insets(rng, m, sides_free):
    """Rectangular U notches cut into the L1 body on chosen sides; depth decides the variation."""
    y0, x0, y1, x1 = m.body
    cuts = []
    for side in sides_free:
        if rng.random() > 0.75:
            continue
        variation = rng.choice(["continue", "out"] + (["mini"] if side == "S" else []))
        depth = 5 if variation == "out" else (3 if variation == "mini" else 7)
        if side in "NS":
            span = x1 - x0
            if span < 18:
                continue
            uw = _even(min(span - 12, rng.randint(6, 8)))
            cx = x0 + 6 + rng.randint(0, span - 12 - uw)
            box = (y0, cx, y0 + depth, cx + uw) if side == "N" else (y1 - depth, cx, y1, cx + uw)
        else:
            span = y1 - y0
            if span < 18:
                continue
            uh = _even(min(span - 12, rng.randint(6, 8)))
            cy = y0 + 6 + rng.randint(0, span - 12 - uh)
            box = (cy, x0, cy + uh, x0 + depth) if side == "W" else (cy, x1 - depth, cy + uh, x1)
        cuts.append(box)
        m.slots.append(Slot("U", U_NAMES[(side, variation)], 1, side, box))
    return cuts


def _components(mask):
    lab = np.zeros(mask.shape, int); n = 0
    for y, x in zip(*np.nonzero(mask)):
        if lab[y, x]:
            continue
        n += 1; st = [(y, x)]; lab[y, x] = n
        while st:
            a, b = st.pop()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                c, d = a + dy, b + dx
                if 0 <= c < mask.shape[0] and 0 <= d < mask.shape[1] and mask[c, d] and not lab[c, d]:
                    lab[c, d] = n; st.append((c, d))
    return lab, n


def generate_topo(seed: int, size=(W_DEF, H_DEF), tries=200):
    W, H = size
    rng = random.Random(seed)
    for _ in range(tries):
        out = _try(rng, W, H)
        if out is not None:
            out["seed"] = seed
            return out
    raise RuntimeError("no valid topography in %d tries" % tries)


def _try(rng, W, H):
    level = np.zeros((H, W), np.int8)
    ridge = np.zeros((H, W), bool)
    owner = np.full((H, W), -1, int)
    mts: List[Mountain] = []
    n = rng.randint(3, 5)
    # place bodies left-to-right along a loose band (a "range"), gaps 6..12 for ridges
    x = rng.randint(4, 8)
    for i in range(n):
        w = _even(rng.randint(18, 26)); h = _even(rng.randint(18, 28))
        if x + w > W - 4:
            break
        y = rng.randint(10, max(10, H - h - 10))
        want_l2 = rng.random() < 0.8
        m, ops = _make_mountain(rng, i, y, x, h, w, want_l2)
        cand = np.zeros((H, W), bool)
        for _, b in ops:
            by0, bx0, by1, bx1 = b
            if by0 < 2 or bx0 < 2 or by1 > H - 2 or bx1 > W - 2:
                return None
            _rect(cand, b, True)
        # keep 3-cell ground gap from other mountains (so outlines never touch)
        grown = np.zeros_like(cand)
        ys, xs = np.nonzero(cand)
        grown[max(0, ys.min() - 3):ys.max() + 4, max(0, xs.min() - 3):xs.max() + 4] = True
        if (owner[grown] >= 0).any():
            return None
        # L2: >= 10w x 13h, bottom row = L1 body bottom, margin >= 3 on W/N/E, avoid S U cut columns
        by0, bx0, by1, bx1 = m.body
        if want_l2 and (bx1 - bx0) >= 16 and (by1 - by0) >= 16:
            for _k in range(30):
                lw = _even(rng.randint(10, min(14, bx1 - bx0 - 6))); lh = rng.randint(13, min(18, by1 - by0 - 3))
                lx = rng.randint(bx0 + 3, bx1 - 3 - lw)
                l2 = (by1 - lh, lx, by1, lx + lw)
                ring = cand[l2[0] - 3:l2[2], l2[1] - 3:l2[3] + 3]
                # south face must sit on uncut L1 south face (no S U cut under it)
                if ring.all() and cand[by1 - 1, lx:lx + lw].all():
                    m.l2 = l2
                    break
        free = [s for s in "NSWE" if not any(sl.kind == "L" and s in sl.side for sl in m.slots)]
        cuts = _u_insets(rng, m, free)
        keep = []
        for bx in cuts:
            hit = m.l2 and not (bx[2] <= m.l2[0] - 3 or bx[0] >= m.l2[2] or bx[3] <= m.l2[1] - 3 or bx[1] >= m.l2[3] + 3)
            if hit:
                m.slots = [sl for sl in m.slots if sl.box != bx]
            else:
                keep.append(bx)
        for bx in keep:
            _rect(cand, bx, False)
        lab, k = _components(cand)
        if k != 1:
            return None
        level[cand] = 1; owner[cand] = i
        if m.l2:
            _rect(level, m.l2, 2)
            rx = m.l2[1] + rng.randint(1, m.l2[3] - m.l2[1] - 4)   # 3-wide ramp L2 north face -> L1 plateau
            ridge[m.l2[0] - 3:m.l2[0] + 1, rx:rx + 3] = True
        mts.append(m)
        x += w + rng.randint(8, 14) + (10 if any(s.kind == "L" and s.side[1] == "E" and s.box[1] >= bx1 for s in m.slots) else 0)
    if len(mts) < 3:
        return None
    # ridges: 3-wide L1 causeways between consecutive mountains when rows overlap
    joins = []
    for a, b in zip(mts, mts[1:]):
        if rng.random() < 0.3:
            continue
        ay0, ax0, ay1, ax1 = a.body; by0, bx0, by1, bx1 = b.body
        lo, hi = max(ay0, by0) + 4, min(ay1, by1) - 7
        if hi <= lo:
            continue
        ry = rng.randint(lo, hi)
        xs = np.nonzero(owner[ry:ry + 3, :] == a.idx)[1]; xe = np.nonzero(owner[ry:ry + 3, :] == b.idx)[1]
        if len(xs) == 0 or len(xe) == 0:
            continue
        x0r, x1r = xs.max() + 1, xe.min()
        if x1r - x0r < 3 or (owner[ry:ry + 3, x0r:x1r] >= 0).any() or not (owner[ry:ry + 3, x0r - 1] == a.idx).all() or not (owner[ry:ry + 3, x1r] == b.idx).all():
            continue
        level[ry:ry + 3, x0r:x1r] = 1; ridge[ry:ry + 3, x0r:x1r] = True
        joins.append(dict(a=a.idx, b=b.idx, box=[ry, int(x0r), ry + 3, int(x1r)], width=3))
    if not joins or sum(1 for m in mts if m.l2) < 2 or sum(1 for m in mts for x in m.slots if x.kind == 'U') < 3:
        return None
    return dict(size=[W, H], level=level, ridge=ridge, owner=owner, mountains=mts, joins=joins)


def validate(t):
    lv, rg, ow = t["level"], t["ridge"], t["owner"]
    rep = {}
    for m in t["mountains"]:
        cells = ow == m.idx
        lab, k = _components(cells)
        ys, xs = np.nonzero(cells)
        r = dict(connected=k == 1, bbox_hw=[int(np.ptp(ys) + 1), int(np.ptp(xs) + 1)])
        r["l1_min10"] = r["bbox_hw"][0] >= 10 and r["bbox_hw"][1] >= 10
        if m.l2:
            y0, x0, y1, x1 = m.l2
            r["l2_hw"] = [y1 - y0, x1 - x0]
            r["l2_min_10w_13h"] = (x1 - x0) >= 10 and (y1 - y0) >= 13
            r["l2_south_on_l1_south"] = y1 == m.body[2]
            r["l1_wraps_l2_ENW_ge3"] = bool((lv[y0 - 3:y1, x0 - 3:x1 + 3] >= 1).all())
        rep[m.idx] = r
    rep["ridges_ge3"] = all(j["width"] >= 3 for j in t["joins"])
    lab, k = _components(lv > 0)
    rep["range_pieces"] = int(k)
    return rep


COL = {0: (96, 160, 72), 1: (214, 188, 132), 2: (128, 88, 52)}
RIDGE = (220, 70, 160)
SLOT_COL = {"U": (40, 90, 220), "L": (240, 140, 20)}


def render(t, path, px=8):
    from PIL import Image, ImageDraw, ImageFont
    lv, rg = t["level"], t["ridge"]
    H, W = lv.shape
    legend = [f"U{m.idx}.{i}: {x.name} ({x.side})" if x.kind == "U" else f"L{m.idx}.{i}: {x.name}" for m in t["mountains"] for i, x in enumerate(m.slots)]
    img = Image.new("RGB", (W * px, H * px + 18 + 12 * ((len(legend) + 1) // 2)), (255, 255, 255))
    d = ImageDraw.Draw(img)
    for y in range(H):
        for x in range(W):
            c = RIDGE if rg[y, x] else COL[int(lv[y, x])]
            d.rectangle([x * px, y * px, x * px + px - 1, y * px + px - 1], fill=c)
    arr = np.array(img).astype(np.int16)   # light grid: lighten one pixel line per tile, stronger every 8
    for k in range(0, W * px, px):
        arr[:H * px, k] = arr[:H * px, k] + (60 if (k // px) % 8 == 0 else 28)
    for k in range(0, H * px, px):
        arr[k, :W * px] = arr[k, :W * px] + (60 if (k // px) % 8 == 0 else 28)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)); d = ImageDraw.Draw(img)
    f = ImageFont.load_default()
    for m in t["mountains"]:
        for i, s in enumerate(m.slots):
            y0, x0, y1, x1 = s.box
            d.rectangle([x0 * px, y0 * px, x1 * px - 1, y1 * px - 1], outline=SLOT_COL[s.kind], width=2)
            tag = f"{'U' if s.kind == 'U' else 'L'}{m.idx}.{i}"
            d.text((x0 * px + 2, y0 * px + 1), tag, fill=SLOT_COL[s.kind], font=f)
        by0, bx0, _, _ = m.body
        d.text((bx0 * px + 3, by0 * px + 12), f"M{m.idx}", fill=(0, 0, 0), font=f)
    d.text((4, H * px + 3), f"seed {t['seed']}  green=ground tan=L1 brown=L2 pink=ridge/ramp  blue=U slot orange=L peninsula",
           fill=(0, 0, 0), font=f)
    for i, line in enumerate(legend):
        d.text((4 + (i % 2) * (W * px // 2), H * px + 16 + 12 * (i // 2)), line, fill=(0, 0, 0), font=f)
    img.save(path)
    return img


def save(t, outdir):
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True)
    s = t["seed"]
    grid = t["level"].astype(np.int8).copy(); grid[t["ridge"]] = 3   # 3 = ridge/ramp (walkable, L1 height)
    np.save(outdir / f"topo_seed{s}_levels.npy", grid)
    render(t, outdir / f"topo_seed{s}.png")
    meta = dict(seed=s, size=t["size"], legend={"0": "ground", "1": "L1", "2": "L2", "3": "ridge/ramp (walkable, joins levels)"},
                mountains=[dict(idx=m.idx, body=m.body, l2=m.l2, slots=[asdict(x) for x in m.slots]) for m in t["mountains"]],
                joins=t["joins"], checks={str(k): v for k, v in validate(t).items()})
    (outdir / f"topo_seed{s}.json").write_text(json.dumps(meta, indent=1, default=int))
    return meta


def contact(paths, out):
    from PIL import Image
    ims = [Image.open(p) for p in paths]
    W = max(i.width for i in ims); Hs = sum(i.height for i in ims) + 10 * (len(ims) - 1)
    sheet = Image.new("RGB", (W, Hs), (255, 255, 255)); y = 0
    for i in ims:
        sheet.paste(i, (0, y)); y += i.height + 10
    sheet.save(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="height plan (levels + ridges + U/L slots) preview, no tiles")
    ap.add_argument("--seeds", type=int, nargs="+", default=[901, 902, 903])
    ap.add_argument("--out", default="topo_out")
    ap.add_argument("--size", type=int, nargs=2, default=[W_DEF, H_DEF])
    a = ap.parse_args(argv)
    pngs = []
    for s in a.seeds:
        t = generate_topo(s, tuple(a.size)); meta = save(t, a.out)
        pngs.append(Path(a.out) / f"topo_seed{s}.png")
        print(s, json.dumps(meta["checks"], default=int))
    contact(pngs, Path(a.out) / "topo_contact.png")


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# Round 10: range mode (additive; the seed 901-903 CLI path above is unchanged)
# ---------------------------------------------------------------------------

def generate_range_topo(seed: int, size=(700, 700), pitch: int = 2, margin: int = 3,
                        n_mountains=None, min_run: int = 5, ridge_w: int = 8,
                        u_prob: float = 0.55):
    """A single mid-size mountain range along a meandering west-east spine.

    Works on the coarse grid the L1 stamp uses (pitch 2 tiles, runs >= min_run coarse = 10 tiles).
    Returns a coarse occupancy mask plus mountain / ridge / U-slot / L-peninsula records in
    coarse units and tile units (tile = margin + pitch * coarse).
    """
    W, H = size
    Wc, Hc = (W - 2 * margin) // pitch, (H - 2 * margin) // pitch
    rng = random.Random(int(seed) * 7919 + 10)
    n = n_mountains or rng.randint(5, 8)
    x_lo, x_hi = int(Wc * 0.08), int(Wc * 0.92)
    span = x_hi - x_lo
    slot = span / n
    amp = Hc * 0.10
    ph = rng.random() * 6.283
    cy0 = Hc / 2

    def spine(x):
        import math
        return cy0 + amp * math.sin(ph + 2.4 * 3.14159 * (x - x_lo) / span)

    mask = np.zeros((Hc, Wc), bool)
    owner = np.full((Hc, Wc), -1, int)
    mts, slots, ridges = [], [], []
    for i in range(n):
        cx = x_lo + slot * (i + 0.5) + rng.uniform(-0.12, 0.12) * slot
        w = int(min(slot * 0.8, rng.uniform(34, 50)))
        h = int(rng.uniform(34, 50))
        x0 = int(cx - w / 2)
        y0 = int(spine(cx) - h / 2 + rng.uniform(-4, 4))
        y0 = max(4, min(Hc - h - 4, y0))
        body = (y0, x0, y0 + h, x0 + w)
        m = np.zeros_like(mask)
        m[y0:y0 + h, x0:x0 + w] = True
        rec = dict(idx=i, body_c=list(body), slots=[])
        # L peninsula: arm >= min_run wide off a corner, N or S side (E/W side faces the ridges)
        if rng.random() < 0.7:
            corner = rng.choice(["NE", "NW", "SE", "SW"])
            aw, al = rng.randint(min_run + 1, min_run + 4), rng.randint(6, 12)
            ax = x0 if corner[1] == "W" else x0 + w - aw
            ay = y0 - al if corner[0] == "N" else y0 + h
            if 2 <= ay and ay + al <= Hc - 2:
                m[ay:ay + al, ax:ax + aw] = True
                s = dict(kind="L", name="L_peninsula_%s_NS" % corner, side=corner, box_c=[ay, ax, ay + al, ax + aw])
                rec["slots"].append(s)
        # U slot: realised as one of Julius's U-slot L2 blocks on this mountain's plateau
        # (the L1 stamper has no taught U-notch rim, so the L1 outline is not carved)
        if rng.random() < u_prob:
            side = rng.choice(["N", "S", "W"])
            rec["slots"].append(dict(kind="U", side=side,
                                     names=[n for (sd, v), n in U_NAMES.items() if sd == side]))
        if (owner[m] >= 0).any():
            continue
        mask |= m
        owner[m] = i
        mts.append(rec)
    # ridges: ridge_w-wide L1 causeways joining neighbours west->east (horizontal, then a vertical jog)
    for a, b in zip(mts, mts[1:]):
        ay0, ax0, ay1, ax1 = a["body_c"]
        by0, bx0, by1, bx1 = b["body_c"]
        lo, hi = max(ay0, by0) + 2, min(ay1, by1) - ridge_w - 2
        if hi >= lo:
            ry = rng.randint(lo, hi)
            box = (ry, ax1, ry + ridge_w, bx0)
            boxes = [box]
        else:  # bodies don't share rows: run east from a, then jog to b
            ry = rng.randint(ay0 + 2, ay1 - ridge_w - 2)
            mx = (ax1 + bx0) // 2
            if bx0 - ax1 < 2 * ridge_w + 4:
                mx = ax1  # narrow gap: the jog fills the whole gap (no slit)
            jy0, jy1 = (ry, by0 + ridge_w + 2) if by0 > ry else (by1 - ridge_w - 2, ry + ridge_w)
            jw = max(ridge_w, bx0 - mx) if mx == ax1 else ridge_w
            boxes = [(ry, ax1, ry + ridge_w, mx + jw), (min(jy0, jy1), mx, max(jy0, jy1), mx + jw),
                     (by0 + 2 if by0 > ry else by1 - ridge_w - 2, mx, (by0 + 2 if by0 > ry else by1 - ridge_w - 2) + ridge_w, bx0)]
        for (y0_, x0_, y1_, x1_) in boxes:
            mask[y0_:y1_, x0_:x1_] = True
        ridges.append(dict(a=a["idx"], b=b["idx"], boxes_c=[list(map(int, bx)) for bx in boxes], width_tiles=ridge_w * pitch))

    # close slits: any empty run shorter than min_run between filled cells (row or column)
    # would leave a 1-8 tile canyon the L1 stamper has no taught walls for
    closed = 0
    for _ in range(3):
        for M2 in (mask, mask.T):
            for r in range(M2.shape[0]):
                row = M2[r]
                xs = np.flatnonzero(row)
                if len(xs) < 2:
                    continue
                gaps_ = np.flatnonzero(np.diff(xs) > 1)
                for gi in gaps_:
                    a_, b_ = xs[gi], xs[gi + 1]
                    if b_ - a_ - 1 < min_run:
                        row[a_ + 1:b_] = True
                        closed += int(b_ - a_ - 1)

    def to_t(b):
        y0_, x0_, y1_, x1_ = b
        return [margin + pitch * y0_, margin + pitch * x0_, margin + pitch * y1_, margin + pitch * x1_]

    for m in mts:
        m["body"] = to_t(m["body_c"])
        for s in m["slots"]:
            if "box_c" in s:
                s["box"] = to_t(s["box_c"])
    for r in ridges:
        r["boxes"] = [to_t(b) for b in r["boxes_c"]]
    return dict(seed=int(seed), size=[W, H], pitch=pitch, margin=margin, mask=mask,
                mountains=mts, ridges=ridges, slit_cells_closed=closed)
