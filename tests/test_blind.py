"""Offline custody and verifier rejection tests. No network or external keys."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from lab import blind as b


class Pilot(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.demo = self.tmp / "demo"
        example = self.tmp / "practice"
        b._example(example)
        self.plan, self.observations, self.predictions = [
            b._read(example / (name + ".json")) for name in ("plan", "observations", "predictions")]
        self.c, self.a, self.r = [b.Ed25519PrivateKey.generate() for _ in b.ROLES]
        self.public = dict(zip(b.ROLES, map(b._public, (self.c, self.a, self.r))))
        self.roots = b.trust(self.public)
        self.sealed, self.secret = b.seal(self.roots, self.c, self.plan, self.observations)
        self.committed = b.predict(self.roots, self.a, self.sealed, self.predictions)
        self.receipt = b.digest(self.committed[-1])
        self.witnessed = b.witness(self.roots, self.r, self.committed, self.receipt, 12.5)
        self.pin = b.digest(self.witnessed[-1])
        self.open = b.unblind(self.roots, self.c, self.sealed, self.witnessed, self.pin, self.secret)

    def test_seal_does_not_disclose_opening_or_truth(self):
        other, _ = b.seal(self.roots, self.c, self.plan, self.observations)
        self.assertNotEqual(other[0]["body"]["commitment"], self.sealed[0]["body"]["commitment"])
        private = self.secret["nonce"].encode()
        for chain in (self.sealed, self.committed, self.witnessed):
            raw = b.canonical(chain)
            self.assertNotIn(private, raw)
            self.assertNotIn(b"raw_sha256", raw)
            self.assertNotIn(b"lab_aw", raw)
            with self.assertRaises(ValueError):
                b.score(self.roots, chain)

    def test_precommit_required_and_only_first_prediction_counts(self):
        with self.assertRaises(ValueError):
            b.unblind(self.roots, self.c, self.sealed, self.committed, self.receipt, self.secret)
        with self.assertRaises(ValueError):
            b.predict(self.roots, self.a, self.committed, self.predictions)
        revised = deepcopy(self.predictions)
        revised[1].update(power_aw=25.0, interval_aw=[24.8, 25.2])
        result = b.predict(self.roots, self.a, self.open, revised)
        self.assertEqual(result[-1]["stage"], "exploratory")
        score = b.score(self.roots, result)
        self.assertEqual(score["total"], 4)
        self.assertEqual(score["exploratory_runs"], 1)
        self.assertEqual(score["paired_n"], 2)
        self.assertEqual(score["review_minutes"], 12.5)
        self.assertAlmostEqual(score["paired_median_absolute_error_aw"]["workbench"], 1.55)
        self.assertEqual(score["counts"], dict(predict=2, abstain=1, exclude=1, fail=0,
                                               missing_truth=0, evaluated=2, outside_limit=1,
                                               bands_scored=2, covered=1, resolved_truth=2,
                                               wrong_direction=1, reruns_assessed=4, avoidable_reruns=1))

    def test_no_self_review_or_rekey_as_reviewer(self):
        with self.assertRaises(ValueError):
            b.trust(dict(self.public, reviewer=self.public["analyst"]))
        with self.assertRaises(ValueError):
            b.witness(self.roots, self.a, self.committed, self.receipt, 2)
        with self.assertRaises(ValueError):
            b.unblind(self.roots, self.r, self.sealed, self.witnessed, self.pin, self.secret)

    def test_exact_pins_forks_and_wrong_opening(self):
        with self.assertRaises(ValueError):
            b.witness(self.roots, self.r, self.committed, self.pin, 2)
        with self.assertRaises(ValueError):
            b.unblind(self.roots, self.c, self.sealed, self.witnessed, self.receipt, self.secret)
        forged = deepcopy(self.secret)
        forged["observations"][2]["lab_aw"] += 0.01
        with self.assertRaises(ValueError):
            b.unblind(self.roots, self.c, self.sealed, self.witnessed, self.pin, forged)
        alternate, _ = b.seal(self.roots, self.c, self.plan, self.observations)
        with self.assertRaises(ValueError):
            b.unblind(self.roots, self.c, alternate, self.witnessed, self.pin, self.secret)
        with self.assertRaises(ValueError):
            b.verify(self.roots, self.committed, expected=self.pin)

    def test_tampering_with_result_or_reordering(self):
        damaged = deepcopy(self.open)
        damaged[1]["body"]["predictions"][0]["digest"] = "b" * 64
        for variant in (damaged, self.open[::-1], self.open[:2] + self.open[3:]):
            with self.assertRaises(ValueError):
                b.verify(self.roots, variant)

    def test_rotation_archive_and_revocation(self):
        tip = b.verify(self.roots, self.open)
        replacement = b.Ed25519PrivateKey.generate()
        current = b.rotate(self.roots, "analyst", b._public(replacement))
        with self.assertRaises(ValueError):
            b.verify(current, self.open)
        with self.assertRaises(ValueError):
            b.verify(current, self.open, archive=True)
        self.assertEqual(b.verify(current, self.open, tip, archive=True), tip)
        b.predict(current, replacement, self.sealed, self.predictions)
        revoked = b.revoke(current, b.digest(self.public["analyst"]))
        with self.assertRaises(ValueError):
            b.verify(revoked, self.open, tip, archive=True)
        with self.assertRaises(ValueError):
            b.rotate(current, "analyst", self.public["reviewer"])

    def test_incomplete_holdout_or_contaminated_split(self):
        for plan in (dict(self.plan, training_devices=["dev2"]),
                     dict(self.plan, training_cooldowns=["test1"]),
                     dict(self.plan, cases=self.plan["cases"][:3])):
            with self.assertRaises(ValueError):
                b.seal(self.roots, self.c, plan, self.observations[:len(plan["cases"])])
        bad_band = deepcopy(self.predictions)
        bad_band[0]["interval_aw"] = [23.1, 24.9]
        for rows in (bad_band, self.predictions[:3], self.predictions[::-1]):
            with self.assertRaises(ValueError):
                b.predict(self.roots, self.a, self.sealed, rows)

    def test_missing_truth_and_failures_count(self):
        obs = deepcopy(self.observations)
        obs[0].update(power_aw=None, error_aw=None)
        obs[1]["error_aw"] = 10.0
        p = deepcopy(self.predictions)
        p[2]["decision"] = "fail"
        chain, secret = b.seal(self.roots, self.c, self.plan, obs)
        pred = b.predict(self.roots, self.a, chain, p)
        check = b.witness(self.roots, self.r, pred, b.digest(pred[-1]), 10)
        raw = b.unblind(self.roots, self.c, chain, check, b.digest(check[-1]), secret)
        report = b.score(self.roots, raw)
        self.assertEqual(report["total"], 4)
        self.assertEqual(report["counts"]["missing_truth"], 1)
        self.assertEqual(report["counts"]["resolved_truth"], 0)
        self.assertEqual(report["counts"]["fail"], 1)
        self.assertEqual(report["paired_n"], 1)

    def test_interactive_demo_seals_random_truth(self):
        before = b.status(self.demo)
        self.assertIsNone(before["observation"])
        self.assertIsNone(before["prediction"])
        with self.assertRaises(ValueError):
            b.reveal(self.demo)
        after = b.commit(self.demo, "run1", "0"*64, None)
        self.assertEqual(after["prediction"]["decision"], "abstain")
        self.assertEqual(after["receipts"][0], before["receipt"])
        self.assertIsNone(after["observation"])
        with self.assertRaises(ValueError):
            b.commit(self.demo, "run2", "1"*64, 24.0)
        result = b.reveal(self.demo)
        self.assertEqual(result["phase"], "revealed")
        self.assertEqual(result["receipts"][1], after["receipt"])
        self.assertIsNotNone(result["observation"])
        self.assertTrue(result["verified"])
        with self.assertRaises(ValueError):
            b.reveal(self.demo)
        (self.demo / "committed.json").unlink()
        with self.assertRaises(ValueError):
            b.status(self.demo)

    def test_atomic_create_and_bad_json(self):
        path = self.tmp / "data"
        b._write(path, b'{"x":0,"x":1}')
        with self.assertRaises(FileExistsError):
            b._write(path, b"changed")
        with self.assertRaises(ValueError):
            b._read(path)

    @patch("lab.blind.getpass.getpass", return_value="test only random passphrase")
    def test_cli_encrypted_keys_and_journal_rejection(self, _):
        def invoke(command, *files):
            args = [s if s.startswith("--") or len(s) == 64 or s == "5"
                    else str(self.tmp / s) for s in files]
            buf = io.StringIO()
            with redirect_stdout(buf):
                b._cli([command, *args])
            return buf.getvalue()
        for role in ("c", "a", "r"):
            invoke("keygen", role + ".key", role + ".pub")
            key_path = self.tmp / (role + ".key")
            self.assertIn("ENCRYPTED PRIVATE KEY", key_path.read_text())
            if os.name == "posix":
                self.assertEqual(key_path.stat().st_mode & 0o077, 0)
        invoke("trust", "c.pub", "a.pub", "r.pub", "trust.json")
        invoke("seal", "trust.json", "c.key", "practice/plan.json", "practice/observations.json", "vault")
        args = ("trust.json", "a.key", "vault/sealed.json", "practice/predictions.json")
        pred = json.loads(invoke("predict", *args, "pred.json"))
        with self.assertRaises(ValueError):
            invoke("predict", *args, "second.json")
        self.assertFalse((self.tmp / "second.json").exists())
        rev = json.loads(invoke("witness", "trust.json", "r.key", "pred.json", pred["receipt"],
                                "5", "reviewed.json"))
        opened = json.loads(invoke("unblind", "trust.json", "c.key", "vault", "reviewed.json",
                                   rev["receipt"], "open.json"))
        verified = json.loads(invoke("verify", "trust.json", "open.json", "--expected", opened["receipt"]))
        self.assertEqual(verified["stage"], "revealed")
        self.assertEqual(verified["receipts"][1], pred["receipt"])
        self.assertEqual(verified["receipts"][2], rev["receipt"])
        self.assertEqual(verified["score"]["total"], 4)


if __name__ == "__main__":
    unittest.main()
