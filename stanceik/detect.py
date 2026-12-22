"""Bounded local video to raw, single-person MediaPipe Tasks pose tracks."""

from __future__ import annotations

import argparse
import json
import math
import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, BinaryIO

if __package__:
    from .model_setup import DEFAULT_MODEL, read_model
else:
    from model_setup import DEFAULT_MODEL, read_model

MAX_VIDEO_BYTES = 512 * 1024 * 1024
MAX_PIXELS = 4096 * 2304
MAX_EDGE = 4096
INFERENCE_EDGE = 1280
MAX_FRAMES = 3600
MAX_SECONDS = 120
MAX_DECODED = 14400
MAX_PACKETS = 50000


def _validate_limits(max_frames: int, target_fps: float) -> None:
    if type(max_frames) is not int or not 1 <= max_frames <= MAX_FRAMES:
        raise ValueError(f"max_frames must be an integer in [1, {MAX_FRAMES}]")
    if type(target_fps) not in (float, int) or not 0.0 < target_fps <= 120.0:
        raise ValueError("target_fps must be positive and at most 120")


def _dimensions(w: int, h: int) -> None:
    if min(w, h) < 1 or max(w, h) > MAX_EDGE or w * h > MAX_PIXELS:
        raise ValueError(f"Unsupported video dimensions {w} x {h}")


def _format(file: BinaryIO) -> str:
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_VIDEO_BYTES:
        raise ValueError("Expected a nonempty local video of at most 512 MiB")
    head = file.read(16)
    file.seek(0)
    if head[4:8] in (b"ftyp", b"moov", b"free", b"wide", b"mdat", b"skip"):
        return "mov"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "matroska"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "avi"
    raise ValueError("Expected MP4/MOV, WebM/Matroska or AVI, not a playlist or URL")


def _deny_external(*_args: Any) -> None:
    raise ValueError("External video resources are disabled")


def _native_fps(stream: Any, fallback: float) -> float:
    # The arithmetic average falls below the acquisition cadence when a
    # recording drops a frame. FFmpeg's guessed rate can recover that cadence.
    for candidate in (stream.guessed_rate, stream.average_rate, stream.base_rate):
        if candidate is not None and 0.01 <= float(candidate) <= 240:
            return float(candidate)
    return float(fallback)


def _seconds(
    frame: Any, index: int, fps: float, origin: float | None
) -> tuple[float, float | None]:
    if frame.pts is None or frame.time_base is None:
        return index / fps, origin
    pts = float(frame.pts * frame.time_base)
    if not math.isfinite(pts):
        raise ValueError("Non-finite presentation timestamp")
    if origin is None:
        origin = pts - index / fps
    return pts - origin, origin


def _image(frame: Any, turns: int, mp: Any) -> Any:
    import numpy as np

    scale = min(1.0, INFERENCE_EDGE / max(frame.width, frame.height))
    w = max(1, round(frame.width * scale))
    h = max(1, round(frame.height * scale))
    pixels = frame.reformat(width=w, height=h, format="rgb24").to_ndarray()
    if turns:
        pixels = np.rot90(pixels, k=turns)
    data = np.ascontiguousarray(pixels)
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=data) if mp else data


def _points(poses: Any) -> list[list[float]]:
    if not poses or len(poses[0]) != 33:
        return []
    points = []
    for point in poses[0]:
        values = (point.x, point.y, point.z, point.visibility)
        if any(v is None or not math.isfinite(v) for v in values):
            return []
        points.append([float(v) for v in values])
    return points


def _record(t: float, result: Any = None) -> dict:
    if result is not None:
        world = _points(result.pose_world_landmarks)
        image = _points(result.pose_landmarks)
        if world and image:
            return {"t": t, "world": world, "image": image}
    return {"t": t, "world": [], "image": []}


def _landmarker(mp: Any, model: bytes) -> Any:
    vision = mp.tasks.vision
    base = mp.tasks.BaseOptions
    options = vision.PoseLandmarkerOptions(
        base_options=base(model_asset_buffer=model, delegate=base.Delegate.CPU),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        output_segmentation_masks=False,
    )
    return vision.PoseLandmarker.create_from_options(options)


def _decode(container: Any, stream: Any):
    for number, packet in enumerate(container.demux(stream)):
        if number >= MAX_PACKETS:
            raise ValueError("Input packet budget exceeded")
        yield from packet.decode()


def _track(
    container: Any,
    stream: Any,
    detector: Any,
    mp: Any,
    max_frames: int,
    target_fps: float,
    observe=None,
) -> dict:
    native = _native_fps(stream, target_fps)
    fps = min(native, float(target_fps))
    # Low-precision WebM time bases may round a regular frame a millisecond early.
    slop = min(0.0011, 0.15 / fps)
    frames: list[dict] = []
    origin = None
    geometry = None
    last_ms = -1
    previous = -1.0
    for index, frame in enumerate(_decode(container, stream)):
        if index >= MAX_DECODED:
            raise ValueError("Decoded frame budget exceeded")
        _dimensions(frame.width, frame.height)
        rotation = frame.rotation % 360
        if rotation % 90:
            raise ValueError("Only quarter-turn display rotations are supported")
        turns = rotation // 90
        current = (frame.width, frame.height, turns)
        if geometry is None:
            geometry = current
        elif geometry != current:
            raise ValueError("Video geometry changed during decoding")

        t, origin = _seconds(frame, index, native, origin)
        if t < previous - slop:
            raise ValueError("Nonmonotonic presentation timestamps")
        previous = t
        if t >= MAX_SECONDS:
            break

        # Keep the first source frame in each output interval. Never invent
        # poses by repeating frames or interpolating across a gap.
        slot = math.floor((t + slop) * fps)
        if slot < len(frames):
            continue
        while len(frames) < min(slot, max_frames):
            frames.append(_record(len(frames) / fps))
            if observe is not None:
                observe(None, frames[-1])
        if len(frames) >= max_frames:
            break

        stamp = max(last_ms + 1, round(t * 1000))
        if frame.is_corrupt:
            frames.append(_record(t))
            if observe is not None:
                observe(None, frames[-1])
        else:
            img = _image(frame, turns, mp)
            if detector is None:
                frames.append(_record(t))
                observe(img, frames[-1])
            else:
                frames.append(_record(t, detector.detect_for_video(img, stamp)))
                if observe is not None:
                    observe(img.numpy_view(), frames[-1])
            last_ms = stamp
        if len(frames) >= max_frames:
            break

    if not frames or geometry is None:
        raise ValueError("No decodable video frames")
    width, height, turns = geometry
    if turns % 2:
        width, height = height, width
    return {"fps": fps, "width": width, "height": height, "frames": frames}


def detect(
    video: Path, model: Path, max_frames=900, target_fps=30, *, observe=None
) -> dict:
    """Return sampled source times with raw [x, y, z, visibility] rows.

    Width and height are the display-oriented source dimensions. World points
    are hip-centered meters. Image x and y are normalized by frame size, with
    relative z as supplied by MediaPipe. No axis changes, clipping or rounding.
    The reported fps is nominal. Use each frame's t for variable-rate input.
    This function performs no model downloads and writes no output files.
    """
    if model is None:
        raise ValueError("model_path")
    return _video(video, model, max_frames, target_fps, observe)


def replay(video, track, max_frames, target_fps, callback):
    """Second pass over the exact same time slots, with no pose detector."""
    stamps = iter(track["frames"])

    def check(rgb, slot):
        source = next(stamps, None)
        if source is None or slot["t"] != source["t"]:
            raise ValueError("replay_timing")
        callback(rgb)

    again = _video(video, None, max_frames, target_fps, check)
    if next(stamps, None) is not None or any(
        again[k] != track[k] for k in ("height", "width", "fps")
    ):
        raise ValueError("replay_mismatch")


def _video(video, model, max_frames, target_fps, observe):
    _validate_limits(max_frames, target_fps)
    video = Path(video)
    if not video.is_file():
        raise FileNotFoundError(f"Expected a local video file: {video}")
    with video.open("rb") as source:
        demuxer = _format(source)
        weights = read_model(model) if model is not None else None
        import av

        # File-object I/O and an explicit demuxer keep URLs, devices, external
        # references and playlist readers out of the inference path.
        options = {
            "protocol_whitelist": "none",
            "probesize": "8388608",
            "analyzeduration": "5000000",
            "max_streams": "16",
        }
        if demuxer == "mov":
            options["enable_drefs"] = "0"
        try:
            with av.open(
                source,
                format=demuxer,
                mode="r",
                io_open=_deny_external,
                container_options=options,
                options={"max_pixels": str(MAX_PIXELS)},
                metadata_errors="replace",
            ) as container:
                video_streams = (
                    s
                    for s in container.streams.video
                    if not s.disposition & av.stream.Disposition.attached_pic
                )
                stream = next(video_streams, None)
                if stream is None:
                    raise ValueError("No video track")
                _dimensions(stream.width, stream.height)
                stream.codec_context.thread_count = 2
                if model is None:
                    return _track(
                        container, stream, None, None, max_frames, target_fps, observe
                    )
                import mediapipe as mp

                with _landmarker(mp, weights) as detector:
                    return _track(
                        container, stream, detector, mp, max_frames, target_fps, observe
                    )
        except av.error.FFmpegError as exc:
            raise ValueError(f"Cannot decode local video: {exc.strerror}") from exc


def save_track(track: dict, output: Path) -> None:
    """Atomically replace a JSON track only after successful serialization."""
    output = Path(output)
    temp = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output.parent, suffix=".part", delete=False
        ) as file:
            temp = Path(file.name)
            json.dump(track, file, separators=(",", ":"), allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, output)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--output", "-o", type=Path, default=Path("track.json"))
    parser.add_argument("--target-fps", "--fps", type=float, default=30)
    parser.add_argument("--max-frames", type=int, default=900)
    args = parser.parse_args()
    if args.output.resolve() in (args.video.resolve(), args.model.resolve()):
        parser.error("Choose a track path distinct from the inputs")
    try:
        track = detect(args.video, args.model, args.max_frames, args.target_fps)
        save_track(track, args.output)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    count = sum(bool(row["world"]) for row in track["frames"])
    print(
        f"{args.output}  {count}/{len(track['frames'])} poses  {track['fps']:.6g} fps"
    )


if __name__ == "__main__":
    main()
