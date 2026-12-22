"""Local adapter checks. Only flat, non-person test frames are generated here."""

import json
import math
import struct
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

av = pytest.importorskip("av")
import numpy as np

from stanceik.detect import _dimensions, _image, _record, _track, detect, save_track
from stanceik.model_setup import DEFAULT_MODEL, MODEL_SIZE, read_model, setup
from bench.sample_check import audit, run_sample

ROOT = Path(__file__).resolve().parent


def solid_clip(path, rate=30, count=16, codec="libx264", rotate=False, stamps=None):
    with av.open(str(path), "w") as container:
        stream = container.add_stream(codec, rate=rate)
        stream.width, stream.height = 192, 128
        stream.pix_fmt = "yuv420p"
        stream.thread_count = 1
        if codec == "libx264":
            stream.options = {"preset": "ultrafast"}
        array = np.full((128, 192, 3), (110, 165, 80), dtype=np.uint8)
        for idx in range(count):
            frame = av.VideoFrame.from_ndarray(array, format="rgb24")
            frame.pts = idx if stamps is None else stamps[idx]
            frame.time_base = Fraction(1, 1) / rate
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    if rotate:
        # Change only the display matrix of our own single-track ISO BMFF fixture.
        data = bytearray(path.read_bytes())
        header = data.index(b"tkhd")
        assert data[header + 4] == 0
        assert struct.unpack_from(">i", data, header + 44)[0] == 65536
        struct.pack_into(
            ">9i", data, header + 44, 0, -65536, 0, 65536, 0, 0, 0, 0, 1 << 30
        )
        path.write_bytes(data)


class LocalCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name)


class Contract(LocalCase):
    def test_invalid_limits(self):
        for n, fps in [
            (0, 30),
            (True, 30),
            (3.5, 30),
            (3601, 30),
            (1, 0),
            (1, -3),
            (1, math.inf),
            (1, math.nan),
            (1, True),
            (1, 121),
        ]:
            with self.subTest(n=n, fps=fps), self.assertRaises(ValueError):
                detect(self.temp / "missing", DEFAULT_MODEL, n, fps)

    def test_dimensions(self):
        for size in [(3840, 2160), (2160, 3840), (1280, 720)]:
            _dimensions(*size)
        for size in [(4097, 50), (0, 10), (4096, 4096)]:
            with self.assertRaises(ValueError):
                _dimensions(*size)

    def test_reject_non_video_and_url(self):
        with self.assertRaises(FileNotFoundError):
            detect(Path("https://example.invalid/path.mp4"), DEFAULT_MODEL)
        f = self.temp / "bad.mp4"
        for data in (b"", b"#EXTM3U\n", b"not a video"):
            f.write_bytes(data)
            with self.assertRaises(ValueError):
                detect(f, DEFAULT_MODEL)

    def test_model_size_digest_and_no_overwrite(self):
        bad = self.temp / "model.task"
        with self.assertRaises(FileNotFoundError):
            read_model(bad)
        with patch(
            "urllib.request.urlopen", side_effect=AssertionError("unexpected network")
        ):
            for size in (21, MODEL_SIZE):
                with bad.open("wb") as file:
                    file.truncate(size)
                with self.assertRaises(ValueError):
                    setup(bad)
                self.assertEqual(bad.stat().st_size, size)

    def test_two_coordinate_sets_are_raw(self):
        world = [
            SimpleNamespace(x=i - 16.0, y=-0.234, z=0.456, visibility=i / 32)
            for i in range(33)
        ]
        image = [
            SimpleNamespace(x=1.02, y=0.5, z=-0.37, visibility=0.997) for _ in range(33)
        ]
        result = SimpleNamespace(pose_world_landmarks=[world], pose_landmarks=[image])
        got = _record(0.3, result)
        self.assertEqual(got["world"][0], [-16, -0.234, 0.456, 0.0])
        self.assertEqual(got["world"][32], [16, -0.234, 0.456, 1.0])
        self.assertEqual(got["image"][0], [1.02, 0.5, -0.37, 0.997])
        self.assertEqual(len(got["image"]), 33)
        image[4].visibility = float("nan")
        self.assertEqual(_record(0.3, result), _record(0.3))
        result.pose_landmarks = [image[:20]]
        self.assertEqual(_record(0.3, result), _record(0.3))
        result.pose_landmarks = []
        self.assertEqual(_record(0.3, result), {"t": 0.3, "world": [], "image": []})

    def test_audit_contract_no_rendering(self):
        # Constant scalar sentinels exercise the schema only.
        rows = [_record(0.0), _record(0.1), _record(0.2), _record(0.3)]
        rows[2]["world"] = [[-1.0, 0.25, 0.9, 0.7] for _ in range(33)]
        rows[2]["image"] = [[0.6, 0.25, -0.9, 0.7] for _ in range(33)]
        d = {"width": 200, "height": 100, "fps": 10, "frames": rows}
        metrics = audit(d)
        self.assertEqual(metrics["poses"], 1)
        self.assertEqual(metrics["missing"], 3)
        self.assertEqual(metrics["max_missing_run"], 2)
        self.assertEqual(metrics["median_body_visibility"], 0.7)
        rows[2]["world"][3][3] = math.nan
        with self.assertRaises(ValueError):
            audit(d)
        rows[2]["world"] = []
        with self.assertRaises(ValueError):
            audit(d)

    def test_atomic_json_failure_leaves_prior_track(self):
        path = self.temp / "out.json"
        save_track({"frames": [_record(0.0)]}, path)
        first = path.read_bytes()
        with self.assertRaises(ValueError):
            save_track({"nonfinite": math.nan}, path)
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(list(self.temp.iterdir()), [path])

    def test_rgb_rotation_and_contiguity(self):
        a = np.zeros((12, 24, 3), dtype=np.uint8)
        a[:6, :12] = [231, 41, 15]
        frame = av.VideoFrame.from_ndarray(a, format="rgb24")
        mp = SimpleNamespace(ImageFormat=SimpleNamespace(SRGB=1), Image=SimpleNamespace)
        out = _image(frame, 1, mp)
        self.assertTrue(out.data.flags.c_contiguous)
        self.assertEqual(out.data.shape, (24, 12, 3))
        self.assertEqual(out.data[-1, 0].tolist(), [231, 41, 15])
        large = av.VideoFrame(1920, 1080, "rgb24")
        for plane in large.planes:
            plane.update(bytes(plane.buffer_size))
        self.assertEqual(_image(large, 0, mp).data.shape, (720, 1280, 3))

    def test_relative_clock_gaps_and_early_stop(self):
        stamps = []

        def record(_image, ms):
            stamps.append(ms)
            return None

        def decode():
            for pts in (500, 533, 567, 633):
                frame = av.VideoFrame.from_ndarray(
                    np.zeros((16, 24, 3), dtype=np.uint8), format="rgb24"
                )
                frame.pts = pts
                frame.time_base = Fraction(1, 1000)
                yield frame
            raise AssertionError("decoded beyond the output limit")

        stream = SimpleNamespace(average_rate=30, guessed_rate=None, base_rate=None)
        container = SimpleNamespace(demux=lambda _: [SimpleNamespace(decode=decode)])
        mp = SimpleNamespace(ImageFormat=SimpleNamespace(SRGB=1), Image=SimpleNamespace)
        got = _track(
            container, stream, SimpleNamespace(detect_for_video=record), mp, 5, 30
        )
        self.assertEqual(stamps, [0, 33, 67, 133])
        self.assertEqual(len(got["frames"]), 5)
        self.assertEqual(got["frames"][3], _record(0.1))


@unittest.skipUnless(DEFAULT_MODEL.is_file(), "run model_setup.py for real CPU tests")
class RealCPU(LocalCase):
    def run_clip(self, clip, **limits):
        with patch(
            "urllib.request.urlopen", side_effect=AssertionError("unexpected network")
        ):
            got = detect(clip, DEFAULT_MODEL, **limits)
        self.assertEqual(set(got), {"fps", "width", "height", "frames"})
        rows = got["frames"]
        self.assertGreater(len(rows), 0)
        self.assertEqual(rows[0]["t"], 0.0)
        for row in rows:
            self.assertEqual(row, _record(row["t"]))
        for a, b in zip(rows, rows[1:]):
            self.assertGreater(b["t"], a["t"])
        output = self.temp / "local.json"
        save_track(got, output)
        self.assertEqual(json.loads(output.read_text()), got)
        return got

    def test_mp4_limit_and_60_to_24(self):
        path = self.temp / "flat.mp4"
        solid_clip(path, rate=60, count=60)
        got = self.run_clip(path, target_fps=24)
        self.assertEqual(got["fps"], 24.0)
        self.assertEqual(len(got["frames"]), 24)
        for index, f in enumerate(got["frames"]):
            self.assertLessEqual(abs(f["t"] - index / 24), 1 / 60)
        short = self.run_clip(path, target_fps=24, max_frames=4)
        self.assertEqual(short["frames"], got["frames"][:4])

    def test_fractional_rate_and_orientation(self):
        path = self.temp / "rotated.mp4"
        solid_clip(path, rate=Fraction(24000, 1001), count=13, rotate=True)
        got = self.run_clip(path)
        self.assertAlmostEqual(got["fps"], 24000 / 1001)
        self.assertEqual((got["width"], got["height"]), (128, 192))
        self.assertEqual(len(got["frames"]), 13)
        self.assertAlmostEqual(got["frames"][-1]["t"], 12 * 1001 / 24000)

    def test_same_replay_rotated_and_with_gap(self):
        from stanceik.detect import replay

        clip = self.temp / "display.mp4"
        solid_clip(clip, count=10, rotate=True, stamps=[0, 1, 2, 3, 4, 6, 7, 8, 9, 10])
        first, second = [], []

        def key(rgb):
            return None if rgb is None else (tuple(rgb.shape), rgb.tobytes())

        track = self.run_clip(clip, observe=lambda rgb, _: first.append(key(rgb)))
        with patch(
            "stanceik.detect._landmarker",
            side_effect=AssertionError("duplicate detector"),
        ):
            replay(clip, track, 900, 30, lambda rgb: second.append(key(rgb)))
            self.assertEqual(first, second)
            self.assertEqual(first[0][0], (192, 128, 3))
            self.assertIsNone(first[5])
            track["frames"][3]["t"] += 0.1
            with self.assertRaisesRegex(ValueError, "replay_timing"):
                replay(clip, track, 900, 30, lambda rgb: None)

    def test_mp4_missing_sample(self):
        path = self.temp / "gap.mp4"
        solid_clip(path, count=10, stamps=[0, 1, 2, 3, 4, 6, 7, 8, 9, 10])
        got = self.run_clip(path)
        self.assertEqual(got["fps"], 30.0)
        self.assertEqual(len(got["frames"]), 11)
        self.assertEqual(got["frames"][5], _record(5 / 30))
        self.assertEqual(got["frames"][6]["t"], 6 / 30)

    def test_webm_millisecond_rounding(self):
        path = self.temp / "flat.webm"
        solid_clip(path, rate=30, count=30, codec="libvpx")
        got = self.run_clip(path)
        self.assertEqual(got["fps"], 30)
        self.assertEqual(len(got["frames"]), 30)
        self.assertAlmostEqual(got["frames"][-1]["t"], 0.967, places=3)

    def test_blank_data_cannot_replace_sample(self):
        path = self.temp / "blank.mp4"
        solid_clip(path, count=3)
        output = self.temp / "sample.json"
        output.write_text("prior contents")
        with self.assertRaisesRegex(ValueError, "No pose"):
            run_sample(path, DEFAULT_MODEL, output)
        self.assertEqual(output.read_text(), "prior contents")

    def test_offline_setup(self):
        with patch(
            "urllib.request.urlopen", side_effect=AssertionError("unexpected network")
        ):
            self.assertEqual(setup(DEFAULT_MODEL), DEFAULT_MODEL)
            self.assertEqual(len(read_model(DEFAULT_MODEL)), MODEL_SIZE)

    def test_invalid_container(self):
        path = self.temp / "bad.mp4"
        path.write_bytes(b"\x00\x00\x00\x08ftyp")
        with self.assertRaisesRegex(ValueError, "decode|track"):
            detect(path, DEFAULT_MODEL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
