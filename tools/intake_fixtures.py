"""Rebuild only the five named synthetic example pairs using frozen reference files."""
from pathlib import Path
import hashlib
import io
import json
import sys

import numpy as np

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from lab.intake import FIXED, UEV


def manifest(stem: str, raw: bytes, n: int = 1601) -> dict:
    d = dict(FIXED, run_id=stem, device_id="simulated-router", cooldown_id="synthetic-01",
             instrument_id="simulated-dc", calibration_id="simulated-energy-01",
             normalization_id="normalized-v1", timestamp="2026-12-01T10:00:00Z",
             calibrated_at="2026-12-01T09:00:00Z", calibration_expires="2026-12-02T09:00:00Z",
             row_count=n, error_abs=.0005, stage_mK=8, direction="ascending",
             correction=None, scan_sha256=hashlib.sha256(raw).hexdigest(),
             temperature_basis="unverified" if stem == "ambiguous" else "known_simulation",
             step_uev=80 * UEV / (n-1))
    d["origins"] = {k: "inferred" if k in ("scan_sha256", "row_count", "step_uev") else "assumed"
                    for k in d}
    return d


def rebuild():
    folder = BASE / "fixtures"
    ref = BASE / "reference" / "research" / "intake" / "fixtures"
    clean = (ref / "synthetic.csv").read_bytes()
    examples = dict(clean=clean, deceptive=(ref / "corrupted.csv").read_bytes(), ambiguous=clean)
    sys.path.insert(0, str(BASE / "reference" / "engineering"))
    from replay import synthetic
    x = np.linspace(-40, 40, 1601)
    for name, a, b in [("asymmetric-a", .5, 1.1), ("asymmetric-b", 1.1, .5)]:
        buf = io.BytesIO()
        np.savetxt(buf, np.column_stack([x*UEV, synthetic(x, a, b)]), delimiter=",",
                   header="offset_uev,t_norm,r_norm", comments="", fmt="%.17g")
        examples[name] = buf.getvalue()

    for name, raw in examples.items():
        (folder / (name + ".csv")).write_bytes(raw)
        (folder / (name + ".json")).write_bytes(
            (json.dumps(manifest(name, raw), indent=2, sort_keys=True, allow_nan=False) + "\n").encode())


if __name__ == "__main__":
    rebuild()
