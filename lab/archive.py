"""Stage only recognized files from a local Isotherm ZIP for independent replay."""
import os
from pathlib import Path
import stat
import struct
import tempfile
import zipfile
import zlib

from .core import Integrity, source_files
from .evidence import verify
from .intake import MAX_BYTES, MAX_METADATA, MAX_ROWS

MIB = 1024 * 1024
MAX_TOTAL = 160 * MIB
MAX_MEMBERS = 256
FOOTER = struct.Struct("<4s4H2IH")


def _check_directory(stream):
    """Bound central directory allocation. The writer emits classic single-volume ZIPs."""
    length = os.fstat(stream.fileno()).st_size
    if not FOOTER.size <= length <= MAX_TOTAL + MIB:
        raise Integrity("Evidence ZIP outside size limits")
    stream.seek(-FOOTER.size, os.SEEK_END)
    mark, disk, start, on_disk, count, size, offset, comment = FOOTER.unpack(stream.read(FOOTER.size))
    if (mark != b"PK\x05\x06" or disk or start or comment or count != on_disk
            or not 1 <= count <= MAX_MEMBERS or size > 128 * 1024
            or size + offset + FOOTER.size != length):
        raise Integrity("Expected an unmodified single-volume Isotherm ZIP")
    stream.seek(0)
    return count


def _stage(archive, destination, count):
    # Only installed source names and explicitly known data files can be created.
    # verify checks the signed manifest and the exact model-specific subset.
    allowed = {"source/" + name: path.stat().st_size for name, path in source_files()}
    allowed.update({"manifest.json": MIB, "manifest.sig": 64, "requirements.lock": MIB,
                    "verification.log": 4096, "README.txt": 65536, "run.json": 65536,
                    "scan.csv": MAX_BYTES, "metadata.json": MAX_METADATA,
                    "transformed.f64": 24 * MAX_ROWS, "transform.json": MIB,
                    "report.pdf": 16 * MIB, "reviews.json": 16 * MIB, "result.json": 16 * MIB,
                    "roots.json": MIB, "revealed.json": 16 * MIB})
    total = 0
    entries = archive.infolist()
    if len(entries) != count:
        raise Integrity("Inconsistent archive member count")
    for entry in entries:
        name = entry.filename
        limit = allowed.pop(name, None)
        if (limit is None or entry.orig_filename != name or entry.is_dir()
                or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)
                or entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise Integrity("Unexpected, repeated or unsafe evidence file")
        total += entry.file_size
        if entry.file_size > limit or total > MAX_TOTAL:
            raise Integrity("Expanded evidence exceeds limits")
    for entry in entries:
        target = destination / entry.filename
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        remaining = entry.file_size
        with archive.open(entry) as src, target.open("xb") as out:
            while chunk := src.read(min(remaining + 1, MIB)):
                remaining -= len(chunk)
                if remaining < 0:
                    raise Integrity("Expanded member too large")
                out.write(chunk)
        if remaining:
            raise Integrity("Incomplete evidence file")


def verify_export(path: Path, fingerprint=None):
    """Check an existing evidence directory or an original ZIP from the workbench."""
    if path.is_symlink():
        raise Integrity("Choose a regular evidence ZIP or directory")
    if path.is_dir():
        return verify(path, fingerprint)
    if not path.is_file():
        raise Integrity("No evidence file or directory at that location")
    with tempfile.TemporaryDirectory(prefix="isotherm-verify-") as scratch:
        destination = Path(scratch)
        try:
            with path.open("rb") as stream:
                count = _check_directory(stream)
                with zipfile.ZipFile(stream) as archive:
                    _stage(archive, destination, count)
        except Integrity:
            raise
        except (zipfile.BadZipFile, OSError, EOFError, zlib.error, struct.error,
                RuntimeError, ValueError, OverflowError) as exc:
            raise Integrity("Invalid or unreadable evidence ZIP") from exc
        return verify(destination, fingerprint)
