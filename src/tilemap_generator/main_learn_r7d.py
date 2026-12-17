"""Learn Julius's round-7d bump-out fixes (seeds 7000-7005, his sheet julius_round7c_bumpout_fix_2026-12-02.aseprite).

Inputs (box): /tmp/r7d_{g,h}{1,2}_{seed}.npy from r7d_diff.py (g = round7c generated, h = his, both in
pixel-class ids; his new tiles are 1000+k (L1) / 2000+k (L2)), /tmp/r7d_canon.pkl, his sheet.
Run with PYTHONPATH=/tmp/tg_r7 (package built from the MBP files incl. main_learned_r7.json)."""
import sys, os, json, base64, pickle
sys.path.insert(0, '/tmp/tg_r7')
import numpy as np
from pathlib import Path
from tilemap_generator import main_parts as mp
from tilemap_generator import main_model as mmod
from tilemap_generator.ase_tilemap import read, place_tilemap

HIS = '/workspace/mappie/ref/julius_round7c_bumpout_fix_2026-12-02.aseprite'
E = '/workspace/mappie/eval-main/round7c'
MODEL = mmod.load_model(os.environ.get('R7_MODEL', '/tmp/tg_r7/tilemap_generator/main_model_r4.npz'))
SEEDS = range(7000, 7006)
his = read(HIS)
canon = pickle.load(open('/tmp/r7d_canon.pkl', 'rb'))
cat = mp.build_catalog()
new_tiles = []; remap = {}
for lv in (0, 1):
    for k, (cid, sheet_idx) in enumerate(sorted(canon['new'][lv].items())):
        jid = (4000 if lv == 0 else 5000) + k
        new_tiles.append(dict(id=jid, level=lv + 1, sheet_index=int(sheet_idx),
                              rgba_b64=base64.b64encode(his.tilesets[lv].tiles[sheet_idx].astype(np.uint8).tobytes()).decode()))
        remap[(lv, cid)] = jid
def rm(lv, a):
    out = a.copy()
    for (l, cid), jid in remap.items():
        if l == lv: out[a == cid] = jid
    return out

def norm(a, trio):
    b = a.copy(); b[np.isin(b, trio)] = trio[0]; return b
def dil(m):
    r = np.zeros_like(m)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1): r |= np.roll(np.roll(m, dy, 0), dx, 1)
    return r

templates = []; fixed_seeds = {}
for s in SEEDS:
    g = mp.generate(cat, s, model=MODEL)
    l1, l2 = g['l1'], g['l2']
    f1 = place_tilemap(read(f'{E}/seed{s}.aseprite'), 'Layer 1'); f2 = place_tilemap(read(f'{E}/seed{s}.aseprite'), 'Layer 2')
    assert np.array_equal(f1, l1) and np.array_equal(f2, l2), f'generator != round7c file for {s}'
    h1 = rm(0, np.load(f'/tmp/r7d_h1_{s}.npy')); h2 = rm(1, np.load(f'/tmp/r7d_h2_{s}.npy'))
    gc1 = np.load(f'/tmp/r7d_g1_{s}.npy'); gc2 = np.load(f'/tmp/r7d_g2_{s}.npy')   # raw gen ids (box copies of seed files)
    # class-aware change masks: his class id vs gen class id
    n1 = np.load(f'/tmp/r7d_h1_{s}.npy'); n2 = np.load(f'/tmp/r7d_h2_{s}.npy')
    gcls1 = {}; gcls2 = {}
    def cls(lv):
        t = cat.ase.tilesets[lv].tiles; sig = {}; out = {0: 0}
        for i in range(t.shape[0]):
            if t[i][..., 3].max() == 0: out[i] = 0; continue
            out[i] = sig.setdefault(t[i].tobytes(), i)
        return out
    C1, C2 = cls(0), cls(1)
    # NOTE: generator tilesets (102/251) equal the round7c seed tilesets used by r7d_diff.py
    c1 = np.vectorize(lambda v: C1[int(v)])(l1) != n1
    c2 = np.vectorize(lambda v: C2[int(v)])(l2) != n2
    fx1 = np.where(c1, h1, -1); fx2 = np.where(c2, h2, -1)
    fixed_seeds[str(s)] = dict(l1=[[int(y), int(x), int(fx1[y, x])] for y, x in zip(*np.where(c1))],
                               l2=[[int(y), int(x), int(fx2[y, x])] for y, x in zip(*np.where(c2))])
    print(s, 'L1 changed', int(c1.sum()), 'L2 changed', int(c2.sum()), 'octs', g['oct_caps'], 'rects', g['rect_caps'])
    var1 = c1 & (h1 >= 4000) & (l1 != 0)      # pure tile-art edits of existing L1 edge tiles (green fringe): verbatim only
    stray1 = c1 & (h1 >= 4000) & (l1 == 0)    # his new green L1 tile dropped on empty ground (7005, 5 cells): looks like a stray, verbatim only
    c1g = c1 & ~var1 & ~stray1
    print('  stray-looking L1 cells kept out of the templates:', int(stray1.sum()))
    ch = c1g | c2
    print('  L1 tile-art (fringe) edits kept out of the templates:', int(var1.sum()))
    used = np.zeros_like(ch)
    N2, N1 = norm(l2, cat.walkable_l2), norm(l1, cat.walkable_l1)
    def make(name, kind, side, anchor, region):
        m = ch & region
        if not m.any(): return None
        ys, xs = np.where(m)
        by0, by1, bx0, bx1 = max(0, ys.min() - 1), min(51, ys.max() + 1), max(0, xs.min() - 1), min(79, xs.max() + 1)
        sl = (slice(by0, by1 + 1), slice(bx0, bx1 + 1))
        m2 = m & c2; m1 = m & c1g; ring = dil(m)
        ctx2 = np.where(ring[sl], N2[sl], -2)
        ctx2 = np.where(m2[sl] & (N2[sl] != 0), -3, ctx2)
        ctx1 = np.where(m1[sl], N1[sl], -2)
        ctx1 = np.where(ring[sl] & ~m1[sl], (l1[sl] != 0).astype(int) + 1000, ctx1)
        used[m] = True
        templates.append(dict(id=name, kind=kind, side=side, seed=s,
                              y_off=int(by0 - anchor[0]), x_off=int(bx0 - anchor[1]),
                              ctx_l2=ctx2.tolist(), ctx_l1=ctx1.tolist(),
                              fixed_l2=np.where(m2[sl], fx2[sl], -1).tolist(), fixed_l1=np.where(m1[sl], fx1[sl], -1).tolist(),
                              cells=int(m.sum())))
        print('  template', name, 'cells', int(m.sum()), 'bbox', by0, by1, bx0, bx1)
    H, W = ch.shape; yy, xx = np.mgrid[0:H, 0:W]
    for (x0, ys_, wtot) in g['rect_caps']:
        box = (yy >= ys_ - 6) & (yy <= ys_ + 16) & (xx >= x0 - 4) & (xx <= x0 + wtot + 3)
        make(f'rect_C_{s}_{x0}', 'rect', 'C', (ys_, x0), box & ~used)
    for (x0, y0, wtot) in g['oct_caps']:
        mid = x0 + wtot // 2
        box = (yy >= y0 - 2) & (yy <= y0 + 16) & (xx >= x0 - 4) & (xx <= x0 + wtot + 3)
        make(f'oct_W_{s}_{x0}', 'oct', 'W', (y0, x0), box & (xx < mid) & ~used)
        make(f'oct_E_{s}_{x0}', 'oct', 'E', (y0, x0 + wtot - 1), box & (xx >= mid) & ~used)
    rest = ch & ~used
    print('  geometry cells outside caps (verbatim replay only):', int(rest.sum()))
# dedupe identical templates (7003 vs 7004 peaks)
uniq = {}
for t in templates:
    key = json.dumps([t['kind'], t['side'], t['y_off'], t['x_off'], t['ctx_l2'], t['ctx_l1'], t['fixed_l2'], t['fixed_l1']])
    if key in uniq: uniq[key]['also_seen_on'].append(t['seed']); continue
    t['also_seen_on'] = [t['seed']]; uniq[key] = t
templates = list(uniq.values())
print('templates after dedupe', [(t['id'], t['also_seen_on']) for t in templates])
d = dict(note="Julius round-7d bump-out fixes on seeds 7000-7005", new_tiles=new_tiles, bump_templates=templates, fixed_seeds=fixed_seeds)
Path('/workspace/mappie/r7work/main_learned_r7d.json').write_text(json.dumps(d))
print('wrote', Path('/workspace/mappie/r7work/main_learned_r7d.json').stat().st_size, 'bytes')
