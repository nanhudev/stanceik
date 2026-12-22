"""Analytic fixtures here exercise geometry and indexing only."""

import numpy as np
import pytest
from stanceik import heading, identity, solver as s


def pose(yaw):
    n = len(yaw)
    p = np.zeros((n, 33, 3))
    for j, half, h in [
        (11, 0.19, 0.5),
        (23, 0.1, 0.0),
        (15, 0.21, -0.13),
        (27, 0.12, -0.8),
    ]:
        p[:, j] = heading._side(yaw) * half
        p[:, j + 1] = -p[:, j]
        p[:, j : j + 2, 1] = h
    p[:, 7, 0] = 0.08
    p[:, 8, 0] = -0.08
    confidence = np.ones((n, 33))
    confidence[:, 15] = 0.37
    return p, confidence, p[:, :, :2] * 400, confidence * 0.99


@pytest.mark.parametrize("stride", [1, 2, 3])
def test_swaps_and_confidence_are_aligned(stride):
    t = np.arange(90) / 30.0
    clean = pose(np.zeros(len(t)))
    dirty = [a.copy() for a in clean]
    for a in dirty:
        for l, r in ((11, 12), (23, 24), (15, 16), (27, 28), (7, 8)):
            a[30:36, [l, r]] = a[30:36, [r, l]]
    start = np.arange(0, len(t), stride)
    blocks = (start, start + stride - 1) if stride > 1 else None
    flipped = identity.reconcile(t, blocks, *dirty)
    np.testing.assert_equal(np.flatnonzero(flipped), np.arange(30, 36))
    for a, b in zip(clean, dirty):
        np.testing.assert_array_equal(a, b)


def test_gap_or_unreliable_pose_cannot_flip_sides():
    t = np.arange(48) / 30.0
    yaw = np.r_[np.zeros(20), np.full(5, np.pi), np.zeros(23)]
    p, w, im, ic = pose(yaw)
    ic[20:25] = 0.0
    assert not identity.reconcile(t, None, p, w, im, ic).any()
    t[20:] += 0.4
    t[25:] += 0.3
    assert not identity.reconcile(t, None, *pose(yaw)).any()


@pytest.mark.parametrize(
    "velocity", [[2.0, 0.0, 0.0], [0.0, 0.0, -2.0], [0.0, 0.0, 0.0]]
)
def test_sideways_and_reverse_have_no_forward_bias(velocity):
    t = np.arange(90) / 30.0
    p, w, *_ = pose(np.zeros(len(t)))
    body = s._bones(p, w, 1 / 30)[0]
    root = t[:, None] * np.asarray(velocity)
    original = root.copy()
    yaw, _ = heading._torso(body, w, root, t, 1 / 30.0, 1.0)
    np.testing.assert_allclose(yaw, 0.0, atol=1.0e-6)
    np.testing.assert_array_equal(root, original)


@pytest.mark.parametrize("fps", [15, 30, 60, 120])
def test_two_continuous_spins_keep_direction_through_wrap(fps):
    t = np.arange(fps * 3 + 1) / fps
    angle = (4 * np.pi * t / 3) - 0.33
    p, w, im, ic = pose(angle)
    assert not identity.reconcile(t, None, p, w, im, ic).any()
    body = s._bones(p, w, 1 / fps)[0]
    _, (fwd, _) = heading._torso(body, w, np.zeros((len(t), 3)), t, 1 / fps, 1.0)
    yaw = np.unwrap(np.arctan2(fwd[:, 0], fwd[:, 2]))
    assert abs(np.ptp(yaw) - 4 * np.pi) < 0.52
    assert np.min(np.diff(yaw)) > -0.02
    assert np.max(np.abs(yaw[4:-4] - angle[4:-4])) < 0.13


def test_remain_in_anatomical_plane_despite_one_frame_pole_reversal():
    t = np.arange(40) / 30.0
    base = np.zeros((len(t), 3))
    ankle = base - [0.0, 0.77, 0.0]
    pole = base + [0.0, -0.36, 0.15]
    pole[20, 2] *= -1
    knee, tip = s._ik(
        base,
        ankle,
        pole,
        (0.44, 0.41),
        np.broadcast_to(s._FWD, base.shape),
        1 / 30,
        solved_pole=True,
    )
    assert np.all(knee[:, 2] > 0.1)
    np.testing.assert_allclose(tip, ankle, atol=1.0e-8)
    np.testing.assert_allclose(np.linalg.norm(knee, axis=1), 0.44)
    np.testing.assert_allclose(np.linalg.norm(knee - tip, axis=1), 0.41)


def test_soft_approach_still_pins_both_ends_of_shoe():
    t = np.arange(40) / 30.0
    axis = np.tile([0.0, -0.8, 0.6], (40, 1))
    locked = np.tile([0.0, 0.0, 1.0], (40, 1))
    flags = np.zeros((40, 2), bool)
    flags[10:22, 1] = True
    flags[14:26, 0] = True
    result = heading.pivot(axis, locked, flags, t)
    np.testing.assert_array_equal(result[14:22], locked[14:22])
    assert np.min(result[14:26, 1]) >= 0
    assert np.max(result[10:22, 1]) <= 0
    assert np.max(np.linalg.norm(np.diff(result, axis=0), axis=1)) < 0.56
    np.testing.assert_allclose(np.linalg.norm(result, axis=1), 1.0)
