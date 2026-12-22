"""Learn *visibility patterns* from unlabelled video, never pose targets.

Two people can swap detector slots. A mask describes what was visible in a
slot at a time, not a person's trajectory. We read neither RGB nor coordinates.
"""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import numpy as np

from stanceik.repair import BODY, LIMBS
from stanceik.evidence import intervals


@dataclass
class Patterns:
    observed: np.ndarray
    supervised: np.ndarray
    videos: np.ndarray
    split: str
    source_hash: str

    def info(self):
        return dict(
            split=self.split,
            windows=len(self.observed),
            videos=len(set(self.videos.tolist())),
            samples=int(self.supervised.sum()),
            sha256=self.source_hash,
        )


def templates(path, split, length=52):
    """Use disjoint source subjects and real missing runs bracketed by observations."""
    path = Path(path)
    if split not in ("train", "val"):
        raise ValueError("mask_split")
    with np.load(path, allow_pickle=False) as v:
        ids = v["video_id"]
        sets = v["split"]
        subs = v["subject_mask"]
        train = sets == "train"
        val = sets == "val"
        if (subs[train].any(0) & subs[val].any(0)).any() or set(ids[train]) & set(
            ids[val]
        ):
            raise ValueError("observation_leak")
        if not v["observation_only"].item():
            raise ValueError("expected_visibility")
        columns = [v["mp_indices"].tolist().index(j) for j in BODY]
        valid = v["observed"][sets == split][:, :, :, columns].astype(bool)
        selected = ids[sets == split]
        rate = float(v["fps"])
    if not 1 < rate <= 200:
        raise ValueError("mask_fps")
    t = np.arange(valid.shape[1]) / rate
    grid = np.arange(int(t[-1] * 30) + 1) / 30
    nearest = np.minimum(len(t) - 1, np.floor(grid * rate + 0.5).astype(int))
    torso = (0, 1, 6, 7)
    windows = []
    for k, clip in zip(selected, valid):
        for slot in range(clip.shape[1]):
            observed = clip[nearest, slot]
            core = observed[:, torso].all(1)
            supervised = np.zeros_like(observed)
            starts = set()
            for j in sum(LIMBS, ()):
                for a, b in intervals(~observed[:, j]):
                    if not (3 <= b - a <= 24 and a >= 2 and b + 2 <= len(grid)):
                        continue
                    if not (
                        core[a:b].all()
                        and observed[a - 2 : a, j].all()
                        and observed[b : b + 2, j].all()
                    ):
                        continue
                    supervised[a:b, j] = True
                    starts.add(min(len(grid) - length, max(0, (a + b - length) // 2)))
            for start in sorted(starts):
                stop = start + length
                vis = observed[start:stop].copy()
                # Torso support is supplied by the base pose, matching the runtime gate.
                vis[:, torso] = True
                use = supervised[start:stop].copy()
                for j in sum(LIMBS, ()):
                    for a, b in intervals(use[:, j]):
                        if a < 2 or b + 2 > length:
                            use[a:b, j] = False
                if start >= 0 and use.any():
                    windows.append((vis, use, k))
    if not windows:
        raise ValueError("no_visibility_runs")
    return Patterns(
        *map(np.stack, zip(*windows)),
        split,
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )


def interpolate(x, seen):
    """Fill coordinates from visible samples only. A wholly hidden joint stays at 0."""
    n = x.shape[1]
    i = np.arange(n)[None, :, None]
    left = np.maximum.accumulate(np.where(seen, i, -1), axis=1)
    right = np.minimum.accumulate(np.where(seen, i, n)[:, ::-1], axis=1)[:, ::-1]
    a = np.where(left < 0, right, left).clip(0, n - 1)
    b = np.where(right >= n, left, right).clip(0, n - 1)
    w = ((i - a) / np.maximum(1, b - a)).astype("f")[..., None]
    x = np.where(seen[..., None], x, 0.0)
    u, j = np.arange(len(x))[:, None, None], np.arange(x.shape[2])[None, None, :]
    return x[u, a, j] * (1 - w) + x[u, b, j] * w


def masked_batch(clips, n, rng, patterns):
    """Superpose real visibility windows on independent, measured motions."""
    length = patterns.observed.shape[1]
    x = np.zeros((n, length, 14, 4), np.float32)
    target = np.zeros((n, length, 14, 3), np.float32)
    hide = np.zeros((n, length, 14), bool)
    gains = np.zeros(n, np.float32)
    for i in range(n):
        for _ in range(120):
            p, trust, gain, meta = clips[rng.integers(len(clips))]
            if len(p) < length or meta["split"] != patterns.split:
                continue
            idx = rng.integers(len(patterns.observed))
            start = rng.integers(len(p) - length + 1)
            sl = slice(start, start + length)
            trusted = trust[sl].all(0)
            use = patterns.supervised[idx] & trusted
            if not use.any():
                continue
            if not trusted[[0, 1, 6, 7]].all():
                continue
            break
        else:
            raise ValueError("insufficient_trusted_context")
        target[i] = p[sl]
        hide[i] = use
        x[i, :, :, 3] = trust[sl] & patterns.observed[idx]
        gains[i] = gain
    x[:, :, :, :3] = interpolate(target, x[:, :, :, 3] > 0)
    return x, target, hide, gains
