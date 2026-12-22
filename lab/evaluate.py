"""Frozen, subject-disjoint temporal completion probe. No training dependencies."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from stanceik.repair import LIMBS, read_weights, residual
from stanceik.solver import _smooth


def holdout(root):
    sets = {}
    labels = {}
    for row in json.loads((root / "manifest.json").read_text()):
        key = (row["source"], row["group"])
        if sets.setdefault(key, row["split"]) != row["split"]:
            raise ValueError("split_leak")
        digest = row.get("sha256")
        if digest and labels.setdefault(digest, row["split"]) != row["split"]:
            raise ValueError("duplicate")
        if row["split"] != "test":
            continue
        path = (root / row["path"]).resolve()
        if root.resolve() not in path.parents:
            raise ValueError("clip_path")
        with np.load(path, allow_pickle=False) as seq:
            if seq["split"].item() != "test":
                raise ValueError("clip_split")
            yield row, seq["p"], seq["trust"], float(seq["scale"])


def probe(p, trust, scale, size, limb, rng, weights):
    # Each window uses only observed torso, time and unmasked coordinates.
    seen = trust[:, limb].all(axis=1)
    if len(p) < size + 6:
        return
    starts = (
        np.flatnonzero(
            np.lib.stride_tricks.sliding_window_view(seen, size + 6).all(axis=1)
        )
        + 3
    )
    if not len(starts):
        return
    a = int(rng.choice(starts))
    b = a + size
    start = max(0, a - 30)
    stop = min(len(p), b + 30)
    target = p[start:stop]
    valid = trust[start:stop].copy()
    a -= start
    b -= start
    valid[a:b, limb] = False
    z = np.zeros((*valid.shape, 4), dtype="f")
    z[:, :, 3] = valid
    t = np.arange(len(target)) / 30
    for j in range(valid.shape[1]):
        ok = valid[:, j]
        if not ok.any():
            continue
        for axis in range(3):
            z[:, j, axis] = np.interp(t, t[ok], target[ok, j, axis])
    ref = target[a:b, limb]
    line = z[a:b, limb, :3]
    spline = np.stack(
        [
            _smooth(z[:, j, :3], valid[:, j].astype(float), t, 6.1, 0.046)[a:b]
            for j in limb
        ],
        axis=1,
    )
    corr = residual(z.reshape(len(z), -1), weights)[a:b, limb]
    return np.stack(
        [
            np.linalg.norm(pred - ref, axis=-1) * scale * 100
            for pred in (line, spline, line + np.clip(corr, -0.6, 0.6))
        ],
        axis=2,
    ).reshape(-1, 3)


def stats(arrays):
    e = np.concatenate(arrays)
    return dict(
        windows=len(arrays),
        joint_samples=len(e),
        mean_cm=np.mean(e, axis=0).round(4).tolist(),
        p95_cm=np.percentile(e, 95, axis=0).round(4).tolist(),
        wins_vs_linear=int(sum(x[:, 2].mean() < x[:, 0].mean() for x in arrays)),
        wins_vs_smooth=int(sum(x[:, 2].mean() < x[:, 1].mean() for x in arrays)),
    )


def evaluate(root, checkpoint):
    weights = read_weights(checkpoint)
    results = defaultdict(lambda: defaultdict(list))
    groups = defaultdict(set)
    counts = Counter()
    for row, p, trust, scale in holdout(root):
        src = row["source"]
        groups[src].add(row["group"])
        counts[src] += 1
        seed = int(
            sha256(("blind-1/" + src + "/" + row["id"]).encode()).hexdigest()[:16], 16
        )
        rng = np.random.default_rng(seed)
        for n in (6, 9, 12, 16, 20, 23):
            for i, limb in enumerate(LIMBS):
                e = probe(p, trust, scale, n, limb, rng, weights)
                if e is None:
                    continue
                for label in ("all", str(n), "arm" if i < 2 else "leg"):
                    results[src][label].append(e)
    return dict(
        sha256=sha256(checkpoint.read_bytes()).hexdigest(),
        order=["linear", "robust_whittaker", "temporal"],
        sources={
            s: dict(
                clips=counts[s],
                groups=len(groups[s]),
                **{k: stats(v) for k, v in rows.items()},
            )
            for s, rows in results.items()
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("weights", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.folder, args.weights), allow_nan=False, indent=2))
