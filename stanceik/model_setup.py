"""Optional, explicit download of the versioned Google Pose Landmarker Full bundle."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_full/float16/1/pose_landmarker_full.task"
)
MODEL_SHA256 = "5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1"
MODEL_SIZE = 9_398_198
DEFAULT_MODEL = (
    Path(
        os.environ.get("STANCEIK_HOME", Path.home() / ".cache" / "stanceik")
    ).expanduser()
    / ".models"
    / "pose_landmarker_full.task"
)


def _verify(data: bytes) -> bytes:
    if len(data) != MODEL_SIZE or hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError(
            "Model does not match Pose Landmarker Full float16 v1 (size or SHA-256)"
        )
    return data


def read_model(path: Path) -> bytes:
    """Check the precise bytes handed to MediaPipe without any network fallback."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(
            f"Local model missing: {path}. Run model_setup.py first."
        )
    with path.open("rb") as file:
        return _verify(file.read(MODEL_SIZE + 1))


def setup(model: Path = DEFAULT_MODEL) -> Path:
    """Install only when absent. Never overwrite an existing model."""
    model = Path(model)
    if model.exists():
        read_model(model)
        return model

    import ssl
    import urllib.request

    context = ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        pass
    else:
        context.load_verify_locations(cafile=certifi.where())

    with urllib.request.urlopen(MODEL_URL, timeout=40, context=context) as response:
        if response.geturl() != MODEL_URL:
            raise ValueError("Unexpected model download redirect")
        data = _verify(response.read(MODEL_SIZE + 1))

    model.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=model.parent, suffix=".part", delete=False) as file:
            temp = Path(file.name)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.link(temp, model)
        except FileExistsError:
            read_model(model)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return model


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not args.verify_only:
        setup(args.model)
    read_model(args.model)
    print(MODEL_SHA256, args.model)
