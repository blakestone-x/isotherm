"""Check exports without running code from the evidence bundle."""
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

from lab.__main__ import run_example
from lab.archive import verify_export
from lab.core import Integrity, sha


class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name) / "evidence"
        cls.archive = Path(tmp.name) / "evidence.zip"
        cls.receipt = run_example(None, "deceptive", cls.archive)
        with zipfile.ZipFile(cls.archive) as f:
            f.extractall(cls.folder)

    def test_zip_and_directory_match_including_pinned_key(self):
        pin = self.receipt["key_sha256"]
        verified = verify_export(self.archive, pin)
        self.assertEqual(verified, verify_export(self.folder, pin))
        self.assertEqual(verified["outcome"], "invalid")
        self.assertEqual(verified["trust"], "pinned")
        self.assertEqual(self.receipt["archive_sha256"], sha(self.archive.read_bytes()))
        with self.assertRaisesRegex(ValueError, "new ZIP"):
            run_example(None, "deceptive", self.archive)

    def test_cli_pin_mismatch_reports_clean_stop(self):
        for pin, code in [(self.receipt["key_sha256"], 0), ("0"*64, 1)]:
            r = subprocess.run([sys.executable, "-m", "lab", "verify", str(self.archive),
                                "--fingerprint", pin], capture_output=True, text=True, timeout=45)
            self.assertEqual(r.returncode, code, r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            if not code:
                self.assertEqual(json.loads(r.stdout)["verification"], "PASS")
            else:
                self.assertIn("Untrusted", r.stderr)

    def test_unknown_duplicate_link_and_oversize_stopped_before_replay(self):
        link = zipfile.ZipInfo("scan.csv")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for names in [["../outside"], ["/manifest.json"], ["unrecognized.py"], ["scan.csv","scan.csv"], [link]]:
            with self.subTest(names=names), tempfile.TemporaryDirectory() as scratch:
                path = Path(scratch) / "input.zip"
                with warnings.catch_warnings(), zipfile.ZipFile(path, "w") as z:
                    warnings.simplefilter("ignore", UserWarning)
                    for name in names:
                        z.writestr(name, b"untrusted")
                with patch("lab.archive.verify") as replay, self.assertRaises(Integrity):
                    verify_export(path)
                replay.assert_not_called()
        with patch("lab.archive.MAX_TOTAL", 32), self.assertRaisesRegex(Integrity,"exceeds limits"):
            verify_export(self.archive)

    def test_truncated_archive_and_repacked_modification(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "damaged.zip"
            path.write_bytes(self.archive.read_bytes()[:-1])
            with self.assertRaises(Integrity):
                verify_export(path)
            with zipfile.ZipFile(self.archive) as src, zipfile.ZipFile(path, "w") as out:
                for name in src.namelist():
                    payload = src.read(name)
                    if name == "scan.csv":
                        payload = payload[:-1] + b"!"
                    out.writestr(name, payload)
            with self.assertRaisesRegex(Integrity, "Changed file scan.csv"):
                verify_export(path)
