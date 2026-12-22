import copy
import json
import unittest

import numpy as np

from bench.benchmark import CASES, EDGES, MARKERS, report, score
from stanceik.solver import solve
from bench.synthetic import still_or_jump, walk


class SolverTest(unittest.TestCase):
    def test_api_timestamps_lengths_and_no_mutation(self):
        track, ref = walk(**CASES["away_irregular"])
        for frame in track["frames"]:
            frame["t"] += 3.2
        before = copy.deepcopy(track)
        result = solve(track)
        self.assertEqual(before, track)
        self.assertEqual(set(result), {"fps", "t", "joints", "contacts", "diagnostics"})
        self.assertEqual(set(result["joints"]), set(ref["joints"]))
        self.assertEqual(result["fps"], track["fps"])
        self.assertEqual(result["contacts"].dtype, np.bool_)
        self.assertEqual(result["contacts"].shape, (len(track["frames"]), 2))
        np.testing.assert_array_equal(result["t"], [fr["t"] for fr in track["frames"]])
        json.dumps(result["diagnostics"], allow_nan=False)
        for a, b in EDGES:
            p, q = result["joints"][a], result["joints"][b]
            self.assertEqual(p.shape, (len(track["frames"]), 3))
            self.assertTrue(np.isfinite(p).all())
            length = np.linalg.norm(p - q, axis=1)
            self.assertGreater(length.min(), 0.025)
            self.assertLess(np.ptp(length), 1e-9)
        hips = result["joints"]["Hips"]
        np.testing.assert_allclose(hips[0, [0, 2]], 0.0, atol=1e-10)
        np.testing.assert_allclose(
            hips[-1] - hips[0], result["diagnostics"]["root_displacement_m"]
        )
        for side in ("Left", "Right"):
            for marker in ("Toe", "Heel"):
                self.assertGreaterEqual(
                    result["joints"][side + marker][:, 1].min(), -1e-8
                )

    def test_gait_truth_is_independent(self):
        track, ref = walk(**CASES["toward"])
        output = solve(track)
        m = score(output, ref)
        self.assertGreater(m["foot_contact_f1"], 0.91)
        self.assertGreater(m["marker_contact_f1"], 0.88)
        self.assertGreater(m["stance_pairs"], 200)
        # Hiding every predicted plant cannot affect the reference slip denominator or numerator.
        output["contacts"][:] = False
        output["diagnostics"]["contact_intervals"] = {key: [] for key in MARKERS}
        empty = score(output, ref)
        self.assertEqual(empty["foot_contact_f1"], 0.0)
        self.assertEqual(empty["marker_contact_f1"], 0.0)
        self.assertEqual(empty["slip_cm_s"], m["slip_cm_s"])
        self.assertEqual(empty["stance_pairs"], m["stance_pairs"])
        # A frozen result would win the slip metric alone. Travel, path and pose checks reject it.
        frozen = copy.deepcopy(output)
        for values in frozen["joints"].values():
            values[:] = values[0]
        bad = score(frozen, ref)
        self.assertEqual(bad["slip_cm_s"], 0.0)
        self.assertEqual(bad["forward_ratio"], 0.0)
        self.assertEqual(bad["swing_path_ratio"], 0.0)
        self.assertGreater(bad["root_rmse_cm"], 100.0)
        self.assertGreater(bad["relative_joint_mae_cm"], 5.0)

    def test_stationary_and_ballistic_flight(self):
        track, _ = still_or_jump(False)
        still = solve(track)
        self.assertTrue(still["contacts"].all())
        self.assertLess(np.ptp(still["joints"]["Hips"], axis=0).max(), 1e-6)
        for key in MARKERS:
            self.assertLess(np.abs(still["joints"][key][:, 1]).max(), 1e-6)
        track, height = still_or_jump(True)
        result = solve(track)
        self.assertFalse(result["contacts"][height > 0.05].any())
        self.assertTrue(result["contacts"][:20].all())
        self.assertTrue(result["contacts"][-20:].all())
        for key in MARKERS:
            peak = result["joints"][key][:, 1].max()
            self.assertAlmostEqual(peak, height.max(), delta=0.025)

    def test_toe_pivot_keeps_the_new_heel_position(self):
        track, _ = still_or_jump(False, pivot=True)
        result = solve(track)
        toe = result["joints"]["LeftToe"]
        heel = result["joints"]["LeftHeel"]
        self.assertTrue(result["contacts"][:, 0].all())
        self.assertLess(np.linalg.norm(toe - toe[0], axis=1).max(), 0.002)
        self.assertAlmostEqual(
            np.linalg.norm(heel[-1] - heel[0]),
            2 * 0.245 * np.sin(0.70 / 2),
            delta=0.003,
        )
        self.assertGreater(heel[:, 1].max(), 0.075)
        speed = np.linalg.norm(np.diff(heel, axis=0), axis=1) / np.diff(result["t"])
        self.assertLess(speed.max(), 1.8)

    def test_short_empty_and_invalid(self):
        tr, _ = still_or_jump(False)
        for n in (0, 1, 2, 3):
            short = {**tr, "frames": tr["frames"][:n]}
            res = solve(short)
            self.assertEqual(res["contacts"].shape, (n, 2))
            self.assertEqual(len(res["joints"]), 21)
            self.assertEqual(res["joints"]["Head"].shape, (n, 3))
        with self.assertRaises(ValueError):
            solve({**tr, "frames": [{"world": [], "image": [], "t": 0.0}]})
        with self.assertRaises(ValueError):
            solve({**tr, "frames": [tr["frames"][0]] * 2})
        with self.assertRaises(ValueError):
            solve({**tr, "fps": 0.0})

    def test_missing_low_confidence_and_determinism(self):
        track, _ = walk()
        a = solve(track)
        self.assertGreater(a["diagnostics"]["missing_world_frames"], 0)
        for frame in track["frames"]:
            for key in ("world", "image"):
                for point in frame[key]:
                    if point[3] < 0.03:
                        point[:3] = [50.0, -30.0, 20.0]
        b = solve(track)
        for name in a["joints"]:
            np.testing.assert_allclose(a["joints"][name], b["joints"][name], atol=1e-8)
        for frame in track["frames"][45:85]:
            frame["world"] = []
            frame["image"] = []
        track["frames"][10]["world"][13][0] = float("nan")
        c = solve(track)
        self.assertFalse(c["contacts"][52:78].any())
        self.assertTrue(all(np.isfinite(p).all() for p in c["joints"].values()))

    def test_world_only_and_no_marker_fallback(self):
        tr, ref = walk(noise=0.0, gaps=False)
        for f in tr["frames"]:
            f["image"] = []
        solved = solve(tr)
        self.assertEqual(solved["diagnostics"]["camera_model"], "world_only")
        self.assertAlmostEqual(score(solved, ref)["forward_ratio"], 1.0, delta=0.1)
        tr, _ = walk(gaps=False)
        for f in tr["frames"]:
            for p in f["world"][29:]:
                p[3] = 0.0
        nofeet = solve(tr)
        self.assertFalse(nofeet["contacts"].any())
        self.assertTrue(np.isfinite(nofeet["joints"]["Hips"]).all())

    def test_walks_and_motion_amplitude(self):
        metrics = report()
        for group in ("noisy_perspective", "held_out_perspective"):
            r = metrics[group]
            self.assertEqual(r["before"]["stance_pairs"], r["after"]["stance_pairs"])
            self.assertGreater(r["slip_reduction_pct"], 80.0)
            self.assertLess(r["after"]["pooled_slip_cm_s"], 5.0)
            self.assertGreater(r["after"]["mean_foot_contact_f1"], 0.90)
            self.assertLess(r["after"]["median_root_rmse_cm"], 10.0)
            self.assertLess(r["after"]["max_bone_range_m"], 1e-9)
        for case in list(metrics["cases"].values()) + metrics["held_out"]:
            a, b = case["after"], case["before"]
            self.assertLess(a["slip_cm_s"], 0.45 * b["slip_cm_s"])
            self.assertAlmostEqual(a["forward_ratio"], 1.0, delta=0.06)
            self.assertAlmostEqual(a["swing_toe_p90_ratio"], 1.0, delta=0.30)
            self.assertAlmostEqual(a["swing_path_ratio"], 1.0, delta=0.16)
            self.assertAlmostEqual(
                a["root_height_p90_cm"] / a["true_height_p90_cm"], 1.0, delta=0.4
            )
            self.assertLess(a["relative_joint_mae_cm"], 5.0)
            self.assertLess(a["root_speed_peak_ratio"], 1.7)
        clean = metrics["cases"]["clean_diagonal"]["after"]
        self.assertAlmostEqual(clean["focal_px"], 1290.0, delta=5.0)
        self.assertLess(clean["root_rmse_cm"], 1.0)
        self.assertLess(clean["ground_error_deg"], 1.0)
        self.assertEqual(
            metrics["cases"]["weak_depth"]["after"]["model"], "weak_perspective"
        )


if __name__ == "__main__":
    unittest.main()
