"""Adversarial synthetic eligibility tests. Run with python -m unittest tests.test_intake."""
from pathlib import Path
import hashlib
import json
import unittest

import numpy as np

from lab import intake


BASE = Path(__file__).resolve().parents[1]
EXAMPLES = BASE / "fixtures"
CLEAN = (EXAMPLES / "clean.csv").read_bytes()
META = (EXAMPLES / "clean.json").read_bytes()
D = json.loads(META)


def pair(stem):
    return tuple((EXAMPLES / (stem + ext)).read_bytes() for ext in (".csv", ".json"))


def bind(raw=CLEAN, **fields):
    d = {**D, "scan_sha256": hashlib.sha256(raw).hexdigest(), **fields}
    return raw, json.dumps(d).encode()


def mutate(index, new_row):
    rows = CLEAN.splitlines()
    rows[index-1] = new_row
    return b"\n".join(rows) + b"\n"


class Intake(unittest.TestCase):
    def rejected(self, pair, code=None, outcome=None):
        status, arr = intake.inspect_scan(*pair)
        self.assertIsNone(arr)
        self.assertNotEqual(status["outcome"], "ready")
        self.assertTrue(status["reason"] and status["next_test"])
        self.assertEqual(status, json.loads(json.dumps(status, allow_nan=False)))
        if code:
            self.assertEqual(status["code"], code, status["reason"])
        if outcome:
            self.assertEqual(status["outcome"], outcome)
        return status

    def test_eligible(self):
        for stem in ("clean", "asymmetric-a", "asymmetric-b"):
            report, array = intake.inspect_scan(*pair(stem))
            self.assertEqual(report["outcome"], "ready", report["reason"])
            self.assertEqual(array.shape, (1601, 3))
            self.assertEqual(array.flags.writeable, False)
            self.assertEqual(report["preview"], array[:5].tolist())
            self.assertAlmostEqual(report["step_max_kBTcold"], .05)
            self.assertAlmostEqual(report["input_error_budget"], .0007405626)
            self.assertEqual(report["transform"]["output_sha256"], hashlib.sha256(array.tobytes()).hexdigest())
            self.assertEqual(report, json.loads(json.dumps(report, allow_nan=False)))

    def test_same_bytes_need_temperature(self):
        raw, meta = pair("ambiguous")
        self.assertEqual(raw, CLEAN)
        r = self.rejected((raw, meta), "temperature_ambiguity", "inconclusive")
        self.assertEqual(r["rows"], 1601)
        self.assertEqual(r["affected"], "whole scan")

    def test_corrupted_plateau_is_in_range(self):
        raw, meta = pair("deceptive")
        ref = BASE / "reference" / "research" / "intake" / "fixtures"
        self.assertEqual(raw, (ref / "corrupted.csv").read_bytes())
        self.assertEqual(CLEAN, (ref / "synthetic.csv").read_bytes())
        r = self.rejected((raw, meta), "thermal_slope", "invalid")
        self.assertEqual(r["lines"], [602])
        self.assertEqual(r["local_samples"][2]["line"], 602)
        self.assertAlmostEqual(r["local_samples"][2]["values"][1], .004, places=7)

    def test_cumulative_drift_is_detected(self):
        # Each adjacent pair alone is plausible. Accumulated change violates the reachable set.
        x = np.arange(6) * .01 * intake.UEV
        a = np.column_stack([x, np.arange(6)*.0004, np.ones(6)*.5])
        for i in range(len(a)-1):
            self.assertLess(a[i+1, 1]-a[i, 1], 2*D["error_abs"])
        full = np.loadtxt(EXAMPLES / "clean.csv", delimiter=",", skiprows=1)
        full[:6, 1] = a[:, 1]
        with self.assertRaises(intake.Stop) as stop:
            intake._compatible(full, D, {})
        self.assertEqual(stop.exception.details["code"], "thermal_slope")
        self.assertLessEqual(stop.exception.details["lines"][0], 7)

    def test_zero_drive_cannot_be_bypassed(self):
        for fields in [dict(drive_uV_rms=.001), dict(drive_uV_rms=.1, drive_handling="corrected_to_zero"),
                       dict(frequency_hz=110), dict(harmonic=1), dict(phase_reference="unknown"),
                       dict(drive_uV_rms=False), dict(phase_reference=None), dict(amplitude_convention="peak")]:
            with self.subTest(fields=fields):
                self.rejected(bind(**fields), "drive", "unsupported")
        for token in [b"1e-999", b"NaN", b"Infinity", b"-Infinity", b"1e+9999999999999999999999"]:
            self.rejected((CLEAN, META.replace(b'"drive_uV_rms": 0', b'"drive_uV_rms": ' + token)))

    def test_profile_mismatches(self):
        for k, v in dict(hot_mK=16, cold_mK=8, electron_mK=9, calibration_mK=7,
                         bias_kBTcold=.98, representation="raw", channels="r,t", gain=False,
                         fixed_filter_under_load=False, thermal_kernel_only=1, mask_count=1, sign=-1,
                         drift_abs=.0001, modes_per_lead=2, conductance_unit="S",
                         error_type="standard_deviation", source="measured",
                         lever_arm_uev_per_V=1234, axis_calibrated=False, offset_unit="mV").items():
            with self.subTest(key=k):
                self.rejected(bind(**{k: v}), outcome="unsupported")

    def test_identifiers_dates(self):
        self.rejected(bind(calibration_id=""), "identifier")
        self.rejected(bind(instrument_id="../../etc"), "identifier")
        self.rejected(bind(timestamp="2026-12-02T09:00:00Z"), "stale")
        self.rejected(bind(timestamp="2026-12-01T08:59:59Z"), "stale")
        self.rejected(bind(timestamp="2026-12-01"), "time")
        self.rejected(bind(calibrated_at=None), "time")
        self.rejected(bind(stage_mK=-5), "scale")
        self.rejected(bind(temperature_basis=None), "temperature")

    def test_unauthorized_claims_or_fields(self):
        self.rejected(bind(origins={**D["origins"], "electron_mK": "measured"}), "origin")
        self.rejected(bind(origins={}), "origin")
        self.rejected(bind(promote=True), "fields")
        self.rejected(bind(source="measured", evidence_sha256="1"*64), "measured")
        self.rejected(bind(correction={"operation": "clip", "reason": "bad data"}), "correction")
        self.rejected((CLEAN, META.replace(b'"calibration_id"', b'"other"')), "fields")
        self.rejected((CLEAN, META.replace(b'"origins": {', b'"origins": {"gain":"assumed",')), "duplicate_field")

    def test_malformed_bytes_and_resources(self):
        for raw, meta in [(None, META), (CLEAN, None), (b"", META), (CLEAN, b"\xff"),
                          (CLEAN, b"null"), (CLEAN, b"[]"), (CLEAN, b"["*8000+b"]"*8000),
                          (CLEAN, b" "*32769), (CLEAN, b'{"x":' + b"9"*10000 + b"}")]:
            self.rejected((raw, meta))
        for val in [True, 0, 1, -1, 1_000_001, 1.2]:
            self.rejected(bind(row_count=val), "row_count")
        for val in [None, False, 0, -.2, 1, float("nan"), float("inf"), 10**500]:
            self.rejected(bind(error_abs=val))

    def test_single_byte_and_header(self):
        self.rejected((CLEAN[:-1]+b" ", META), "hash_mismatch")
        self.rejected(bind(scan_sha256="1234"), "hash_format")
        for head in [b"gate_mV,t_norm,r_norm", b"offset_uev,r_norm,t_norm", b"offset_uev,t_norm,t_norm"]:
            self.assertEqual(self.rejected(bind(mutate(1, head)), "header")["lines"], [1])
        bom = b"\xef\xbb\xbf" + CLEAN.replace(b"\n", b"\r\n")
        self.assertEqual(intake.inspect_scan(*bind(bom))[0]["outcome"], "ready")

    def test_bad_samples(self):
        for bad, code in [(b"1,0,0,1", "row"), (b"\x00", "row"), (b"", "row"), (b"1,1,", "row"),
                          (b"1,NaN,1", "row"), (b'1,"0",1', "row"), (b"1,0,1e-700", "finite"),
                          (b"1e999,0,1", "finite"), (b"1,0,1.1", "range"), (b"1,-.01,1", "range")]:
            with self.subTest(bad=bad):
                r = self.rejected(bind(mutate(42, bad)), code)
                self.assertEqual(r["lines"], [42])
        self.rejected(bind(CLEAN + b"\n"), "row_count")
        self.rejected(bind(row_count=1602), "row_count")

    def test_coverage_order_spacing_and_budget(self):
        lines = CLEAN.splitlines()
        self.rejected(bind(b"\n".join([lines[0], *lines[2:]]), row_count=1600), "coverage")
        self.rejected(bind(mutate(3, lines[1])), "order")
        self.rejected(bind(mutate(3, b"-99,0,0")), "order")
        self.rejected(bind(b"\n".join(lines[:300]+lines[301:]), row_count=1600), "gap")
        self.rejected(bind(error_abs=.0008), "budget", "inconclusive")
        self.rejected(bind(intake.HEADER + b"\n-60,0,0\n60,1,1\n", row_count=2, step_uev=120), "spacing")

    def test_auditable_reverse(self):
        def backward(raw):
            hdr, *data = raw.splitlines()
            return b"\n".join([hdr, *reversed(data)])
        raw = backward(CLEAN)
        self.rejected(bind(raw), "order")
        self.rejected(bind(raw, direction="descending"), "correction")
        correction = {"operation": "reverse", "reason": "Acquired from positive to negative."}
        fields = dict(direction="descending", correction=correction)
        r, a = intake.inspect_scan(*bind(raw, **fields))
        forward, b = intake.inspect_scan(CLEAN, META)
        np.testing.assert_array_equal(a, b)
        self.assertEqual(r["transform"]["operation"], "reverse")
        self.assertEqual(r["transform"]["output_sha256"], forward["transform"]["output_sha256"])
        self.assertNotEqual(r["raw_sha256"], forward["raw_sha256"])
        self.assertEqual(r["preview"][0], b[-1].tolist())
        d = self.rejected(bind(backward(pair("deceptive")[0]), **fields), "thermal_slope")
        self.assertEqual(d["lines"], [1002])


if __name__ == "__main__":
    unittest.main()
