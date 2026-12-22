"""Independent pinhole geometry, confidence, replay and abstention probes."""

from copy import deepcopy
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
from stanceik import detect, registration as reg
from stanceik.floorflow import Ground


def plane_images():
    g = Ground(90.0, 420.0, 640, 360)
    rng = np.random.default_rng(262)
    tex = cv2.GaussianBlur(
        rng.integers(0, 256, (360, 640), dtype=np.uint8), (0, 0), 1.1
    )
    yy, xx = np.indices(tex.shape)
    angle = 0.148
    origin = np.array([0.0, 2.05])
    delta = np.array([0.018, -0.054])
    c, s = np.cos(angle), np.sin(angle)
    R = np.array([[c, -s], [s, c]])
    shift = delta + origin - R @ origin
    uv = np.stack([xx, yy], axis=2)
    rows = yy > g.horizon + 2
    prev = g.image(np.einsum("ni,ij->nj", g.plane(uv[rows]) - shift, R))
    grid = uv.astype("f")
    grid[rows] = prev
    warped = cv2.remap(tex, grid, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return g, origin, angle, shift, tex, warped


def test_projected_ground_matches_independent_ray_form():
    g, _, a, d, *_ = plane_images()
    H = reg.ground_warp(g, a, d)
    pixels = np.array([[60.0, 150.0], [580.0, 311.0], [125.0, 296.0], [288.0, 170.0]])
    estimate = cv2.perspectiveTransform(pixels[:, None], H)[:, 0]
    c, s = np.cos(a), np.sin(a)
    expected = g.image(g.plane(pixels) @ np.array([[c, s], [-s, c]]) + d)
    np.testing.assert_allclose(estimate, expected, atol=1e-6)


def test_refinement_and_corner_check():
    g, origin, a, d, first, second = plane_images()
    a0 = a + 0.008
    init = reg.rotate(origin, a) + d - origin + np.array([0.002, 0.003])
    A = reg.Surface(g, first, None)
    B = reg.Surface(g, second, None)
    angle, shift = reg.refine(A, B, a0, init, origin, True)
    assert angle == pytest.approx(a, abs=0.001)
    np.testing.assert_allclose(shift, d, atol=0.002)
    ok, n = reg.verify(first, second, A, B, angle, shift)
    assert ok > 0.7 and n >= 12
    # An unrelated frame must not validate the same proposal.
    wrong = np.flipud(second).copy()
    ok, _ = reg.verify(first, wrong, A, reg.Surface(g, wrong, None), angle, shift)
    assert ok < 0.55


def test_low_texture_declines():
    g, origin, *_ = plane_images()
    image = np.full((360, 640), 128, np.uint8)
    f = dict(image=[])
    assert (
        reg.propose(
            g, reg.FarRays(g), origin, 0.01, np.zeros(2), image, image, f, f, 0.45
        )
        is None
    )


def test_only_failed_visible_pairs_can_change(monkeypatch):
    size = (320, 180)
    track = dict(
        width=640,
        height=360,
        fps=30,
        frames=[dict(t=i / 30, image=[]) for i in range(6)],
    )
    camera = dict(
        horizon_px=90,
        focal_px=420,
        angle_rad=[0.0] * 5,
        translation_xz=[[0.0, 0.0]] * 5,
        inliers=[1.0, 0.2, 0.1, 0.05, 1.0],
        background_motion_px=[10, 0, 10, 10, 10],
        diagnostics={},
    )
    before = deepcopy(camera)

    def replay(_file, _track, _max, _fps, callback):
        for i in range(6):
            callback(None if i == 2 else np.full((180, 320, 3), i, np.uint8))

    def propose(g, rays, origin, a, b, A, B, f0, f1, radius):
        assert (g.width, g.height, g.focal, g.horizon) == (320, 180, 210, 45)
        assert A[0, 0] == 3 and B[0, 0] == 4
        return reg.Result(
            0.18,
            np.array([0.005, -0.02]),
            0.88,
            1.0,
            50,
            19.0,
            0.18,
            0.77,
            0.25,
            True,
            0.81,
            68,
            "distant",
        )

    monkeypatch.setattr(detect, "replay", replay)
    monkeypatch.setattr(reg, "propose", propose)
    fixed = reg.repair(None, track, camera, size, 3600, 30.0)
    assert camera == before
    assert fixed["angle_rad"] == [0.0, 0.0, 0.0, 0.18, 0.0]
    assert fixed["inliers"] == [1.0, 0.2, 0.1, 0.81, 1.0]
    assert fixed["diagnostics"]["direct_registration"]["resolved"] == 1


def test_no_reopen_if_all_pairs_reliable():
    track = dict(
        width=640, height=360, frames=[dict(t=i / 30, image=[]) for i in range(6)]
    )
    camera = dict(
        horizon_px=90,
        focal_px=420,
        angle_rad=[0.0] * 5,
        translation_xz=[[0.0, 0.0]] * 5,
        inliers=[1.0] * 5,
        background_motion_px=[10] * 5,
        diagnostics={},
    )
    assert reg.repair(None, track, camera, (640, 360), 3600, 30.0) is camera
