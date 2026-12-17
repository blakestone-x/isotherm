"""Offline numerical regressions. No pass/fail criteria use execution speed."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from lab import physics as p
from reference.engineering import feasibility as original

ROOT = Path(__file__).resolve().parents[1]


def scan(name="clean"):
    return np.loadtxt(ROOT / "fixtures" / f"{name}.csv", delimiter=",", skiprows=1)


def direct(a=.75, b=.75):
    # Independent scattering calculation using the byte-frozen 4x4 matrix
    # implementation in the Transport-Lab engineering research snapshot.
    return original.solve(original.grid(44, 90), a=a, b=b, matrix=True)


class Physics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = scan()
        cls.out = p.analyze(cls.data, .0005)

    def test_known_reversal(self):
        clean, truth = self.out, direct()
        demo = clean["width_demo"]
        self.assertEqual(clean["outcome"], "model-supported")
        self.assertAlmostEqual(clean["power"], .3291921583808203, places=11)
        self.assertAlmostEqual(clean["gain_pct"], 4.06055968, places=7)
        self.assertAlmostEqual(clean["power_aw"], 24.24376037, places=7)
        self.assertAlmostEqual(demo["observed_10_90_uev"], 3.351133, places=6)
        self.assertAlmostEqual(demo["fitted_gain_pct"], 4.06727727, places=7)
        self.assertAlmostEqual(demo["naive_gain_pct"], -9.55489664, places=7)
        self.assertLess(abs(clean["power"] - truth["p"]), 1e-4)
        self.assertLess(abs(clean["heat"] - truth["heat"]/truth["P0"]), 1e-4)
        self.assertLess(abs(demo["direct_fitted"]["power"] - truth["p"]), 1e-10)
        self.assertFalse(clean["model"]["measured_leak"])
        self.assertAlmostEqual(clean["overlay"]["channels"][0]["width_uev"], .3, places=6)
        self.assertEqual(clean["plot_lines"], list(range(2, 1603)))
        np.testing.assert_array_equal(np.asarray(clean["plot"])[:, :3], self.data)
        json.dumps(clean, allow_nan=False)

    def test_directional_routing_and_independent_matrix(self):
        ab, ba = scan("asymmetric-a"), scan("asymmetric-b")
        np.testing.assert_array_equal(ab[:, [0, 2, 1]], ba)
        powers = []
        for trace, a, b in ((ab, .5, 1.1), (ba, 1.1, .5)):
            with self.subTest(t_center=a, r_center=b):
                truth = direct(a, b)
                fit = p.analyze(trace, .0005)
                self.assertEqual(fit["outcome"], "model-supported")
                self.assertLess(abs(fit["power"] - truth["p"]), 1e-4)
                self.assertLess(abs(fit["heat"] - truth["heat"]/truth["P0"]), 1e-4)
                self.assertNotIn("width_demo", fit)
                powers.append(fit["power"])
        self.assertGreater(powers[1] - powers[0], .002)

    def test_ledger_starts_and_jacobian(self):
        fit = self.out
        ledger = fit["ledger"]
        self.assertEqual(ledger["order"], ["H", "A", "C", "B"])
        self.assertFalse(ledger["efficiency_claim"])
        self.assertAlmostEqual(ledger["current_pa"] * ledger["bias_uv"], fit["power_aw"], places=9)
        self.assertGreater(ledger["entropy_production"], 0.)
        self.assertAlmostEqual(ledger["benchmark_aw"], 23.29774166, places=7)
        self.assertEqual(len(fit["candidates"]), 3)
        for candidate in fit["candidates"]:
            self.assertTrue(candidate["accepted"])
            self.assertLess(candidate["residual"], 1e-9)
            self.assertLess(candidate["condition"], 20)
        for i in (1, 3):
            self.assertLess(abs(ledger["charge"][i]), 1e-9)
            self.assertLess(abs(ledger["electronic_energy"][i] + ledger["island_to_cold"][i//2]), 1e-9)
        for name in ("heat_closure", "energy_sum", "charge_sum"):
            self.assertLess(abs(ledger[name]), 1e-9)
        numerical = fit["numerical"]
        self.assertLess(numerical["jacobian_max_error"], 1e-7)
        self.assertLess(numerical["grid_max_delta"], 1e-4)
        self.assertEqual(numerical["uniqueness"], "not established")

    def test_moving_state_derivatives_and_lineage(self):
        # Perturb a particular original CSV field and solve the nonlinear system
        # again. Compare its finite difference to the reported line's adjoint.
        line, x, t, r, dt, dr = self.out["influence"]["top_by_derivative"][0]
        np.testing.assert_array_equal(self.data[line-2], [x, t, r])
        for col, derivative in ((1, dt), (2, dr)):
            eps = 1e-5
            powers = []
            for sign in (-1, 1):
                data = self.data.copy()
                data[line-2, col] += eps * sign
                eq = p._Fit(*p._projection(data[:, 0]/p.UNIT, data[:, 1:], "gauss32"))
                powers.append(eq.solve(self.out["candidates"][0]["state"])["power"])
            self.assertAlmostEqual((powers[1]-powers[0])/(2*eps), derivative, places=7)
        rev = p.analyze(self.data, .0005, direction="descending")
        self.assertEqual(rev["plot_lines"], list(range(1602, 1, -1)))
        self.assertEqual(rev["influence"]["top_by_derivative"][0][0], len(self.data)+3-line)
        self.assertEqual(self.out["power"], rev["power"])

    def test_refit_crossing_must_abstain(self):
        self.assertEqual(len(self.out["refits"]), 4)
        self.assertGreater(self.out["sensitivity_pct"][0], 3.)
        for row in self.out["refits"]:
            self.assertTrue(row["accepted"])
            self.assertGreater(abs(row["state"][1] - self.out["candidates"][0]["state"][1]), 1e-4)
        x = self.data[:, 0]
        step = p._step(x, .75*p.UNIT, .5)
        near = p.analyze(np.column_stack((x, step, step)), .0005)
        self.assertLess(near["sensitivity_pct"][0], 0)
        self.assertGreater(near["sensitivity_pct"][1], 0)
        self.assertEqual(near["outcome"], "inconclusive")
        self.assertIn("both sides", near["reason"])

    def test_failure_modes(self):
        singular = self.data.copy()
        singular[:, 1:] = 1.
        case = p.analyze(singular, .0005)
        self.assertEqual(case["outcome"], "inconclusive")
        self.assertIsNone(case["power"])
        self.assertEqual(len(case["candidates"]), 3)
        self.assertTrue(all(c["reasons"] for c in case["candidates"]))
        json.dumps(case, allow_nan=False)
        with patch.object(p, "GRID_TOL", 1e-10):
            case = p.analyze(self.data, .0005)
            self.assertEqual(case["outcome"], "inconclusive")
            self.assertIn("quadrature", case["reason"])

    def test_low_level_guardrails(self):
        for data in (self.data[1:], self.data[:-1], self.data[::-1],
                     self.data[::2], np.repeat(self.data, 2, axis=0),
                     self.data[:, :2], np.array([[0, np.nan, .2], [1, .4, .1]])):
            with self.assertRaises(ValueError):
                p.analyze(data, .0005)
        for err in (True, -.01, .1, .00099, np.nan, np.inf):
            with self.assertRaises(ValueError):
                p.analyze(self.data, err)
        with self.assertRaises(ValueError):
            p.analyze(self.data, .0005, direction="auto")

    def test_illustrative_leak_change_can_reverse_power(self):
        # Explicitly experimental model change, outside reference replay.
        q = p._projection(self.data[:, 0]/p.UNIT, self.data[:, 1:], "gauss32")
        perturb = p._Fit(*q, multiplier=2.5).solve(p.SEEDS[0])
        self.assertTrue(perturb["accepted"])
        self.assertLess(perturb["gain_pct"], 0)
        self.assertGreater(self.out["gain_pct"], 0)


if __name__ == "__main__":
    unittest.main()
