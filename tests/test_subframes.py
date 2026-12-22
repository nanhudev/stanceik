"""Read exported GLBs back at four times the source rate with an independent FK."""

import numpy as np
import pytest
from stance_retarget.motion import load_clip
from stanceik.rig import make_rig
from stanceik.export import save
from stanceik.subframes import rotations


def squat():
    # A short analytic two-link chain. Feet and arm lengths are invariant.
    t = np.arange(16) / 15.0
    rise = 0.68 + 0.13 * np.cos(2 * np.pi * t)
    hips = np.column_stack((0 * t, rise + 0.08, 0.22 * np.sin(2 * np.pi * t)))
    p = {"Hips": hips}
    for name, h in (("Spine", 0.25), ("Chest", 0.51), ("Neck", 0.61), ("Head", 0.78)):
        p[name] = hips + [0, h, 0]
    for side, sgn in (("Left", 1.0), ("Right", -1.0)):
        for k, x in (("Shoulder", 0.19), ("Elbow", 0.47), ("Wrist", 0.74)):
            p[side + k] = hips + [x * sgn, 0.51, 0]
        h = p[side + "Hip"] = hips + [0.10 * sgn, 0.0, 0.0]
        a = p[side + "Ankle"] = np.zeros_like(h) + [0.1 * sgn, 0.08, 0.0]
        delta = h - a
        dist = np.linalg.norm(delta, axis=1)
        normal = np.cross([1.0, 0.0, 0.0], delta) / dist[:, None]
        p[side + "Knee"] = (h + a) * 0.5 + normal * np.sqrt(
            0.44**2 - 0.25 * dist[:, None] ** 2
        )
        p[side + "Heel"] = a + [0.0, -0.08, -0.055]
        p[side + "Toe"] = a + [0.0, -0.08, 0.16]
    rig = make_rig(dict(t=t, joints=p, contacts=np.ones((len(t), 2), bool), fps=15))
    return rig, p


def test_inbetween_fk_and_original_samples(tmp_path):
    rig, p = squat()
    flags = np.ones((len(rig.time), 4), bool)
    keys = rotations(rig, flags)
    assert set(keys) == {
        side + joint for side in ("Left", "Right") for joint in ("Hip", "Knee", "Ankle")
    }
    for t, q in keys.values():
        assert len(t) > len(rig.time) and np.all(np.diff(t) > 0)
        assert np.isin(rig.time, t).all()
        np.testing.assert_allclose(np.linalg.norm(q, axis=1), 1.0, atol=1.0e-6)
    save(rig, tmp_path, "plain")
    save(rig, tmp_path, "pinned", leg_keys=keys)
    residual = []
    for key in ("plain", "pinned"):
        clip = load_clip(tmp_path / (key + ".glb"), contacts="infer", fps=60)
        for name in ("Hips", "LeftKnee", "LeftToe", "RightAnkle", "RightHeel"):
            np.testing.assert_allclose(clip.points[name][::4], p[name], atol=2.0e-6)
        residual.append(
            max(
                np.max(np.linalg.norm(clip.points[k] - p[k][0], axis=1))
                for k in ("LeftToe", "RightHeel")
            )
        )
    assert residual[0] > 0.001
    assert residual[1] < min(0.0005, 0.20 * residual[0])


def test_no_keys_in_flight_or_on_opposite_foot():
    rig, _ = squat()
    flags = np.zeros((len(rig.time), 4), bool)
    assert rotations(rig, flags) == {}
    flags[2:8, 1] = True
    keys = rotations(rig, flags)
    assert keys and all(k.startswith("Left") for k in keys)
    for t, _ in keys.values():
        extra = t[~np.isin(t, rig.time)]
        assert extra.min() > rig.time[2] and extra.max() < rig.time[7]
    with pytest.raises(ValueError, match="marker_flags"):
        rotations(rig, flags[:, :2])
    with pytest.raises(ValueError, match="interpolation_tolerance"):
        rotations(rig, flags, tolerance_mm=0.0)
