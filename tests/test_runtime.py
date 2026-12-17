"""Offline installer rejection, independent of the optional runtime ZIP."""
import base64
from hashlib import sha256
from io import BytesIO
import stat
import unittest
from zipfile import ZipFile, ZipInfo

from tools.runtime_inventory import members


def archive(name="module.py", seed=b"payload", link=False, spare=False):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as out:
        member = ZipInfo(name)
        member.external_attr = ((stat.S_IFLNK if link else stat.S_IFREG) | 0o600) << 16
        out.writestr(member, seed)
        digest = base64.urlsafe_b64encode(sha256(b"payload").digest()).decode().rstrip("=")
        record = ZipInfo("s-1.dist-info/RECORD")
        record.external_attr = (stat.S_IFREG | 0o600) << 16
        out.writestr(record,
                     f"{name},sha256={digest},7\ns-1.dist-info/RECORD,,\n")
        if spare:
            other = ZipInfo("unlisted.py")
            other.external_attr = (stat.S_IFREG | 0o600) << 16
            out.writestr(other, "extra")
    return ZipFile(buffer)


class OfflineRuntimeTests(unittest.TestCase):
    def test_intact(self):
        with archive() as package:
            self.assertEqual(dict(members(package))["module.py"], b"payload")

    def test_unsafe_archive(self):
        for spec in (dict(link=True), dict(name="../x"), dict(name="/tmp/name"),
                     dict(name="subdir/../../x"), dict(name="x.pth"), dict(name="x.pyc"),
                     dict(seed=b"payloac"), dict(seed=b""), dict(spare=True)):
            with self.subTest(spec=spec), archive(**spec) as package:
                with self.assertRaises(ValueError):
                    list(members(package))
