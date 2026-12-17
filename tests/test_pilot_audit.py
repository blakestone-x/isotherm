"""No measurements. All acquisition-shaped files are test doubles in private temp directories."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from pilot import audit


class OfflineAudit(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.paths = {k: self.base / name for k, name in audit.INPUTS.items()}
        self.bundle = self.base / "private"
        fx = audit.ROOT / "reference/research/intake/fixtures"
        self.paths["scan"].write_bytes((fx / "synthetic.csv").read_bytes())
        self.paths["raw"].write_bytes(b"FAKE raw bytes. No instrument or measured data.")
        self.paths["evidence"].write_bytes(b"FAKE calibration bytes. Never a certificate.")
        self.m = json.loads((fx / "synthetic.json").read_bytes())
        self.m.update(source="measured", run_id="fake-transaction-01", device_id="fake-synthetic-router",
                      instrument_id="fake-electrometer", normalization_id="fake-conversion")
        for k in ("raw", "evidence"):
            self.m[k+"_sha256"] = audit.digest(self.paths[k].read_bytes())
        self.bind()

    def bind(self):
        mb = audit.encode(self.m)
        self.paths["manifest"].write_bytes(mb)
        self.s = audit.template(mb)
        self.s.update(lab_id="fake-lab", project_id="fake-pilot", analyst_id="fake-operator",
                      cooldown_id="fake-cooldown", calibration_id="fake-cal", thermometer_id="fake-temp",
                      timestamp="2026-01-01T01:00:00Z", calibrated_at="2026-01-01T00:00:00Z",
                      calibration_expires="2026-01-02T00:00:00Z", stage_mK=7.9, gain=1., sign=1,
                      step_uev=.05*audit.intake.UEV, divider=1, time_constant_s=.1, drift_abs=.00001,
                      normalization_reason="TEST ONLY. Synthetic examples, no instrument.")
        # Fake tags exercise the declared source contract, never empirical support.
        for labels in ("origins", "manifest_origins"):
            self.s[labels] = dict.fromkeys(self.s[labels], "assumed")
        self.s["origins"].update(electron_mK="measured", stage_mK="measured", drive_uV_rms="measured")
        self.s["manifest_origins"].update(calibration_mK="measured", drive_uV_rms="measured")
        self.settings()

    def settings(self, **extra):
        self.paths["settings"].write_bytes(audit.encode({**self.s, **extra}))

    def cli(self, *args, expected=0):
        p = subprocess.run([sys.executable, "-B", "-m", "pilot.audit", *args], cwd=audit.ROOT,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, expected, p.stderr + p.stdout[:600])
        return json.loads(p.stdout)

    def test_full_cli_and_original_validator(self):
        args = [field for k, item in self.paths.items() for field in ("--"+k, item)]
        result = self.cli("assess", "--out", self.bundle, "--fit", "--include-inputs", *args)
        pin = result["manifest_sha256"]
        f = json.loads((self.bundle / "finding.json").read_bytes())
        self.assertEqual(f["outcome"], "inconclusive")
        self.assertEqual(f["reviewer_approval"], "none")
        self.assertEqual(f["conditional_model"]["outcome"], "model-supported")
        self.assertAlmostEqual(f["conditional_model"]["gain_pct"], 4.061, delta=.002)
        self.assertEqual(f["preflight"]["validator_sha256"], audit.ORIGINAL_DIGEST)
        self.assertIn("EVIDENCE_REVIEW_REQUIRED", f["preflight"]["flags"])
        for k, name in audit.INPUTS.items():
            self.assertEqual((self.bundle / name).read_bytes(), self.paths[k].read_bytes())
        self.assertTrue((self.bundle / "report.pdf").read_bytes().startswith(b"%PDF-"))
        self.cli("verify", self.bundle, "--pin", pin)
        self.cli("replay", self.bundle, "--pin", pin)
        if os.name == "posix":
            self.assertEqual(self.bundle.stat().st_mode & 0o077, 0)
        p = self.bundle / "instrument.bin"
        p.write_bytes(p.read_bytes()[:-1] + b"?")
        self.cli("verify", self.bundle, "--pin", pin, expected=2)

    def test_default_omits_private_data_and_replays(self):
        pin, finding = audit.export(self.bundle, self.paths)
        self.assertIsNone(finding["conditional_model"])
        self.assertFalse(set(audit.INPUTS.values()).intersection(p.name for p in self.bundle.iterdir()))
        for p in self.bundle.iterdir():
            self.assertNotIn(b"fake-transaction-01", p.read_bytes())
            self.assertNotIn(b"FAKE raw bytes", p.read_bytes())
        with self.assertRaises(audit.Blocked):
            audit.replay(self.bundle)
        self.assertEqual(audit.replay(self.bundle, pin, self.paths)[1], finding)
        with self.assertRaises(audit.Blocked):
            audit.export(self.bundle, self.paths, include=True)
        with self.assertRaises(audit.Blocked):
            audit.verify(self.bundle, "1"*64)
        (self.bundle / "extra").write_bytes(b"extra")
        with self.assertRaises(audit.Blocked):
            audit.verify(self.bundle, pin)

    def test_restricted_fit_replay_requires_source(self):
        args = [field for k, item in self.paths.items() for field in ("--"+k, item)]
        pin = self.cli("assess", "--out", self.bundle, "--fit", *args)["manifest_sha256"]
        f = json.loads((self.bundle / "finding.json").read_bytes())
        self.assertFalse(f["inputs_included"])
        for key in ("plot", "plot_lines", "influence"):
            self.assertNotIn(key, f["conditional_model"])
        self.cli("replay", self.bundle, "--pin", pin, *args)
        self.paths["evidence"].write_bytes(b"FAKE altered")
        self.cli("replay", self.bundle, "--pin", pin, *args, expected=2)

    def test_all_input_bindings_and_stale_calibration(self):
        for k in audit.INPUTS:
            with self.subTest(key=k):
                original = self.paths[k].read_bytes()
                self.paths[k].write_bytes(original + b"!")
                with self.assertRaises(audit.Blocked):
                    audit.assess(self.paths)
                self.paths[k].write_bytes(original)
        for fields in [dict(electron_mK=7), dict(temperature_basis="from_width"),
                       dict(calibration_expires=self.s["timestamp"]), dict(drive_uV_rms=.001),
                       dict(time_constant_s=-1), dict(sign=True), dict(gain=0), dict(mask_count=1),
                       dict(frequency_hz=17), dict(sign=0), dict(lever_arm_uev_per_V=.1),
                       dict(direction="descending"), dict(temperature_basis=None), dict(step_uev=.1),
                       dict(origins={}), dict(manifest_sha256="a"*64), dict(extra="value")]:
            with self.subTest(settings=fields):
                self.settings(**fields)
                with self.assertRaises(audit.Blocked):
                    audit.export(self.bundle, self.paths, fit=True, include=True)
                self.assertFalse(self.bundle.exists())

    def test_opaque_data_and_nonzero_drive(self):
        self.m.update(drive_uV_rms=.05, drive_handling="corrected_to_zero")
        self.bind()
        with self.assertRaisesRegex(audit.Blocked, "excitation"):
            audit.assess(self.paths)
        self.m.update(drive_uV_rms=0, drive_handling="zero_amplitude_limit")
        self.m["raw_sha256"] = self.m["scan_sha256"]
        self.paths["raw"].write_bytes(self.paths["scan"].read_bytes())
        self.bind()
        with self.assertRaisesRegex(audit.Blocked, "provenance"):
            audit.assess(self.paths)

    def test_original_rejects_record_602(self):
        b = (audit.ROOT / "fixtures/deceptive.csv").read_bytes()
        self.paths["scan"].write_bytes(b)
        self.m["scan_sha256"] = hashlib.sha256(b).hexdigest()
        self.bind()
        with self.assertRaises(audit.Blocked) as err:
            audit.assess(self.paths, fit=True)
        self.assertEqual(err.exception.result["lines"], [602])

    def test_blank_worksheet_and_metadata_corruption(self):
        blank = self.cli("template", "--manifest", self.paths["manifest"])
        self.assertIsNone(blank["stage_mK"])
        self.paths["settings"].write_bytes(audit.encode(blank))
        with self.assertRaises(audit.Blocked):
            audit.assess(self.paths)
        for data in (b'{"gain":1,"gain":2}', b'{"gain":NaN}', b'{"drive_uV_rms":1e-999}', b'[]'):
            with self.assertRaises(audit.Blocked):
                audit.strict_json(data)


if __name__ == "__main__":
    unittest.main()
