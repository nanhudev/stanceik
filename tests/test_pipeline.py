from copy import deepcopy
from hashlib import sha256
import json
import numpy as np
import pytest

from bench.synthetic import still_or_jump
from bench.pair import fixture
from stance_retarget import retarget
from stance_retarget.gltf import Asset
from stance_retarget.motion import load_clip
from stanceik.cast import ASSETS, RIGS
from stanceik.repair import BODY, DILATIONS, WIDTH, repair, read_weights
from stanceik.workflow import process


DEMO = ASSETS.parent / "viewer" / "demo"


def test_controller_motion(tmp_path):
    stats = process(DEMO / "track.json", tmp_path)
    assert stats["measured_on"] == "estimated"
    assert stats["stride"] is not None
    game = json.loads((tmp_path / "game.json").read_bytes())
    stride = game["stride"]
    assert stride == stats["stride"]
    assert sorted(e["foot"] for e in stride["step_events"]) == ["Left", "Right"]
    assert stride["seam_position_m"] < 1e-7 and stride["seam_angle_deg"] < 1e-6
    for clip in ("root", "inplace", "cycle", "loop"):
        a = Asset.read(tmp_path / (clip + ".glb"))
        assert len(a.doc["skins"][0]["joints"]) == 22
        assert len(a.doc["animations"]) == 1
    with pytest.raises(ValueError, match="destination_not_empty"):
        process(DEMO / "track.json", tmp_path)


@pytest.mark.parametrize("jump", [True, False])
def test_no_fabricated_cycle(tmp_path, jump):
    raw, _ = still_or_jump(jump)
    src = tmp_path / "in.json"
    src.write_text(json.dumps(raw))
    report = process(src, tmp_path / "take")
    assert report["stride"] is None
    assert not (tmp_path / "take" / "loop.glb").exists()


@pytest.mark.parametrize("actor", RIGS)
def test_original_rig_and_output_guards(tmp_path, actor):
    src = DEMO / "motion.glb"
    rig = ASSETS / (actor + ".glb")
    dst = tmp_path / "cast.glb"
    stats = retarget(src, rig, dst)
    assert sha256(dst.read_bytes()).hexdigest() == stats["sha256"]
    assert Asset.read(dst).doc["skins"] == Asset.read(rig).doc["skins"]
    assert stats["source_frames"] == len(load_clip(src).time)
    assert stats["frames"] >= stats["source_frames"]
    with pytest.raises(FileExistsError):
        retarget(src, rig, dst)
    with pytest.raises(ValueError, match="overwrite"):
        retarget(src, rig, rig)


def test_two_view_provenance(tmp_path):
    a, b, cal, *_ = fixture()
    for name, data in (("a", a), ("b", b)):
        (tmp_path / (name + ".json")).write_text(json.dumps(data))
    out = tmp_path / "paired"
    r = process(tmp_path / "a.json", out, assist=tmp_path / "b.json", calibration=cal)
    assert r["assistance"]
    assert json.loads((out / "observed.json").read_bytes()) == a
    assert json.loads((out / "track.json").read_bytes()) != a
    with pytest.raises(ValueError, match="missing_assist"):
        process(tmp_path / "a.json", tmp_path / "bad", calibration=cal)


def zero_weights():
    params = {
        "stem": np.zeros((56, WIDTH)),
        "stem_b": np.zeros(WIDTH),
        "out": np.zeros((WIDTH, 42)),
        "out_b": np.zeros(42),
    }
    for i in range(len(DILATIONS)):
        params[f"w{i}"] = np.zeros((3 * WIDTH, WIDTH))
        params[f"b{i}"] = np.zeros(WIDTH)
    return params


def test_repair_mask_only():
    track = fixture(noise=False, occlude=False)[0]
    for frame in track["frames"]:
        for j in BODY:
            frame["world"][j][3] = 1.0
    for a, b in [(0, 8), (36, 50), (80, 110)]:
        for f in track["frames"][a:b]:
            f["world"][25][3] = 0.0
    original = deepcopy(track)
    fixed, stats = repair(track, zero_weights())
    assert original == track
    assert stats["joint_samples"] == 14
    for i, (a, b) in enumerate(zip(track["frames"], fixed["frames"])):
        assert a["image"] == b["image"]
        if 36 <= i < 50:
            assert b["world"][25][3] == pytest.approx(0.28)
            assert (
                a["world"][:25] + a["world"][26:] == b["world"][:25] + b["world"][26:]
            )
        else:
            assert a == b


def test_invalid_prior(tmp_path):
    f = tmp_path / "model.npz"
    np.savez(f, key=np.inf)
    with pytest.raises(ValueError, match="prior_keys"):
        read_weights(f)
    params = zero_weights()
    params["stem"][0, 0] = float("nan")
    np.savez(f, **params)
    with pytest.raises(ValueError, match="prior_values"):
        read_weights(f)


def test_studio_boundaries(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from stanceik.serve import create_app

    with TestClient(
        create_app(model=tmp_path / "missing"), base_url="http://127.0.0.1:7864"
    ) as client:
        assert not client.get("/api/config").json()["video"]
        assert (
            client.get("/api/config", headers={"host": "example.test"}).status_code
            == 403
        )
        assert (
            client.get("/", headers={"origin": "http://example.test"}).status_code
            == 403
        )
        assert client.post("/api/jobs?type=json", content=b"{}").status_code == 403
        headers = {"x-stanceik": "1"}
        assert (
            client.post(
                "/api/jobs?type=mp4", content=b"00", headers=headers
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/jobs?type=html", content=b"00", headers=headers
            ).status_code
            == 415
        )
        assert client.get("/api/jobs/unknown/track.json").status_code == 404
