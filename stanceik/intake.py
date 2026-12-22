"""Bounded local input handling. User filenames never become paths."""

from __future__ import annotations
from dataclasses import dataclass
import json
import math
from pathlib import Path
import shutil
from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

TYPES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".json"}
VIDEO_BYTES = 512 << 20
TRACK_BYTES = 32_000_000
CALIBRATION_BYTES = 128 << 10
BAD = "errorInput"


@dataclass
class Job:
    source: Path
    options: dict
    files: list[Path]

    def release(self):
        for file in self.files:
            file.unlink(missing_ok=True)


def extension(value, video):
    if value not in TYPES:
        raise HTTPException(415, BAD)
    if value != ".json" and not video:
        raise HTTPException(422, "errorModel")
    return value


def limit(ext):
    return TRACK_BYTES if ext == ".json" else VIDEO_BYTES


async def bounded(request, cap):
    size = request.headers.get("content-length", "")
    if size and (
        not size.isascii() or not size.isdecimal() or len(size) > 10 or int(size) > cap
    ):
        raise HTTPException(413, BAD)
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > cap:
            raise HTTPException(413, BAD)
        if chunk:
            yield chunk
    if total == 0:
        raise HTTPException(400, BAD)


def number(text, min_value, max_value):
    try:
        v = float(text)
    except (TypeError, ValueError):
        raise HTTPException(422, BAD)
    if not math.isfinite(v) or not min_value <= v <= max_value:
        raise HTTPException(422, BAD)
    return v


async def receive(request: Request, base: Path, video: bool):
    query = request.query_params
    camera = query.get("camera", "fixed")
    if camera not in {"auto", "fixed", "follow", "pair"}:
        raise HTTPException(422, BAD)
    options = {}
    if query.get("focal_px"):
        options["focal_px"] = number(query["focal_px"], 1.0, 1e6)
    files = []
    try:
        if camera != "pair":
            ext = extension("." + query.get("type", "").lower(), video)
            source = base.with_suffix(ext)
            files.append(source)
            with source.open("xb") as dest:
                async for chunk in bounded(request, limit(ext)):
                    dest.write(chunk)
            options["follow_camera"] = camera == "follow" or (
                camera == "auto" and ext != ".json"
            )
            if camera == "auto" and ext == ".json":
                try:
                    obj = json.loads(source.read_bytes())
                except (ValueError, RecursionError):
                    raise HTTPException(400, BAD)
                options["follow_camera"] = (
                    isinstance(obj, dict) and "ground_motion" in obj
                )
            return Job(source, options, files)

        if (
            request.headers.get("content-type", "").split(";")[0].strip().lower()
            != "multipart/form-data"
        ):
            raise HTTPException(415, BAD)
        options["offset_s"] = number(query.get("offset_s", 0.0), -180.0, 180.0)
        cap = 2 * VIDEO_BYTES + CALIBRATION_BYTES + (64 << 10)
        try:
            form = await MultiPartParser(
                request.headers, bounded(request, cap), max_files=3, max_fields=0
            ).parse()
        except MultiPartException as exc:
            raise HTTPException(400, BAD) from exc
        try:
            if set(form) not in (
                {"source", "assist"},
                {"source", "assist", "calibration"},
            ) or len(form.multi_items()) != len(form):
                raise HTTPException(422, BAD)
            for key, file in form.multi_items():
                if not isinstance(file, UploadFile) or not file.size:
                    raise HTTPException(400, BAD)
                ext = Path(file.filename or "").suffix.lower()
                if key == "calibration":
                    if ext not in (".toml", ".json"):
                        raise HTTPException(415, BAD)
                    if file.size > CALIBRATION_BYTES:
                        raise HTTPException(413, BAD)
                else:
                    extension(ext, video)
                    if file.size > limit(ext):
                        raise HTTPException(413, BAD)
                path = base.with_name(base.name + "-" + key + ext)
                files.append(path)
                with path.open("xb") as dest:
                    shutil.copyfileobj(file.file, dest, length=1 << 20)
                if key == "source":
                    source = path
                elif key == "assist":
                    options["assist"] = path
                else:
                    from .fusion import load_calibration

                    try:
                        if ext == ".toml":
                            calibration = load_calibration(
                                path,
                                query.get("primary", "1"),
                                query.get("secondary", "2"),
                            )
                        else:
                            calibration = json.loads(path.read_bytes())
                        if not isinstance(calibration, dict):
                            raise ValueError
                    except (TypeError, ValueError, KeyError, RecursionError):
                        raise HTTPException(422, BAD)
                    options["calibration"] = calibration
        finally:
            await form.close()
        return Job(source, options, files)
    except BaseException:
        for path in files:
            path.unlink(missing_ok=True)
        raise
