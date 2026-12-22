import json
from hashlib import sha256

import pytest

from bench.gallery import sidecar
from stance_retarget.gltf import Asset
from stanceik.cast import ASSETS


@pytest.mark.parametrize("actor", ["scout", "hauler"])
def test_annotation_rebinds_contact_report(actor):
    demo = ASSETS.parent / "viewer" / "demo"
    path = demo / (actor + "_loop.glb")
    report = json.loads(path.with_suffix(".json").read_text())
    metadata = {"solver": "StanceIK", "source_frames": [0, 15]}
    glb = Asset.read(path)
    glb.doc.setdefault("extras", {})["motion_source"] = metadata
    digest = sha256(glb.as_glb()).hexdigest()
    out = sidecar(report, path, digest, metadata)
    assert out["sha256"] == digest and out["sha256"] != report["sha256"]
    assert out["contact_intervals"] == report["contact_intervals"]
    with pytest.raises(ValueError, match="mismatch"):
        sidecar(dict(report, output="other.glb"), path, digest, metadata)
    with pytest.raises(ValueError, match="mismatch"):
        sidecar(dict(report, sha256="invalid"), path, digest, metadata)
