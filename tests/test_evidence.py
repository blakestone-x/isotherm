"""The reviewer must catch inconsistent exports even when the test signer endorses them."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lab.__main__ import run_example
from lab.core import Integrity, encode, sha
from lab.evidence import verify, verification_log
from lab.report import report


class EvidenceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.original = Path(tmp.name) / "blocked"
        run_example(cls.original, "deceptive")
        cls.key = Ed25519PrivateKey.generate()
        cls.pub = cls.key.public_key().public_bytes_raw()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "copy"
        self.restore()

    def restore(self):
        shutil.copytree(self.original, self.folder, dirs_exist_ok=True)
        self.row = json.loads((self.folder / "run.json").read_bytes())
        self.result = json.loads((self.folder / "result.json").read_bytes())
        (self.folder / "verification.log").write_bytes(
            verification_log(self.row["finished"], self.row, self.pub))

    def sign(self):
        files = {p.relative_to(self.folder).as_posix(): sha(p.read_bytes())
                 for p in self.folder.rglob("*")
                 if p.is_file() and p.name not in ("manifest.json", "manifest.sig")}
        msg = encode(dict(format="isotherm-evidence/1", public_key=self.pub.hex(), files=files))
        (self.folder / "manifest.json").write_bytes(msg)
        (self.folder / "manifest.sig").write_bytes(self.key.sign(msg))

    def rejected(self, message):
        self.sign()
        with self.assertRaisesRegex(Integrity, message):
            verify(self.folder, sha(self.pub))

    def test_untrusted_replacement_source_and_lock(self):
        for name in ("source/lab/physics.py", "requirements.lock"):
            with self.subTest(name=name):
                self.restore()
                document = self.folder / name
                data = document.read_bytes()
                document.write_bytes(b"#" + data[1:])
                self.rejected("Source or dependency")

    def test_closed_model_inventory(self):
        for name in ("source/lab/physics.py", "report.pdf", "transform.json"):
            with self.subTest(name=name):
                self.restore()
                (self.folder / name).unlink()
                self.rejected("inventory")
        self.restore()
        (self.folder / "roots.json").write_text("{}")
        self.rejected("inventory")

    def test_unsupported_policy_with_self_consistent_ids(self):
        spec = self.row["spec"]
        spec["policy"]["id"] = "intake/999"
        self.row["id"] = sha(encode(spec))
        self.row["digest"] = sha(encode(spec) + encode(self.result))
        (self.folder / "run.json").write_bytes(encode(self.row))
        (self.folder / "verification.log").write_bytes(
            verification_log(self.row["finished"], self.row, self.pub))
        self.rejected("policy")

    def test_misleading_receipt_transform_or_report(self):
        for name, message in (("README.txt", "receipt"), ("verification.log", "receipt"),
                              ("transform.json", "Transformation"), ("report.pdf", "PDF")):
            with self.subTest(name=name):
                self.restore()
                document = self.folder / name
                document.write_bytes(document.read_bytes() + b" ")
                self.rejected(message)

    def test_review_scope_and_approval(self):
        r = self.row
        review = dict(schema="Review/1", version=1, lab_id=r["lab_id"], project_id=r["project_id"],
                      id="a"*32, run_id=r["id"], digest=r["digest"], decision="reject",
                      created=r["finished"], note="Slope check failed", reviewer="Local reviewer / test",
                      simulated=True, distinct_session=True)

        def attach(rows):
            (self.folder / "reviews.json").write_bytes(encode(rows))
            (self.folder / "report.pdf").write_bytes(report(dict(r, result=self.result, reviews=rows)))

        attach([review])
        self.sign()
        self.assertEqual(verify(self.folder, sha(self.pub))["outcome"], "invalid")
        for rows in ([review,review], [dict(review, decision="approve")],
                     [dict(review, simulated=False)], [dict(review, project_id="other")]):
            attach(rows)
            self.rejected("[Rr]eview")

    def test_reject_ambiguous_json_and_malformed_trust(self):
        self.sign()
        with self.assertRaises(Integrity):
            verify(self.folder, "")
        manifest = self.folder / "manifest.json"
        msg = b'{"format":"alternate",' + manifest.read_bytes()[1:]
        manifest.write_bytes(msg)
        (self.folder / "manifest.sig").write_bytes(self.key.sign(msg))
        with self.assertRaisesRegex(Integrity, "noncanonical"):
            verify(self.folder)
        for content in (b"[]", b"null", b"{", b"1e999", b'{"files":null}'):
            manifest.write_bytes(content)
            with self.assertRaises(Integrity):
                verify(self.folder)
