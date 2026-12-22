import copy
import json
import unittest

import numpy as np
from scipy.spatial.transform import Rotation

from stanceik import fusion as F
from bench import pair as S


def world(track):
    return np.array([row["world"] for row in track["frames"]])[..., :3]


def cut(track, start=None, stop=None):
    return dict(track, frames=track["frames"][start:stop])


class CameraTest(unittest.TestCase):
    def test_exact_rig_and_convention(self):
        for fisheye in (False, True):
            with self.subTest(fisheye=fisheye):
                a, b, cal, truth, _ = S.fixture(
                    noise=False, occlude=False, fisheye=fisheye
                )
                a["frames"][2]["unused"] = "extra"
                snapshot = copy.deepcopy((a, b, cal))
                out, report = F.fuse(a, b, calibration=cal)
                self.assertEqual(snapshot, (a, b, cal))
                self.assertEqual(out["frames"][2]["unused"], "extra")
                self.assertFalse(report["refinement"]["accepted"])
                self.assertEqual(report["stereo_points"], len(truth) * 33)
                np.testing.assert_allclose(world(out), truth, atol=1e-9)
                np.testing.assert_allclose(
                    world(out)[:, 23:25].mean(axis=1), 0, atol=1e-12
                )
                self.assertEqual(
                    [r["image"] for r in out["frames"]],
                    [r["image"] for r in a["frames"]],
                )
                json.dumps((out, report), allow_nan=False)
                out["frames"][2]["world"][6][0] = 400
                self.assertEqual(snapshot, (a, b, cal))

    def test_no_monocular_world_or_pixel_resolution_dependency(self):
        a, b, cal, truth, _ = S.fixture(noise=False, occlude=False)
        for v in [a, b]:
            for row in v["frames"]:
                row["world"] = []
        b["width"] //= 2
        b["height"] //= 2
        cal["secondary"]["R"] = (
            Rotation.from_matrix(cal["secondary"]["R"]).as_rotvec().tolist()
        )
        out, report = F.fuse(a, b, calibration=cal)
        self.assertEqual(report["recovered_frames"], len(truth))
        np.testing.assert_allclose(world(out), truth, atol=1e-9)

    def test_clock_offset_and_different_rates(self):
        for offset in (-0.085, 0.085):
            a, b, cal, truth, _ = S.fixture(
                noise=False, occlude=False, fps_b=15.0, offset=offset
            )
            out, r = F.fuse(a, b, calibration=cal, offset_s=offset)
            self.assertEqual(r["overlap_frames"], len(truth) - 1)
            np.testing.assert_allclose(world(out)[::2], truth[::2], atol=1e-9)
            self.assertLess(np.mean(np.linalg.norm(world(out) - truth, axis=-1)), 0.002)
            self.assertEqual(out["frames"][-1], a["frames"][-1])
            out, r = F.fuse(a, b, calibration=cal, offset_s=offset, max_gap_s=0.0)
            self.assertEqual(r["overlap_frames"], len(truth) // 2)
            self.assertEqual(out["frames"][1::2], a["frames"][1::2])

    def test_bad_calibration_and_missing_secondary(self):
        a, b, c, _, _ = S.fixture()
        a, b = cut(a, 0, 12), cut(b, 0, 12)
        for other, cal, offset in [
            (None, c, 0),
            (b, None, 0),
            (b, c, 20),
            (b, dict(primary=c["primary"], secondary=c["primary"]), 0),
            (cut(b, 0, 0), c, 0),
        ]:
            out, report = F.fuse(a, other, calibration=cal, offset_s=offset)
            self.assertEqual(report["mode"], "primary")
            self.assertEqual(a, out)
        for view in c.values():
            view["t"] = (np.array(view["t"]) * 0.001).tolist()
        out, report = F.fuse(a, b, calibration=c)
        self.assertEqual(out, a)
        self.assertEqual(report["mode"], "primary")
        with self.assertRaises(ValueError):
            F.fuse(a, b, calibration=c, offset_s=np.nan)
        with self.assertRaises(ValueError):
            F.fuse(a, b, calibration=c, max_gap_s=-0.1)
        b["frames"][1]["t"] = 0.0
        with self.assertRaises(ValueError):
            F.fuse(a, b, calibration=c)

    def test_no_parallax_and_bad_lengths(self):
        a, b, c, _, _ = S.fixture(noise=False, occlude=False)
        c["secondary"] = copy.deepcopy(c["primary"])
        c["secondary"]["t"][0] += 0.1
        out, report = F.fuse(a, copy.deepcopy(a), calibration=c)
        self.assertEqual(out, a)
        self.assertEqual(report["mode"], "primary")
        b["frames"][8]["image"].pop()
        with self.assertRaises(ValueError):
            F.fuse(a, b, calibration=c)

    def test_large_desync_preserves_primary(self):
        a, b, cal, gt, _ = S.fixture()
        other = dict(
            b,
            frames=[
                dict(b["frames"][i - 12], t=row["t"])
                for i, row in enumerate(b["frames"])
            ],
        )
        out, r = F.fuse(a, other, calibration=cal)
        self.assertEqual(out, a)
        self.assertEqual(r["reason"], "inconsistent_motion")
        corrected, r = F.fuse(a, other, calibration=cal, offset_s=12 / 30)
        self.assertEqual(r["mode"], "calibrated")
        self.assertLess(np.mean(F._norm(world(corrected)[:-12] - gt[:-12])), 0.05)

    def test_bounded_rig_refinement(self):
        a, b, cal, gt, _ = S.fixture(noise=False, occlude=False)
        drift = Rotation.from_rotvec([0, 0, 0.026]).as_matrix()
        cal["secondary"]["R"] = (drift @ cal["secondary"]["R"]).tolist()
        fixed, base = F.fuse(a, b, calibration=cal, refine=False)
        fit, r = F.fuse(a, b, calibration=cal)
        self.assertFalse(base["refinement"]["accepted"])
        self.assertTrue(r["refinement"]["accepted"])
        self.assertLess(
            np.mean(F._norm(world(fit) - gt)), np.mean(F._norm(world(fixed) - gt))
        )
        self.assertLess(
            r["refinement"]["validation_after_mrad"],
            r["refinement"]["validation_before_mrad"] * 0.5,
        )


class OcclusionTest(unittest.TestCase):
    def test_original_motion_errors(self):
        for fps in (15.0, 30.0):
            for seed in (19, 71):
                m = S.errors(F.fuse, seed=seed, fps_b=fps, offset=0.085)
                self.assertEqual(m["recovered_frames"], 7)
                self.assertLess(m["clean"]["fused"]["mpjpe_mm"], 35)
                self.assertLess(m["primary_occluded"]["fused"]["mpjpe_mm"], 100)
                self.assertLess(m["primary_absent"]["fused"]["mpjpe_mm"], 65)
                self.assertLess(m["primary_bad_match"]["fused"]["mpjpe_mm"], 110)
                self.assertLess(
                    m["primary_occluded"]["fused"]["mpjpe_mm"],
                    m["primary_occluded"]["interpolated_primary"]["mpjpe_mm"] * 0.65,
                )
                self.assertAlmostEqual(m["wrist_excursion_ratio"], 1.0, delta=0.18)

    def test_correct_epipolar_line_wrong_depth(self):
        # Move the assistant pixel to the projection of a false point on the
        # *same primary ray*. An epipolar-error-only filter cannot catch this.
        a, b, cal, gt, _ = S.fixture(noise=False, occlude=False)
        i, j = 80, 15
        A = F._Camera.parse(cal["primary"], a)
        B = F._Camera.parse(cal["secondary"], b)
        root = S.motion(np.array([i / 30]))[0, 23:25].mean(0)
        X = A.R @ root + A.t + gt[i, j]
        U = B.R @ A.R.T @ (0.82 * X - A.t) + B.t
        fake = B.project(U)
        self.assertTrue(((fake > 0) & (fake < 1)).all())
        b["frames"][i]["image"][j][:2] = fake.tolist()
        out, r = F.fuse(a, b, calibration=cal)
        self.assertGreater(r["rejected_motion_or_length"], 0)
        self.assertLess(np.linalg.norm(world(out)[i, j] - gt[i, j]), 0.025)

    def test_do_not_fabricate_pixels_in_long_gaps(self):
        a, b, c, _, _ = S.fixture(noise=False, occlude=False)
        for frame in a["frames"][20:83]:
            frame.update(image=[], world=[])
        b["frames"][49].update(image=[], world=[])
        out, r = F.fuse(a, b, calibration=c)
        self.assertEqual(out["frames"][49], a["frames"][49])
        self.assertTrue(out["frames"][20]["image"])
        self.assertFalse(out["frames"][52]["image"])
        self.assertTrue(out["frames"][52]["world"])
        self.assertGreater(r["recovered_frames"], r["recovered_image_frames"])

    def test_sparse_time_gap_and_single_frame(self):
        a, b, cal, gt, _ = S.fixture(noise=True, occlude=False)
        b["frames"] = b["frames"][:30] + b["frames"][37:]
        out, r = F.fuse(a, b, calibration=cal)
        self.assertEqual(out["frames"][30:37], a["frames"][30:37])
        self.assertEqual(r["overlap_frames"], len(gt) - 7)
        out, r = F.fuse(cut(a, 0, 1), cut(b, 0, 1), calibration=cal)
        self.assertEqual(len(out["frames"]), 1)
        self.assertEqual(r["mode"], "calibrated")

    def test_orientation_requires_opt_in_and_validation(self):
        a, b, c, gt, m = S.fixture()
        self.assertEqual(a, F.fuse(a, b)[0])
        out, r = F.fuse(a, b, fit_orientation=True)
        self.assertEqual(r["mode"], "orientation_only")
        self.assertEqual(
            [f["image"] for f in a["frames"]], [f["image"] for f in out["frames"]]
        )
        self.assertEqual(r["recovered_frames"], int(m["dropout"].sum()))
        self.assertLess(
            np.mean(F._norm(world(out)[m["hidden"]] - gt[m["hidden"]])), 0.20
        )
        for frame in b["frames"]:
            if frame["world"]:
                w = np.asarray(frame["world"])
                w[:, :3] *= 5
                frame["world"] = w.tolist()
        out, r = F.fuse(a, b, fit_orientation=True)
        self.assertEqual(out, a)
        self.assertEqual(r["mode"], "primary")

    def test_compatible_with_live_single_view_solver(self):
        from stanceik.solver import solve

        a, b, c, _, _ = S.fixture()
        for options in (dict(calibration=c), dict(fit_orientation=True), {}):
            out, _ = F.fuse(a, b, **options)
            result = solve(out)
            self.assertEqual(result["contacts"].shape, (180, 2))
            self.assertTrue(
                all(np.isfinite(joints).all() for joints in result["joints"].values())
            )
            np.testing.assert_allclose(result["t"], [fr["t"] for fr in a["frames"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
