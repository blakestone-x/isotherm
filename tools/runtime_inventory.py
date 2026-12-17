"""Check regular files and hashes against the RECORD inventory in a prebuilt runtime."""
import base64
import csv
import hashlib
import io
import stat


def members(archive):
    files, total = {}, 0
    for info in archive.infolist():
        name = info.filename
        total += info.file_size
        if (not stat.S_ISREG(info.external_attr >> 16)
                or name in files or not name or "\\" in name
                or any(x in {"", ".", ".."} for x in name.split("/"))
                or name.endswith((".pth", ".pyc")) or "/__pycache__/" in name
                or len(files) >= 10_000 or total > 500 * 1024 * 1024):
            raise ValueError(f"Unsafe runtime member {name!r}")
        files[name] = info
    expected = {}
    for name in files:
        if not name.endswith(".dist-info/RECORD"):
            continue
        for path, digest, size in csv.reader(io.StringIO(archive.read(name).decode("utf-8"))):
            if path in expected or path not in files:
                raise ValueError("Duplicate or missing RECORD file")
            if path == name and digest == size == "":
                expected[path] = None
            elif digest.startswith("sha256=") and int(size) == files[path].file_size:
                expected[path] = digest.removeprefix("sha256=")
            else:
                raise ValueError(f"Missing digest or wrong size for {path}")
    if not expected or expected.keys() != files.keys():
        raise ValueError("Runtime inventory disagrees with contents")
    for name, digest in expected.items():
        data = archive.read(name)
        if digest and base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=") != digest:
            raise ValueError(f"Runtime checksum mismatch for {name}")
        yield name, data
