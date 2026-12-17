"""Regression checks for the public synthetic examples."""
from decimal import Decimal, localcontext
from fractions import Fraction as F
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "reference"


class ResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from lab import research
        cls.engine = research
        cls.results = {name: research.run(name) for name in research.CASES}

    def test_named_cases_and_evidence(self):
        self.assertEqual(set(self.results), {"voltage-002", "voltage-003", "equal-scan",
                                             "harmonic", "flat", "conflict", "cycles", "controls"})
        for name, d in self.results.items():
            with self.subTest(case=name):
                self.assertEqual(d, json.loads(json.dumps(d, allow_nan=False)))
                self.assertEqual(d["evidence_class"], "synthetic")
                self.assertEqual(d["case"], name)
                self.assertIsNone(d["gain_pct"])
                self.assertTrue(d["reason"] and d["next_test"] and d["assumptions"])
                self.assertTrue(d["scope"] and d["affected"] and d["source_hashes"])
                for rel, expected in d["source_hashes"].items():
                    self.assertEqual(hashlib.sha256((ROOT / rel).read_bytes()).hexdigest(), expected)
        for unsupported in ("", "../harmonics", "voltage-004", "measured", "raw", None):
            with self.assertRaises(ValueError):
                self.engine.run(unsupported)

    def test_voltage_outward_against_rational_series(self):
        # Independent arithmetic. ln 2 = 2 atanh(1/3), with a geometric
        # remainder bound. 90 terms place the uncertainty well below 1e-60.
        data = json.loads((REF / "landscape/example.json").read_bytes(), parse_float=F)
        z = F(1, 3)
        n = 90
        partial = 2 * sum(z**j / j for j in range(1, 2*n, 2))
        upper = partial + 2*z**(2*n+1) / ((2*n+1) * (1-z*z))
        a, b, v = data["A"]["mu"], data["B"]["mu"], data["V"]
        self.assertTrue(1 <= min(data["A"]["T"] + data["B"]["T"]))
        self.assertTrue(2 >= max(data["A"]["T"] + data["B"]["T"]))
        self.assertTrue(b[0] < 0 < v < a[1])
        area_hi = a[1] - b[0] + 2*upper
        for name, rho in [("voltage-002", F(2, 1000)), ("voltage-003", F(3, 1000))]:
            result = self.results[name]
            p0, p1 = map(F, result["details"]["power_decimal"])
            lower = v*(a[0] - b[1] - v - rho*area_hi)
            higher = v*(a[1] - b[0] - v + rho*area_hi)
            self.assertLessEqual(p0, lower)
            self.assertGreaterEqual(p1, higher)
            self.assertLess(lower-p0, F(1, 10**58))
            self.assertLess(p1-higher, F(1, 10**58))
            ref = F("0.316346711370206")
            g0, g1 = map(F, result["details"]["gain_percent_decimal"])
            self.assertLessEqual(g0, 100*(lower/ref - 1))
            self.assertGreaterEqual(g1, 100*(higher/ref - 1))
            self.assertLessEqual(F(result["interval_pct"][0]), g0)
            self.assertGreaterEqual(F(result["interval_pct"][1]), g1)

    def test_voltage_against_archived_floating_screen(self):
        p = subprocess.run([sys.executable, "-B", "voltage.py", "example.json"],
                           cwd=REF / "landscape", text=True, capture_output=True,
                           check=True, timeout=15)
        for name, expected in [("voltage-002", "model-supported"), ("voltage-003", "inconclusive")]:
            d = self.results[name]
            lo, hi = d["interval_pct"]
            self.assertEqual(d["outcome"], expected)
            line = next(x for x in p.stdout.splitlines() if x.startswith("rho %.3f " % d["details"]["group_error"]))
            self.assertIn(f"[{lo:.4f}%, {hi:.4f}%]", line)
            self.assertEqual(lo <= 0 <= hi, expected == "inconclusive")
            self.assertTrue(any("Per-port" in s for s in d["assumptions"]))

    def test_voltage_rejects_bad_assumptions_and_resists_context_changes(self):
        data = json.loads((REF / "landscape/example.json").read_bytes(), parse_float=Decimal)
        for val in ("-0.1", "2.01", "NaN", "Infinity"):
            with self.assertRaises(ValueError):
                self.engine._bounds(data, Decimal(val))
        for key, endpoints in (("T", [Decimal(0), Decimal(1)]), ("mu", [Decimal(2), Decimal(1)])):
            invalid = dict(data, A={**data["A"], key: endpoints})
            with self.assertRaises(ValueError):
                self.engine._bounds(invalid, Decimal("0.003"))
        with localcontext() as ctx:
            ctx.prec = 3
            self.assertEqual(self.engine.run("voltage-003"), self.results["voltage-003"])

    def test_equal_scan_keeps_both_combined_hypotheses(self):
        result = self.results["equal-scan"]
        self.assertEqual(result["outcome"], "inconclusive")
        self.assertIsNone(result["interval_pct"])
        pairs = result["details"]["pairs"]
        self.assertEqual(len(pairs), 2)
        for pair, expected in zip(pairs, ((4.06727727, -6.53939346), (.24664008, -.21846067))):
            self.assertLess(pair["max_abs_scan_difference"], 1e-11)
            self.assertEqual(len(pair["models"]), 2)
            for d, gain in zip(pair["models"], expected):
                self.assertAlmostEqual(d["gain_pct"], gain, places=7)
                self.assertLess(d["residual"], 1e-9)
                self.assertLess(d["gain_change_pct"], 1e-7)

    def test_harmonics_require_signed_phase(self):
        profile = self.results["harmonic"]["details"]["profile"]
        self.engine._phase_guard(profile)
        for changes in (dict(signed=False), dict(signed=1), dict(quantity="magnitude"),
                        dict(reference=""), dict(phase_deg=[0, 0, 1, 0]),
                        dict(amplitude="rms"), dict(orders=[1, 2])):
            with self.assertRaises(ValueError):
                self.engine._phase_guard({**profile, **changes})

    def test_harmonic_known_peak_and_gain(self):
        d = self.results["harmonic"]
        self.assertEqual(d["outcome"], "model-supported")
        details = d["details"]
        for name, value in (("peak", F(4, 5)), ("gain_H2_over_H3", F(86, 107)),
                            ("gain_H2_over_H1", F(86, 123))):
            lower, upper = map(F, details["verification"][name])
            self.assertLess(lower, value)
            self.assertGreater(upper, value)
        for sv in details["window_singular_values"].values():
            self.assertGreater(min(sv), details["slope_error_frobenius"])

    def test_flat_is_unresolved_and_conflict_is_rejected(self):
        flat, conflict = self.results["flat"], self.results["conflict"]
        self.assertEqual(flat["outcome"], "inconclusive")
        self.assertEqual(conflict["outcome"], "unsupported")
        for sv in flat["details"]["window_singular_values"].values():
            self.assertLess(max(sv), flat["details"]["slope_error_frobenius"])
        for d in (flat, conflict):
            self.assertNotIn("peak", d["details"]["verification"])
        self.assertIn("2–962", conflict["affected"])

    def test_raw_cycles_keep_exact_signs_and_reject_missing_phase(self):
        from reference.research.benchmark import sparse
        case = self.results["cycles"]
        self.assertEqual(case["outcome"], "model-supported")
        self.assertIsNone(case["interval_pct"])
        for name, direction in (("plus", 1), ("minus", -1)):
            row = case["details"][name]
            self.assertEqual(row["sample_count"], 64)
            self.assertAlmostEqual(float(F(row["center_exact"])), direction * .00166320264196, places=13)
            lo, hi = map(F, row["interval_exact"])
            self.assertEqual(hi-lo, F(1484,1000000))
            self.assertGreater(min(lo*direction,hi*direction), 0)
            with (REF / "research/benchmark" / f"case-{name}.csv").open() as f:
                data = sparse.read(f)
            shifted = {k:y+F(k[0], 100) for k,y in data.items()}
            self.assertEqual(sparse.estimate(shifted), F(row["center_exact"]))
            shifted.popitem()
            with self.assertRaises(ValueError):
                sparse.estimate(shifted)

    def test_timing_and_heating_controls(self):
        result = self.results["controls"]
        self.assertEqual(result["outcome"], "unsupported")
        lag = result["details"]["lag"]
        self.assertGreater(lag["fast"]["max_up_down_difference"], 2*lag["per_trace_error"])
        self.assertLess(lag["slow"]["max_up_down_difference"], 2*lag["per_trace_error"])
        self.assertEqual(lag["fast"]["affected_samples"], [[103, 539]])
        self.assertEqual(lag["slow"]["affected_samples"], [])
        self.assertEqual(result["details"]["heating"]["affected_samples"], [3])

    def test_shape_holdout_and_bias_reversal(self):
        details = self.results["controls"]["details"]
        paired = details["shared_spectrum"]
        self.assertEqual(paired["original"]["status"], "CONDITIONAL_ONLY")
        self.assertEqual(paired["modified"]["status"], "MODEL_CONFLICT")
        self.assertLess(paired["modified"]["observed_4_over_2"][1], paired["modified"]["predicted_4_over_2"][0])
        self.assertNotIn("estimate_mK", paired["modified"])
        bias = details["operating_bias"]
        self.assertTrue(bias["sign_reversal"])
        self.assertAlmostEqual(bias["changed_width"]["gain_pct"], -.2238188443, places=7)


if __name__ == "__main__":
    unittest.main()
