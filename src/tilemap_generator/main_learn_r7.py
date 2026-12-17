"""Learn Julius's round-7 foot fix (seed 7002) as cap-anchored templates. Run on the box with
PYTHONPATH=/tmp/tg_r7 (package built from the MBP files)."""
import sys, json, base64, pickle
sys.path.insert(0, '/tmp/tg_r7')
import numpy as np
from tilemap_generator import main_parts as mp
from tilemap_generator import main_model as mmod
import os
MODEL=mmod.load_model(os.environ.get('R7_MODEL','/tmp/tg_r7/tilemap_generator/main_model_r4.npz'))
from tilemap_generator.ase_tilemap import read
from pathlib import Path

SEED = 7002; TX, TY = 4, 7; H, W = 52, 80
his = read('/workspace/mappie/ref/julius_round7b_foot_fix_2026-12-01.aseprite')
canon = pickle.load(open('/tmp/r7_canon.pkl', 'rb'))
hl2 = np.load('/tmp/r7_his_l2.npy')[TY:TY + H, TX:TX + W]
newt = {cid: v['sheet'] for cid, v in canon['new'].items()}
cat = mp.build_catalog()
walk2 = cat.walkable_l2; walk1 = cat.walkable_l1
g = mp.generate(cat, SEED, model=MODEL, feather_l1=False)
base_l2 = g['l2']; l1 = g['l1']
print('octs', g['oct_caps'], 'rects', g['rect_caps'])
ref = np.load('/tmp/r7_o2_7002.npy')
print('baseline == round7 L2:', np.array_equal(base_l2, ref), 'diff', int((base_l2 != ref).sum()))
chg = base_l2 != hl2
print('changed cells', int(chg.sum()))
new_tiles = []
remap = {}
for k, (cid, sh) in enumerate(sorted(newt.items())):
    new_tiles.append(dict(id=3000 + k, sheet_index=int(sh),
                          rgba_b64=base64.b64encode(his.tilesets[1].tiles[sh].astype(np.uint8).tobytes()).decode()))
    remap[cid] = 3000 + k
print('new tiles', remap)
fixed_full = np.where(chg, hl2, -1)
fixed_full = np.vectorize(lambda v: remap.get(int(v), int(v)) if v >= 0 else -1)(fixed_full)

def norm(a, trio):
    b = a.copy(); b[np.isin(b, trio)] = trio[0]; return b
n2 = norm(base_l2, walk2); n1 = norm(l1, walk1)

(x0, y0, wtot) = g['oct_caps'][0]
assert len(g['oct_caps']) == 1
mid = x0 + wtot // 2
n_n = (wtot - 10) // 4
BOT = y0 + 14
templ = []
def make(name, side, rows, xs):
    m = np.zeros_like(chg)
    m[rows[0]:rows[1] + 1, xs[0]:xs[1] + 1] = True
    m &= chg
    ys, xx = np.where(m)
    by0, by1, bx0, bx1 = ys.min() - 1, ys.max() + 1, xx.min() - 1, xx.max() + 1
    ring = np.zeros_like(m)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            ring |= np.roll(np.roll(m, dy, 0), dx, 1)
    sl = (slice(by0, by1 + 1), slice(bx0, bx1 + 1))
    ctx2 = np.where(ring[sl], n2[sl], -2)
    # changed cells: only 'was there L2 here or not' (-3 = any L2 id, 0 = empty); his edit replaces whatever wall tile stood there
    ctx2 = np.where(m[sl] & (n2[sl] != 0), -3, ctx2)
    ctx1 = np.where(m[sl], n1[sl], -2)       # L1 pinned on changed cells only
    ctx1 = np.where(ring[sl] & ~m[sl], (l1[sl] != 0).astype(int) + 1000, ctx1)  # L1 presence on the ring
    anchor_x = x0 if side == 'W' else x0 + wtot - 1
    templ.append(dict(id=name, side=side, y_off=int(by0 - y0), x_off=int(bx0 - anchor_x),
                      ctx_l2=ctx2.tolist(), ctx_l1=ctx1.tolist(), fixed=np.where(m[sl], fixed_full[sl], -1).tolist(),
                      cells=int(m.sum())))
    print(name, 'cells', int(m.sum()), 'bbox', by0, by1, bx0, bx1)
    return m
used = np.zeros_like(chg)
used |= make('oct_W_foot', 'W', (y0, BOT - 1), (0, mid))
used |= make('oct_E_shoulder', 'E', (y0, y0 + 6), (mid, W - 1))
used |= make('oct_E_foot', 'E', (y0 + 7, BOT), (x0 + wtot - 9, W - 1))
rest = chg & ~used
print('left for bottom-row rule', int(rest.sum()), 'rows', sorted(set(np.where(rest)[0].tolist())))
bmap = {}
for y, x in zip(*np.where(rest)):
    bmap.setdefault(int(base_l2[y, x]), set()).add(int(hl2[y, x]))
print('bottom map', bmap)
d = dict(note='Julius round-7 foot fix on seed 7002 (hand edit), learned as cap-anchored templates', seed=SEED,
         cap=dict(x0=x0, y0=y0, wtot=wtot), new_tiles=new_tiles, foot_templates=templ,
         bottom_row=dict(oct_row=14, min_n_n=3, map={str(k): sorted(v)[0] for k, v in bmap.items()}, n_n_seen=n_n))
Path('/workspace/mappie/r7work/main_learned_r7.json').write_text(json.dumps(d))
print('wrote json')
