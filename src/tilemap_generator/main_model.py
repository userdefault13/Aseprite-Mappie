"""Small next-tile model for Mappie L1 (GDC-8): learns Julius's hand fixes.

A tiny fully-convolutional net reads a 9x9 neighbourhood of generated L1 ids
(walkable 15/16/101 collapsed to one class) and predicts the id he would have left in
the centre cell. It is NOT a language model; ~150k parameters.

Inference is pure numpy (``correct_l1``), so the generator needs no torch. Torch is only
imported for ``train`` / ``cv``.

The rules stay in charge. A proposed change is applied only if

* it is confident (p >= tau) and differs from the generated id,
* (generated id -> new id) is a swap he actually made in the training fixes
  (no invented parts: every id the model emits is one he placed),
* walkable cells keep the 3-wide phase (``walkable_at``) and the change does not create
  a walkable sliver thinner than 3 tiles.

CLI (PYTHONPATH=src, torch venv)::

    python -m tilemap_generator.main_model cv    --data DIR      # leave-seeds-out report
    python -m tilemap_generator.main_model train --data DIR --out src/tilemap_generator/main_model_r4.npz
"""
from __future__ import annotations

import argparse
import glob
import json
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

WALK = (15, 16, 101)
NV = 102          # base L1 ids 0..101 (r4 model). Newer models use NV_NEW: class 102 = "tile id >= 102"
NV_NEW = 103      # (tiles he drew later; ids are assigned per catalog so they can never be emitted)
RADIUS = 4        # four 3x3 convs
HID = 64
EMB = 16
MODEL_NAME = "main_model_r4.npz"


def norm_ids(a: np.ndarray) -> np.ndarray:
    b = np.asarray(a).copy()
    b[np.isin(b, WALK)] = 15
    return b


# --------------------------------------------------------------------------- data

def clip_ids(a: np.ndarray, nv: int) -> np.ndarray:
    """ids >= NV collapse to the "other tile" class (nv-1) when the model has one, else to empty."""
    return np.where(a < NV, a, nv - 1 if nv > NV else 0)


def load_seeds(*data_dirs) -> Dict[int, Tuple[np.ndarray, np.ndarray]]:
    """Per-seed (generated, fixed) L1 id grids. A seed present in several dirs keeps the LAST dir's
    copy (pass older rounds first)."""
    out = {}
    for data_dir in data_dirs:
        for f in sorted(glob.glob(str(Path(data_dir) / "seed*.npz"))):
            d = np.load(f)
            out[int(Path(f).stem[4:])] = (d["l1_gen"].astype(np.int64), d["l1_fixed"].astype(np.int64))
    return out


# --------------------------------------------------------------------------- numpy inference

def _conv3(x: np.ndarray, w: np.ndarray, b: np.ndarray) -> np.ndarray:
    """x (C,H,W), w (O,C,3,3) -> (O,H,W), zero padding."""
    from numpy.lib.stride_tricks import sliding_window_view
    C, H, W = x.shape
    xp = np.pad(x, ((0, 0), (1, 1), (1, 1)))
    win = sliding_window_view(xp, (3, 3), axis=(1, 2))           # C,H,W,3,3
    cols = win.transpose(1, 2, 0, 3, 4).reshape(H * W, C * 9)
    y = cols @ w.reshape(w.shape[0], -1).T + b
    return y.T.reshape(-1, H, W)


def forward_np(P: Dict[str, np.ndarray], ids: np.ndarray) -> np.ndarray:
    """ids (H,W) normalised -> class probabilities (NV,H,W)."""
    nv = P["emb"].shape[0]
    x = P["emb"][ids].transpose(2, 0, 1)
    for i in range(4):
        x = np.maximum(_conv3(x, P["w{}".format(i)], P["b{}".format(i)]), 0.0)
    logits = np.einsum("oc,chw->ohw", P["wo"], x) + P["bo"][:, None, None]
    logits = logits + float(P["alpha"]) * np.eye(nv, dtype=np.float32)[ids].transpose(2, 0, 1)
    logits = logits - logits.max(axis=0, keepdims=True)
    e = np.exp(logits)
    return e / e.sum(axis=0, keepdims=True)


def load_model(path) -> Dict[str, np.ndarray]:
    z = np.load(str(path), allow_pickle=False)
    P = {k: z[k] for k in z.files}
    P["tau"] = float(P["tau"])
    return P


def _thin(mask: np.ndarray) -> np.ndarray:
    """walkable cells not inside any fully walkable 3x3 block (ridges must be >= 3 wide)."""
    from numpy.lib.stride_tricks import sliding_window_view
    H, W = mask.shape
    if H < 3 or W < 3:
        return mask.copy()
    full = sliding_window_view(mask, (3, 3)).all(axis=(2, 3))
    cov = np.zeros((H, W), dtype=bool)
    for dy in range(3):
        for dx in range(3):
            cov[dy:dy + full.shape[0], dx:dx + full.shape[1]] |= full
    return mask & ~cov


def correct_l1(l1: np.ndarray, P: Dict[str, np.ndarray], trio: Tuple[int, int, int] = WALK,
               tau: Optional[float] = None, frozen: Optional[np.ndarray] = None,
               legal_ref: Optional[np.ndarray] = None) -> Tuple[np.ndarray, int]:
    """Return (corrected copy, n_changed). Rules (see module doc) gate every change.

    ``frozen`` cells are never touched; ``legal_ref`` (default ``l1``) supplies the walkable mask
    for the 3-wide check."""
    tau = P["tau"] if tau is None else tau
    out = l1.copy()
    nv = P["emb"].shape[0]
    ids = clip_ids(norm_ids(l1), nv)
    prob = forward_np(P, ids)
    allow = P["allow"]                                            # (NV,NV) bool: gen -> fixed seen
    cur = np.eye(nv, dtype=bool)[ids].transpose(2, 0, 1)
    alt = np.where(cur, -1.0, prob)
    pred = alt.argmax(axis=0)
    conf = alt.max(axis=0)
    cand = (conf >= tau) & allow[ids, pred]
    if frozen is not None:
        cand &= ~frozen
    ys, xs = np.where(cand)
    order = np.argsort(-conf[ys, xs])
    # walkable-width legality is judged on the map as it will ship (e.g. after rule patches)
    wmask = np.isin(out if legal_ref is None else legal_ref, WALK)
    n = 0
    for k in order:
        y, x = int(ys[k]), int(xs[k])
        new = int(pred[y, x])
        was_w, now_w = bool(wmask[y, x]), new == 15
        if was_w != now_w:
            y0, y1, x0, x1 = max(0, y - 7), y + 8, max(0, x - 7), x + 8
            iy, ix = y - y0, x - x0

            def _local(m):
                t = _thin(m[y0:y1, x0:x1])
                return int(t[max(0, iy - 4): iy + 5, max(0, ix - 4): ix + 5].sum())

            before = _local(wmask)
            m2 = wmask.copy()
            m2[y, x] = now_w
            if _local(m2) > before:
                continue
            wmask = m2
        out[y, x] = (int(trio[(x + y) % 3]) if now_w else new)
        n += 1
    return out, n


# --------------------------------------------------------------------------- rule baseline (patches)

def learn_patches(pairs: Sequence[Tuple[np.ndarray, np.ndarray]]) -> List[dict]:
    """Same mining as main_learn.learn, from id arrays (gen, fixed)."""
    from .main_learn import _components, _norm
    patches: Dict[tuple, dict] = {}
    for o1, f1 in pairs:
        on, fn = _norm(o1), _norm(f1)
        for (a, b, c, e) in _components(on != fn):
            a0, b0 = max(0, a - 1), min(o1.shape[0] - 1, b + 1)
            c0, e0 = max(0, c - 1), min(o1.shape[1] - 1, e + 1)
            ctx = on[a0:b0 + 1, c0:e0 + 1]
            fx = f1[a0:b0 + 1, c0:e0 + 1]
            chg = on[a0:b0 + 1, c0:e0 + 1] != fn[a0:b0 + 1, c0:e0 + 1]
            key = (ctx.shape, ctx.tobytes(), np.where(chg, _norm(fx), -1).tobytes())
            patches.setdefault(key, dict(ctx=ctx.copy(), fixed=np.where(chg, fx, -1), chg=chg,
                                         n=int(chg.sum())))
    return sorted(patches.values(), key=lambda q: -q["n"])


def apply_rules(l1: np.ndarray, patches: List[dict]) -> np.ndarray:
    from .main_parts import apply_l1_patches
    out = l1.copy()
    apply_l1_patches(out, patches, WALK)
    return out


# --------------------------------------------------------------------------- torch training

def _torch():
    import torch
    import torch.nn as nn
    return torch, nn


def make_net(nv: int = NV):
    torch, nn = _torch()

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.emb = nn.Embedding(nv, EMB)
            ch = [EMB, HID, HID, HID, HID]
            self.convs = nn.ModuleList([nn.Conv2d(ch[i], ch[i + 1], 3, padding=1) for i in range(4)])
            self.out = nn.Conv2d(HID, nv, 1)
            self.alpha = nn.Parameter(torch.tensor(4.0))

        def forward(self, ids):                                   # (B,H,W) long
            x = self.emb(ids).permute(0, 3, 1, 2)
            for c in self.convs:
                x = torch.relu(c(x))
            return self.out(x) + self.alpha * torch.nn.functional.one_hot(ids, nv).permute(0, 3, 1, 2).float()

    return Net()


def pick_device():
    torch, _ = _torch()
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def train_net(pairs: Sequence[Tuple[np.ndarray, np.ndarray]], epochs: int = 60, lr: float = 3e-3,
              w_changed: float = 8.0, seed: int = 0, device: Optional[str] = None, bs: int = 6,
              nv: int = NV):
    torch, nn = _torch()
    torch.manual_seed(seed)
    rng = np.random.RandomState(seed)
    device = device or pick_device()
    net = make_net(nv).to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-2)
    X = torch.tensor(np.stack([clip_ids(norm_ids(g), nv) for g, _ in pairs]), dtype=torch.long)
    Y = torch.tensor(np.stack([clip_ids(norm_ids(f), nv) for _, f in pairs]), dtype=torch.long)
    Wt = torch.where(X != Y, torch.tensor(w_changed), torch.tensor(1.0))
    n = X.shape[0]
    for ep in range(epochs):
        net.train()
        perm = rng.permutation(n)
        for i in range(0, n, bs):
            b = torch.tensor(perm[i:i + bs])
            # random 40x40 crop for stochasticity
            H, W = X.shape[1:]
            y0 = rng.randint(0, H - 40 + 1)
            x0 = rng.randint(0, W - 40 + 1)
            xb = X[b, y0:y0 + 40, x0:x0 + 40].to(device)
            yb = Y[b, y0:y0 + 40, x0:x0 + 40].to(device)
            wb = Wt[b, y0:y0 + 40, x0:x0 + 40].to(device)
            logit = net(xb)
            loss = (nn.functional.cross_entropy(logit, yb, reduction="none") * wb).sum() / wb.sum()
            opt.zero_grad()
            loss.backward()
            opt.step()
    net.eval()
    return net.to("cpu")


def export(net, allow: np.ndarray, tau: float) -> Dict[str, np.ndarray]:
    sd = {k: v.detach().cpu().numpy().astype(np.float32) for k, v in net.state_dict().items()}
    P = dict(emb=sd["emb.weight"], wo=sd["out.weight"][:, :, 0, 0], bo=sd["out.bias"],
             alpha=np.float32(sd["alpha"]), allow=allow, tau=np.float32(tau))
    for i in range(4):
        P["w{}".format(i)] = sd["convs.{}.weight".format(i)]
        P["b{}".format(i)] = sd["convs.{}.bias".format(i)]
    return P


def allow_matrix(pairs, nv: int = NV) -> np.ndarray:
    """(gen -> fixed) swaps he made. Never allows emitting or editing the "other tile" class."""
    A = np.zeros((nv, nv), dtype=bool)
    for g, f in pairs:
        gn, fn = norm_ids(g), norm_ids(f)
        m = gn != fn
        for a, b in zip(gn[m], fn[m]):
            if a < NV and b < NV:
                A[a, b] = True
    return A


# --------------------------------------------------------------------------- evaluation

def score(gens, fixeds, outs) -> dict:
    gn = np.stack([norm_ids(g) for g in gens])
    fn = np.stack([norm_ids(f) for f in fixeds])
    on = np.stack([norm_ids(o) for o in outs])
    chg = gn != fn
    wrong_change = (on != gn) & ~chg
    return dict(cells=int(fn.size), changed=int(chg.sum()),
                acc=float((on == fn).mean()),
                recovered=int(((on == fn) & chg).sum()),
                recovery=float(((on == fn) & chg).sum() / max(1, chg.sum())),
                false_changes=int(wrong_change.sum()),
                wrong_on_changed=int(((on != fn) & chg).sum()),
                # changed cells whose target is a base tile (<102): the only ones the model may emit
                changed_base=int((chg & (fn < NV)).sum()),
                recovered_base=int(((on == fn) & chg & (fn < NV)).sum()))


def make_folds(seeds: Sequence[int], k: int, rs: int = 0) -> List[List[int]]:
    s = list(seeds)
    np.random.RandomState(rs).shuffle(s)
    return [sorted(s[i::k]) for i in range(k)]


def cv(data_dir, k: int = 5, nv: int = NV, taus=(0.5, 0.8, 0.9, 0.95, 0.98, 0.995), epochs: int = 60,
       w_changed: float = 8.0, device: Optional[str] = None) -> dict:
    data = load_seeds(*data_dir) if isinstance(data_dir, (list, tuple)) else load_seeds(data_dir)
    seeds = sorted(data)
    folds = make_folds(seeds, k)
    pooled = {name: ([], [], []) for name in ("identity", "rules", "rules_base", "model_argmax")}
    for t in taus:
        pooled["rules_base+model@%g" % t] = ([], [], [])
        pooled["model@%g" % t] = ([], [], [])
        pooled["rules+model@%g" % t] = ([], [], [])
    t0 = time.time()
    order: List[int] = []   # seed of every pooled entry (same order in every list)
    for fi, test in enumerate(folds):
        train = [s for s in seeds if s not in test]
        pairs = [data[s] for s in train]
        net = train_net(pairs, epochs=epochs, w_changed=w_changed, device=device, seed=fi, nv=nv)
        allow = allow_matrix(pairs, nv)
        P = export(net, allow, 0.5)
        patches = learn_patches(pairs)
        # "base" rules: only patches that emit tiles the generator can name (ids < 102)
        base_patches = [q for q in patches if (q["fixed"][q["chg"]] < NV).all()]
        for s in test:
            g, f = data[s]
            r = apply_rules(g, patches)
            rb = apply_rules(g, base_patches)
            order.append(s)
            # raw model argmax (no gating) for reference
            pr = forward_np(P, clip_ids(norm_ids(g), nv)).argmax(axis=0)
            raw = np.where(pr == 15, np.where(np.isin(g, WALK), g, 15), pr)
            for name, o in (("identity", g), ("rules", r), ("rules_base", rb), ("model_argmax", raw)):
                pooled[name][0].append(g); pooled[name][1].append(f); pooled[name][2].append(o)
            for t in taus:
                m, _ = correct_l1(g, P, tau=t)
                pooled["model@%g" % t][0].append(g); pooled["model@%g" % t][1].append(f)
                pooled["model@%g" % t][2].append(m)
                frozen = norm_ids(r) != norm_ids(g)
                # rules win where they fired; the model fills the rest
                mm, _ = correct_l1(g, P, tau=t, frozen=_dilate(frozen))
                rm = np.where(frozen, r, mm)
                pooled["rules+model@%g" % t][0].append(g); pooled["rules+model@%g" % t][1].append(f)
                pooled["rules+model@%g" % t][2].append(rm)
                frozen_b = norm_ids(rb) != norm_ids(g)
                mb, _ = correct_l1(g, P, tau=t, frozen=_dilate(frozen_b))
                rbm = np.where(frozen_b, rb, mb)
                pooled["rules_base+model@%g" % t][0].append(g); pooled["rules_base+model@%g" % t][1].append(f)
                pooled["rules_base+model@%g" % t][2].append(rbm)
        print("fold {} done ({:.0f}s, device {})".format(fi, time.time() - t0, device or pick_device()), flush=True)
    res = {name: score(*v) for name, v in pooled.items()}
    # slices: the original round-4 maps vs the later (6018 / 7000-7005) maps
    for tag, pick in (("round4_maps", [i for i, sd in enumerate(order) if sd < 5000]),
                      ("later_maps", [i for i, sd in enumerate(order) if sd >= 5000])):
        if pick:
            for name, v in pooled.items():
                res["{}  [{}]".format(name, tag)] = score(*[[x[i] for i in pick] for x in v])
    res["folds"] = folds
    return res


def _dilate(m: np.ndarray, r: int = 1) -> np.ndarray:
    out = m.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            sh = np.zeros_like(m)
            ys = slice(max(0, dy), m.shape[0] + min(0, dy))
            yd = slice(max(0, -dy), m.shape[0] + min(0, -dy))
            xs = slice(max(0, dx), m.shape[1] + min(0, dx))
            xd = slice(max(0, -dx), m.shape[1] + min(0, -dx))
            sh[yd, xd] = m[ys, xs]
            out |= sh
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="main_model")
    sub = p.add_subparsers(dest="cmd", required=True)
    pc = sub.add_parser("cv")
    pc.add_argument("--data", type=Path, required=True, nargs="+")
    pc.add_argument("--nv", type=int, default=NV)
    pc.add_argument("--folds", type=int, default=5)
    pc.add_argument("--epochs", type=int, default=60)
    pc.add_argument("--w-changed", type=float, default=8.0)
    pc.add_argument("--device", default=None)
    pc.add_argument("--json", type=Path, default=None)
    pt = sub.add_parser("train")
    pt.add_argument("--data", type=Path, required=True, nargs="+")
    pt.add_argument("--nv", type=int, default=NV)
    pt.add_argument("--out", type=Path, required=True)
    pt.add_argument("--tau", type=float, default=0.95)
    pt.add_argument("--epochs", type=int, default=60)
    pt.add_argument("--w-changed", type=float, default=8.0)
    pt.add_argument("--device", default=None)
    a = p.parse_args(argv)
    if a.cmd == "cv":
        r = cv(a.data, a.folds, nv=a.nv, epochs=a.epochs, w_changed=a.w_changed, device=a.device)
        for k, v in r.items():
            if k != "folds":
                print("{:18s} acc {:.5f} recovery {:3d}/{:3d} = {:.1%}  base-tile targets {:3d}/{:3d} = {:.1%}  false_changes {}".format(
                    k, v["acc"], v["recovered"], v["changed"], v["recovery"],
                    v["recovered_base"], v["changed_base"], v["recovered_base"] / max(1, v["changed_base"]),
                    v["false_changes"]))
        if a.json:
            a.json.write_text(json.dumps(r, indent=1))
        return 0
    data = load_seeds(*a.data)
    pairs = [data[s] for s in sorted(data)]
    t0 = time.time()
    net = train_net(pairs, epochs=a.epochs, w_changed=a.w_changed, device=a.device, nv=a.nv)
    P = export(net, allow_matrix(pairs, a.nv), a.tau)
    np.savez_compressed(a.out, **P)
    print("trained {} maps in {:.0f}s -> {} ({} KB)".format(
        len(pairs), time.time() - t0, a.out, Path(a.out).stat().st_size // 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
