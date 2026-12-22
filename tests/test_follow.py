"""Camera geometry and end-to-end replay. The point plane is a unit test only."""

from __future__ import annotations
from copy import deepcopy
import json
import time
import numpy as np
import pytest

from bench.pair import fixture
from stanceik import floorflow as ff
from stanceik import follow
from stanceik.workflow import process


def plane(track, *, angle=0.026, step=(-0.015, -0.033), moving_objects=False):
    # Project independent feature correspondences with a pinhole model.
    rng = np.random.default_rng(704)
    w, h = track["width"], track["height"]
    f, horizon = w * 0.64, h * 0.18
    alpha = np.arctan2(h * 0.5 - horizon, f)
    co, si = np.cos(alpha), np.sin(alpha)
    n = len(track["frames"]) - 1
    x, z = rng.uniform([-0.57, 1.13], [0.57, 2.65], (n, 64, 2)).transpose(2, 0, 1)

    def project(x, z):
        depth = si + co * z
        return w / 2 + f * x / depth, h / 2 + f * (co - z * si) / depth

    u, v = project(x, z)
    ca, sa = np.cos(angle), np.sin(angle)
    uu, vv = project(x * ca - z * sa + step[0], x * sa + z * ca + step[1])
    if moving_objects:
        # Many mutually inconsistent objects leave no stable plane.
        uu += rng.normal(0, 13, uu.shape)
        vv += rng.normal(0, 10, vv.shape)
    pairs = np.stack([u, v, uu, vv, np.zeros_like(u)], axis=-1).reshape(-1, 5)
    return dict(pairs=pairs, offsets=np.arange(n + 1) * 64, frame_wh=(w, h))


@pytest.fixture
def track():
    a, *_ = fixture(occlude=False, noise=False)
    return dict(a, frames=a["frames"][:36])


def test_recover_known_plane(track):
    points = plane(track)
    fit = ff.estimate(points, track)
    assert not fit["diagnostics"]["focal_assumed"]
    assert fit["focal_px"] == pytest.approx(track["width"] * 0.64, abs=2)
    assert fit["horizon_px"] == pytest.approx(track["height"] * 0.18, abs=2)
    np.testing.assert_allclose(fit["angle_rad"], 0.026, atol=1e-4)
    np.testing.assert_allclose(
        fit["translation_xz"], np.tile([-0.015, -0.033], (35, 1)), atol=0.0005
    )
    assert fit["diagnostics"]["validation_median_px"] < 0.05
    # Withheld feature targets can disrupt validation, never alter the fit.
    changed = deepcopy(points)
    changed["pairs"].reshape(35, 64, 5)[:, ::5, 2] += 0.4
    more = ff.estimate(changed, track)
    assert more["focal_px"] == fit["focal_px"]
    assert more["diagnostics"]["validation_median_px"] > 0.3


def test_translation_focal_ambiguity(track):
    data = plane(track, angle=0, step=(0.035, 0))
    fit = ff.estimate(data, track)
    assert fit["diagnostics"]["focal_assumed"]
    assert not fit["diagnostics"]["focal_supplied"]
    fit = ff.estimate(data, track, focal_px=track["width"] * 0.64)
    assert fit["diagnostics"]["focal_supplied"]
    assert not fit["diagnostics"]["focal_assumed"]
    assert fit["horizon_px"] == pytest.approx(track["height"] * 0.18, abs=0.5)


def test_abstain(track):
    for data in (
        plane(track, angle=0, step=(0, 0)),
        plane(track, moving_objects=True),
        dict(pairs=[]),
    ):
        with pytest.raises(ff.UnsupportedCamera):
            ff.estimate(data, track)
    with pytest.raises(ValueError, match="focal"):
        ff.estimate(plane(track), track, focal_px=-10)


def test_replay(tmp_path, track):
    track["ground_motion"] = ff.estimate(plane(track), track)
    inp = tmp_path / "take.json"
    inp.write_text(json.dumps(track))
    a, b = tmp_path / "first", tmp_path / "second"
    process(inp, a, follow_camera=True)
    process(a / "track.json", b, follow_camera=True)
    assert json.loads((a / "report.json").read_text())["follow_camera"]["applied"]
    for name in ("motion.glb", "motion.bvh", "inplace.glb", "root.glb"):
        assert (a / name).read_bytes() == (b / name).read_bytes()
    with pytest.raises(ValueError, match="choose_one"):
        process(inp, tmp_path / "mixed", follow_camera=True, assist=inp)
    for key, value in (
        ("angle_rad", [0]),
        ("inliers", [float("nan")] * 35),
        ("focal_px", 0),
    ):
        invalid = deepcopy(track)
        invalid["ground_motion"][key] = value
        with pytest.raises(ValueError, match="invalid_ground_motion"):
            follow.solve(invalid)


def test_pair_upload(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from stanceik.serve import create_app

    a, b, c, *_ = fixture()
    files = {
        key: (f"../{key}.json", json.dumps(val), "application/json")
        for key, val in zip(("source", "assist", "calibration"), (a, b, c))
    }
    with TestClient(
        create_app(model=tmp_path / "missing"),
        base_url="http://127.0.0.1:7864",
        headers={"X-StanceIK": "1"},
    ) as client:
        assert "pair" in client.get("/api/config").json()["cameras"]
        url = "/api/jobs?camera=pair"
        for malformed in (
            {"source": files["source"]},
            dict(files, calibration=("oops.json", "[]")),
            dict(files, calibration=("huge.toml", " " * (129 << 10))),
            dict(files, extra=("extra.json", "{}")),
            list(files.items())[:2] + [("source", files["assist"])],
        ):
            assert client.post(url, files=malformed).status_code in (400, 413, 422)
        assert client.post(url + "&offset_s=nan", files=files).status_code == 422
        result = client.post(url, files=files)
        assert result.status_code == 202
        path = "/api/jobs/" + result.json()["id"]
        for i in range(400):
            state = client.get(path).json()
            if state["stage"] in ("finished", "error"):
                break
            time.sleep(0.05)
        assert state["stage"] == "finished", state
        report = client.get(path + "/report.json").json()
        assert report["assistance"]["mode"] != "primary"
        assert client.get(path + "/observed.json").json() == a
        assert client.get(path + "/assist.json").status_code == 404
