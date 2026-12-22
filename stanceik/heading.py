"""Reconcile independent body, shoe and floor observations for upright locomotion."""

from __future__ import annotations
import numpy as np
from scipy.linalg import solveh_banded
from . import solver as s


def _forward(yaw):
    return np.column_stack((np.sin(yaw), np.zeros_like(yaw), np.cos(yaw)))


def _side(yaw):
    return np.column_stack((np.cos(yaw), np.zeros_like(yaw), -np.sin(yaw)))


def _path(evidence, dt):
    # Search on the circle so that a brief front/back inversion does not
    # force a full turn, or create an unwrap discontinuity at +/- pi.
    # Above 45 Hz, an ordinary turn can move less than a grid cell per
    # frame. Solve at ~30 Hz after low-pass filtering, including both ends.
    if dt < 1 / 45 and len(evidence) > 3:
        last = len(evidence) - 1
        source = np.arange(len(evidence))
        n = max(2, int(round(last * dt * 30)) + 1)
        dst = np.linspace(0.0, last, n)
        filtered = s._blur(evidence, 0.012, dt)
        coarse = np.column_stack([np.interp(dst, source, c) for c in filtered.T])
        return np.interp(source, dst, _grid(coarse, dt * last / (n - 1)))
    return _grid(evidence, dt)


def _grid(evidence, dt):
    grid = np.arange(72) * (np.pi / 36)
    likelihood = -np.einsum("ij,kj->ik", evidence, _forward(grid))
    jump = np.abs((grid[:, None] - grid + np.pi) % (2 * np.pi) - np.pi)
    step = max(1e-3, dt)
    displacement = jump / (30 * step)
    penalty = 8.0 * displacement**2 + 35 * np.maximum(displacement - 0.28, 0) ** 2
    back = np.empty_like(likelihood, dtype=np.int16)
    best = likelihood[0]
    for i in range(1, len(back)):
        cost = best[None, :] + penalty
        back[i] = np.argmin(cost, axis=1)
        best = likelihood[i] + np.min(cost, axis=1)
    result = np.empty(len(back), dtype=np.int16)
    result[-1] = np.argmin(best)
    for i in range(len(result) - 1, 0, -1):
        result[i - 1] = back[i, result[i]]
    return s._blur(np.unwrap(grid[result]), 0.048, dt)


def _torso(body, wc, root, t, dt, scale):
    votes = np.zeros_like(root)
    axes = []
    for name, j, width in (("Hip", 23, 0.21), ("Shoulder", 11, 0.38)):
        span = body["Left" + name] - body["Right" + name]
        side = s._unit(span, [1.0, 0.0, 0.0])
        confidence = np.minimum(wc[:, j], wc[:, j + 1])
        direction = np.cross(side, s._UP)
        weight = np.clip(np.linalg.norm(span, axis=1) / (width * scale), 0.0, 1.0)
        votes += direction * (weight * confidence)[:, None]
        axes.append((name, span, side, confidence))
    velocity = s._velocity(s._blur(root, 0.1, dt), t)
    velocity[:, 1] = 0.0
    speed = np.linalg.norm(velocity, axis=1) / scale
    travel = s._unit(velocity, [0.0, 0.0, 0.0])
    # Only reinforce travel when persistent bilateral observations support it.
    # Walking backward, strafing and spinning remain possible.
    agreement = s._blur(s._dot(travel, votes)[:, 0], 0.2, dt)
    use = np.clip((agreement - 0.45) / 0.85, 0.0, 1.0) * np.clip(
        (speed - 0.35) / 1.1, 0.0, 1.0
    )
    yaw = _path(votes + travel * use[:, None], dt)
    directions = []
    for name, span, side, confidence in axes:
        turn = -s._dot(side, _forward(yaw))[:, 0]
        residual = s._blur(0.40 * np.tanh(turn / 0.4) * confidence, 0.058, dt)
        tilt = s._blur(np.clip(side[:, 1], -0.42, 0.42), 0.035, dt)
        lateral = _side(yaw + residual) * np.sqrt(1 - tilt[:, None] ** 2)
        lateral[:, 1] = tilt
        pivot = (body["Left" + name] + body["Right" + name]) / 2
        for i, label in enumerate(("Left", "Right")):
            body[label + name] = (
                pivot + (0.5 - i) * lateral * np.linalg.norm(span, axis=1)[:, None]
            )
        directions.append(_forward(yaw + residual))
    return yaw, directions


def reconcile(body, arms, legs, wc, root, t, dt, scale, ground):
    yaw, (pelvis, shoulders) = _torso(body, wc, root, t, dt, scale)
    markers = []
    for i, leg in enumerate(legs):
        a, b, _ = arms[i]
        arms[i] = (a, b, -shoulders)
        projection = ground[:, 2 * i + 1] - ground[:, 2 * i]
        floor = np.column_stack(
            (projection[:, 0], np.zeros(len(yaw)), -projection[:, 1])
        )
        ratio = np.linalg.norm(floor, axis=1) / leg.sole
        trust = np.clip(1 - np.abs(ratio - 1) / 0.9, 0.0, 1.0)
        raw = leg.axis
        measured = raw + (0.55 * trust)[:, None] * s._unit(floor, [0.0, 0.0, 0.0])
        conf = np.minimum(wc[:, 29 + i], wc[:, 31 + i])
        # A rear-facing heel/toe swap should have little leverage over yaw.
        x = s._dot(measured, _side(yaw))[:, 0]
        z = s._dot(measured, _forward(yaw))[:, 0]
        turn = np.arctan2(x, 1.35 + np.maximum(0, z)) * np.clip(z + 0.55, 0.0, 1.0)
        heading = yaw + s._blur(turn * conf, 0.05, dt)
        pitch = s._blur(np.clip(raw[:, 1], -0.96, 0.80), 0.025, dt)
        axis = _forward(heading) * np.sqrt(1 - pitch[:, None] ** 2)
        axis[:, 1] = pitch
        up = s._perp(s._UP, axis)
        roll = s._blur(np.clip(s._dot(leg.up, _side(heading)), -0.30, 0.30), 0.04, dt)
        up = s._unit(up + roll * _side(heading))
        legs[i] = leg._replace(forward=pelvis, axis=axis, up=up)
        heel = leg.ankle - axis * leg.along - up * leg.height
        markers.extend([heel, heel + leg.sole * axis])
    return np.stack(markers, axis=1)


def elbow_plane(axis, bend, hint, reach, dt):
    """Infer elbow bend about a moving shoulder-wrist line, preserving swing."""
    # A minimum-rotation frame decouples body movement from elbow swivel.
    guide = np.empty_like(axis)
    guide[0] = hint[0]
    for i in range(1, len(axis)):
        prev, curr = axis[i - 1], axis[i]
        cosine = prev @ curr
        if cosine < -0.999:
            guide[i] = hint[i]
        else:
            # Parallel transport along the shorter great-circle arc.
            guide[i] = guide[i - 1] - (guide[i - 1] @ curr) / (1.0 + cosine) * (
                prev + curr
            )
    guide = s._perp(guide, axis, hint)
    transverse = np.cross(axis, guide)
    length = np.linalg.norm(bend, axis=1, keepdims=True)
    weight = np.clip(length / (0.16 * reach), 0.0, 1.0)
    obs = s._unit(bend, hint) * weight + (0.20 + 0.45 * (1.0 - weight)) * hint
    votes = np.concatenate(
        (s._dot(obs, transverse), np.zeros_like(length), s._dot(obs, guide)), axis=1
    )
    angle = _path(votes, dt)
    return guide * np.cos(angle[:, None]) + transverse * np.sin(angle[:, None])


def pivot(axis, locked, mask, t):
    """Approach a flat stance through the heel/toe pivot without a snap."""
    flat = mask.all(1)
    source = np.where(flat[:, None], locked, axis)
    yaw = np.unwrap(np.arctan2(source[:, 0], source[:, 2]))
    pitch = np.arcsin(np.clip(source[:, 1], -1.0, 1.0))

    # Angle-space bending energy. Equality constraints on fully planted
    # intervals, unilateral constraints for a single supported marker.
    acc = s._accel(t)
    energy = (acc.T @ acc) * (2 * np.pi * 3.25) ** -4

    def fit(angle, pin):
        # Remove known DOFs without soft weights or a velocity extrapolation.
        band = np.zeros((3, len(t)))
        band[0] = np.where(pin, 1.0, 1.0 + energy.diagonal())
        for k in (1, 2):
            band[k, :-k] = np.where(pin[k:] | pin[:-k], 0.0, energy.diagonal(-k))
        fixed = np.where(pin, angle, 0.0)
        rhs = np.where(pin, angle, angle - energy @ fixed)
        return solveh_banded(band, rhs, lower=True)

    smoothed = fit(yaw, flat)
    pin = flat.copy()
    for _ in range(4):
        pitch[pin] = 0.0
        incline = fit(pitch, pin)
        violated = ((incline < 0) & mask[:, 0]) | ((incline > 0) & mask[:, 1])
        if not np.any(violated & ~pin):
            break
        pin |= violated
    incline[pin] = 0.0
    out = _forward(smoothed) * np.cos(incline[:, None])
    out[:, 1] = np.sin(incline)
    out[flat] = locked[flat]
    return out
