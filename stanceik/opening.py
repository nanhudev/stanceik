"""Retry a failed initial acquisition from later, reliable poses.

For a mostly upright subject tracked from behind, the initial detector can
confuse the two ends of the body. A short reverse pass over the same frames
can recover the opening. Never rotate limbs by hand or fill undetected poses.
"""

from __future__ import annotations
from pathlib import Path
import numpy as np


def vertical(row):
    sample = row.get("image")
    if not sample:
        return None
    p = np.asarray(sample)
    return float(p[27:29, 1].mean() - p[11:13, 1].mean())


def candidate(frames, limit):
    v = np.array([vertical(r) for r in frames], float)
    if len(v) < 16 or limit < 9:
        return None
    pos = np.isfinite(v) & (v > 0.1)
    if pos.mean() < 0.65 or not pos.any():
        return None
    typical = float(np.median(v[pos]))
    good = (v > 0.52 * typical) & (v < 1.65 * typical)
    starts = np.flatnonzero(np.convolve(good[:limit], np.ones(5, int), "valid") == 5)
    if not len(starts):
        return None
    n = int(starts[0])
    if n < 3 or n > 0.35 * len(v) or v[n:limit].size < 5:
        return None
    # Require a drop in detection, not just a transition from a handstand.
    if np.isfinite(v[:n]).all() or np.sum(np.isnan(v[:n]) | (v[:n] < 0)) < 3:
        return None
    if good[:n].any():
        return None
    if frames[n]["t"] - frames[0]["t"] > 1.25:
        return None
    return n, typical


def assess(frames, guesses, n, typical):
    """Require agreement on the overlapping torso before adopting the retry."""
    torso = [11, 12, 23, 24]
    delta = []
    for a, b in zip(frames[n : n + 8], guesses[n : n + 8]):
        if a["image"] and b["image"]:
            q, r = [np.array(item["image"])[torso, :2].mean(0) for item in [a, b]]
            delta.append(float(np.linalg.norm(q - r)))
    if len(delta) < 3 or np.median(delta) > 0.18 * typical:
        return False
    for row in guesses[:n]:
        h = vertical(row)
        if h is None or not 0.45 * typical < h < 1.6 * typical:
            return False
        image = np.array(row["image"])
        if np.mean(image[torso, 3]) < 0.5 or abs(image[23:25, 0].mean() - 0.5) > 0.2:
            return False
        if np.mean(image[27:29, 3]) < 0.22:
            return False
    return True


class Opening:
    """Short bounded RGB buffer, used only if tracking failed at the start."""

    def __init__(self):
        self.frames = []
        self.enabled = True
        self.extent = None

    def push(self, rgb, row):
        if not self.enabled or len(self.frames) >= 48:
            return
        if not self.frames and (vertical(row) or 0.0) > 0.1:
            self.enabled = False
            return
        if rgb is None:
            self.enabled = False
            self.frames.clear()
            return
        h, w = rgb.shape[:2]
        edge = min(h, w)
        # A portrait frame keeps its full height.
        x0 = (w - edge) // 2
        if edge < 64:
            self.enabled = False
            self.frames.clear()
            return
        self.extent = (x0, edge, w)
        roi = rgb[:, x0 : x0 + edge]
        if h > 720:
            import cv2

            roi = cv2.resize(
                roi, (max(1, round(edge * 720 / h)), 720), interpolation=cv2.INTER_AREA
            )
        self.frames.append(np.array(roi, dtype=np.uint8, order="C", copy=True))

    def recover(self, tr, model):
        images, self.frames = self.frames, []
        frames = tr["frames"]
        issue = candidate(frames, len(images))
        if not issue:
            return tr, None
        n, height = issue
        from .detect import _landmarker, _record
        from .model_setup import read_model
        import mediapipe as mp

        retry = [None] * len(images)
        x0, edge, w = self.extent
        stamp = -1
        last = frames[len(images) - 1]["t"]
        with _landmarker(mp, read_model(Path(model))) as detector:
            for i in range(len(images) - 1, -1, -1):
                t = frames[i]["t"]
                stamp = max(stamp + 1, round(1000 * (last - t)))
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=images[i])
                guess = _record(t, detector.detect_for_video(image, stamp))
                for pos in guess["image"]:
                    pos[0] = (x0 + pos[0] * edge) / w
                    pos[2] *= edge / w
                retry[i] = guess
        accepted = assess(frames, retry, n, height)
        info = dict(
            direction="reverse",
            range=[0, n],
            accepted=bool(accepted),
            buffered_frames=len(images),
        )
        if not accepted:
            return tr, info
        return dict(tr, frames=retry[:n] + frames[n:]), info
