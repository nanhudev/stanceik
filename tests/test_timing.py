"""Causal filtering, reacquisition and support-preserving geometry."""

from copy import deepcopy
import numpy as np
import pytest
from stanceik import cadence, opening, trajectory
from bench import pair


def test_duplicate_runs_with_irregular_times():
    dt = np.resize([0.034, 0.032, 0.036], 18)
    time = np.cumsum(dt)
    flags = np.tile([False, True, False], 6)[:-1]
    a, b = cadence.groups(time, flags)
    np.testing.assert_array_equal(a, [0, 1, 3, 4, 6, 7, 9, 10, 12, 13, 15, 16])
    np.testing.assert_array_equal(b, [0, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 17])
    path = np.column_stack((time**2, np.sin(time)))
    fitted = cadence.linear(path, time, a)
    np.testing.assert_allclose(fitted[a], path[a])
    for j in range(2):
        np.testing.assert_allclose(fitted[:, j], np.interp(time, time[a], path[a, j]))
    pts = np.broadcast_to(path[:, None, :], (18, 2, 2)).copy()
    confidence = np.ones((18, 2))
    confidence[2, 1] = 0.0
    cadence.settle(time, (a, b), pts, confidence)
    np.testing.assert_allclose(pts[a, 0], path[b])
    np.testing.assert_allclose(pts[1, 1], path[1])
    assert confidence[2, 1] == 0


def test_skip_full_rate_and_long_holds():
    t = np.arange(60) / 30
    assert cadence.groups(t, np.zeros(59, bool)) is None
    assert cadence.groups(t, np.r_[np.ones(33, bool), np.zeros(26, bool)]) is None
    assert cadence.groups(t, np.ones(59, bool)) is None
    with pytest.raises(ValueError):
        cadence.groups(t, [True, False])


def test_distinguish_still_camera_from_duplicate():
    pytest.importorskip("cv2")
    a = np.full((192, 256), 128, dtype=np.uint8)
    b = a.copy()
    b[60:75, 110:120] = 60
    assert cadence.repeated(a, a)
    assert not cadence.repeated(a, b)


def test_reacquisition_guards():
    a, *_ = pair.fixture(occlude=False, noise=False)
    src = a["frames"]
    stable = deepcopy(src)
    # This fixture supplies one stable, full-body view.
    assert opening.candidate(src, 48) is None
    for row in src[:8]:
        for p in row["image"]:
            p[1] = 1.0 - p[1]
    assert opening.candidate(src, 48) is None
    src[6]["image"] = src[6]["world"] = []
    n, h = opening.candidate(src, 48)
    assert n == 8
    assert opening.assess(src, stable, n, h)
    assert not opening.assess(src, src, n, h)
    for row in stable[n : n + 8]:
        for p in row["image"]:
            p[0] += 0.4
    assert not opening.assess(src, stable, n, h)
    assert opening.candidate(src, 10) is None


def test_opening_memory_bound():
    x = opening.Opening()
    rgb = np.zeros((72, 112, 3), dtype=np.uint8)
    for i in range(330):
        x.push(rgb, {"image": []})
    assert len(x.frames) == 48 and x.frames[0].shape == (72, 72, 3)
    x.push(None, {"image": []})
    assert not any(np.shares_memory(rgb, f) for f in x.frames)
    y = opening.Opening()
    y.push(rgb, {"image": []})
    y.push(None, {"image": []})
    assert not y.enabled and not y.frames


def test_long_shared_anchor_and_roll():
    mask = np.zeros((180, 4), bool)
    mask[:70, 0] = True
    mask[45:130, 1] = True
    mask[130:140, 0] = True
    mask[:, 2:] = True
    T, ids = trajectory.map_rows(mask)
    x = np.random.default_rng(2032).standard_normal(len(ids))
    values = (T @ x).reshape(180, 5, 3)
    assert not values[[0, -1], 0][:, [0, 2]].any()
    np.testing.assert_allclose(values[:130, 3].std(0), 0.0, atol=1.0e-12)
    np.testing.assert_allclose(values[:, 4].std(0), 0.0, atol=1.0e-12)
    assert not values[:140, 3, 1].any()
    assert values[129, 3, 0] != values[130, 3, 0]
    assert values[140, 3, 1] != 0


def test_marker_visibility_batches_keep_targets_hidden():
    from lab.occlusion import Patterns, masked_batch

    gen = np.random.default_rng(21)
    obs = np.ones((1, 52, 14), bool)
    obs[:, 19:34, 10:14] = False
    mask = Patterns(obs, ~obs, np.array([22]), "train", "")
    x = gen.normal(size=(52, 14, 3)).astype("f")

    def sample(x):
        clips = [(x, np.ones(x.shape[:2], bool), 1.0, dict(split="train"))]
        return masked_batch(clips, 4, gen, mask)

    features, ref, masked, gain = sample(x)
    x[19:34, 10:14] += 500.0
    again, ref2, *_ = sample(x)
    assert np.array_equal(features, again)
    assert not np.array_equal(ref[masked], ref2[masked])
    assert not features[..., 3][masked].any()
