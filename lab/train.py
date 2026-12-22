"""Fit the optional articulated temporal residual. No image synthesis."""

import argparse
from collections import Counter
import json
from pathlib import Path
import time
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from stanceik.repair import DILATIONS, LIMBS, WIDTH, residual, read_weights

from .occlusion import templates, masked_batch

N = 52


class Temporal(nn.Module):
    def __init__(self):
        super().__init__()
        self.stem = nn.Conv1d(56, WIDTH, 1)
        self.blocks = nn.ModuleList(
            nn.Conv1d(WIDTH, WIDTH, 3, padding=d, dilation=d) for d in DILATIONS
        )
        self.head = nn.Conv1d(WIDTH, 42, 1)
        nn.init.zeros_(self.head.bias)
        nn.init.zeros_(self.head.weight)

    def forward(self, x):
        h = self.stem(x.transpose(1, 2))
        for layer in self.blocks:
            h = h + F.silu(layer(h))
        return self.head(h).transpose(1, 2).reshape(len(x), -1, 14, 3)

    def export(self, path):
        def arr(tensor):
            return tensor.detach().cpu().numpy().copy()

        data = dict(
            stem=arr(self.stem.weight)[:, :, 0].T,
            stem_b=arr(self.stem.bias),
            out=arr(self.head.weight)[:, :, 0].T,
            out_b=arr(self.head.bias),
        )
        for i, layer in enumerate(self.blocks):
            data[f"w{i}"] = arr(layer.weight).transpose(2, 1, 0).reshape(-1, WIDTH)
            data[f"b{i}"] = arr(layer.bias)
        np.savez_compressed(path, **data)


def dataset(root, split):
    clips = []
    rows = json.loads((root / "manifest.json").read_text())
    sets = {}
    for row in rows:
        group = (row["source"], row["group"])
        if sets.setdefault(group, row["split"]) != row["split"]:
            raise ValueError("split_leak")
        if row["split"] != split:
            continue
        with np.load(root / row["path"], allow_pickle=False) as f:
            p = f["p"]
            trust = f["trust"]
            if len(p) < 16 or not np.isfinite(p).all():
                continue
            clips.append((p, trust, float(f["scale"]), row))
    return clips


def batch(clips, n, rng, *, noise=0.0, gaps=(6, 9, 12, 16, 20, 23)):
    # All target positions come from the supplied motion. Remove observations
    # only from the input. No boundary interpolation reads the hidden target.
    x = np.zeros((n, N, 14, 4), np.float32)
    target = np.zeros((n, N, 14, 3), np.float32)
    hide = np.zeros((n, N, 14), bool)
    gains = np.zeros(n, np.float32)
    for i in range(n):
        for _ in range(100):
            p, valid, gain, _row = clips[rng.integers(len(clips))]
            size = int(rng.choice(gaps))
            if len(p) < size + 6:
                continue
            lo = int(rng.integers(3, len(p) - size - 2))
            limb = LIMBS[rng.integers(len(LIMBS))]
            if not valid[lo - 1 : lo + size + 1, limb].all():
                continue
            break
        else:
            raise ValueError("insufficient_context")
        base = lo - (N - size) // 2
        ids = (base + np.arange(N)).clip(0, len(p) - 1)
        start = lo - base
        end = start + size
        target[i] = p[ids]
        z = x[i]
        z[:, :, :3] = p[ids]
        z[:, :, 3] = valid[ids]
        z[~valid[ids], :3] = 0.0
        if noise:
            z[:, :, :3] += (
                rng.standard_normal((N, 14, 3)) * rng.uniform(0.0, noise) * z[:, :, 3:]
            )
        hide[i, start:end, limb] = True
        mix = np.arange(1, size + 1)[:, None, None] / (size + 1)
        z[start:end, limb, :3] = (
            z[start - 1, limb, :3] * (1 - mix) + z[end, limb, :3] * mix
        )
        z[start:end, limb, 3] = 0.0
        gains[i] = gain
    return x, target, hide, gains


def mixed_batch(clips, n, rng, patterns=None, fraction=0.5, noise=0.0):
    count = round(n * fraction) if patterns is not None else 0
    if count == 0:
        return batch(clips, n, rng, noise=noise)
    if count == n:
        return masked_batch(clips, n, rng, patterns)
    blocks = [
        batch(clips, n - count, rng, noise=noise),
        masked_batch(clips, count, rng, patterns),
    ]
    return tuple(np.concatenate(a) for a in zip(*blocks))


def error_table(model, clips, rng, device, iterations=4, patterns=None):
    rows = {}
    model.eval()
    for source in sorted({item[3]["source"] for item in clips}):
        subset = [c for c in clips if c[3]["source"] == source]
        base, ours = [], []
        with torch.no_grad():
            for _ in range(iterations):
                x, y, mask, gain = mixed_batch(subset, 64, rng, patterns, 1.0)
                z = torch.from_numpy(x.reshape(len(x), N, 56)).to(device)
                corr = model(z).cpu().numpy()
                for p, seq in ((x[:, :, :, :3], base), (x[:, :, :, :3] + corr, ours)):
                    dist = np.linalg.norm(p - y, axis=-1) * gain[:, None, None] * 100.0
                    seq.extend(dist[mask].tolist())
        rows[source] = dict(
            clips=len(subset),
            groups=len(set(r[3]["group"] for r in subset)),
            samples=len(base),
            linear_cm=float(np.mean(base)),
            residual_cm=float(np.mean(ours)),
            linear_p95_cm=float(np.percentile(base, 95)),
            residual_p95_cm=float(np.percentile(ours, 95)),
        )
    return rows


def fit(
    root,
    out,
    device,
    steps,
    seed,
    threads,
    batch_size,
    observations=None,
    visible_fraction=0.5,
    noise=0.009,
):
    if not 0 <= visible_fraction <= 1 or not 0 <= noise <= 0.1:
        raise ValueError("augmentation")
    train_patterns = templates(observations, "train", N) if observations else None
    val_patterns = templates(observations, "val", N) if observations else None
    out.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    clips = dataset(root, "train")
    val = dataset(root, "val")
    data = json.loads((root / "manifest.json").read_text())
    (out / "manifest.json").write_text(json.dumps(data, indent=2) + "\n")
    print(
        Counter(c[3]["source"] for c in clips),
        sum(len(r[0]) for r in clips),
        flush=True,
    )
    params = dict(
        steps=steps,
        seed=seed,
        batch_size=batch_size,
        threads=threads,
        device=device,
        visible_fraction=visible_fraction if observations else 0,
        noise=noise,
        torch=torch.__version__,
        numpy=np.__version__,
        observations=[a.info() for a in (train_patterns, val_patterns) if a],
    )
    print(params, flush=True)
    (out / "settings.json").write_text(json.dumps(params, indent=2) + "\n")
    model = Temporal().to(device)
    optim = torch.optim.AdamW(model.parameters(), lr=0.0015)
    scheduler = torch.optim.lr_scheduler.OneCycleLR(
        optim, 0.0025, total_steps=steps, pct_start=0.1
    )
    best = float("inf")
    history = []
    start = time.monotonic()
    for k in range(1, steps + 1):
        model.train()
        x, y, mask, _ = mixed_batch(
            clips, batch_size, rng, train_patterns, visible_fraction, noise
        )
        x, y, mask = (
            torch.from_numpy(a).to(device) for a in (x, y, mask.astype(np.float32))
        )
        opt = model(x.flatten(2)) + x[:, :, :, :3]
        err = F.smooth_l1_loss(opt, y, beta=0.02, reduction="none")
        loss = (mask[:, :, :, None] * err).sum() / mask.sum()
        speed = (opt[:, 1:] - opt[:, :-1]) - (y[:, 1:] - y[:, :-1])
        at_edge = torch.maximum(mask[:, 1:], mask[:, :-1])
        loss += 0.5 * (at_edge[:, :, :, None] * speed.abs()).sum() / at_edge.sum()
        optim.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optim.step()
        scheduler.step()
        if k % 100 and k != steps and k != 1:
            continue
        rows = error_table(model, val, np.random.default_rng(804), device, iterations=2)
        if val_patterns:
            measured = error_table(
                model,
                val,
                np.random.default_rng(805),
                device,
                iterations=2,
                patterns=val_patterns,
            )
            rows.update({key + "+visibility": data for key, data in measured.items()})
        score = np.mean([r["residual_cm"] for r in rows.values()])
        if score < best:
            model.export(out / "motion.npz")
            best = score
        item = {"step": k, "validation": rows, "elapsed_s": time.monotonic() - start}
        history.append(item)
        print(
            k,
            round(item["elapsed_s"], 2),
            {s: round(r["residual_cm"], 3) for s, r in rows.items()},
            flush=True,
        )
        (out / "validation.json").write_text(json.dumps(history, indent=2) + "\n")
    features = batch(val, 1, rng)[0].reshape(1, N, 56)
    model.export(out / "last.npz")
    with torch.no_grad():
        actual = model(torch.from_numpy(features).to(device))[0].cpu().numpy()
    inference = residual(features[0], read_weights(out / "last.npz"))
    print("cpu_forward_max", float(np.max(np.abs(inference - actual))), flush=True)
    np.testing.assert_allclose(inference, actual, atol=2e-5)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--steps", type=int, default=3000)
    p.add_argument("--seed", type=int, default=47)
    p.add_argument("--threads", type=int, default=3)
    p.add_argument("--batch-size", type=int, default=48)
    p.add_argument("--device", default="cpu")
    p.add_argument("--observations", type=Path)
    p.add_argument("--visible-fraction", type=float, default=0.5)
    p.add_argument("--noise", type=float, default=0.009)
    fit(**vars(p.parse_args()))
