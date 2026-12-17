"""Strict, offline synthetic intake. Adapted from the archived intake/preflight.py.

This is an eligibility test. It never calls a solver or trusts a supplied path.
All line references identify physical lines in the *original* CSV, header included.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
from datetime import datetime
from decimal import Decimal
from typing import Any

import numpy as np

CONTRACT = "thermal-scan/2"
UEV = 1e6 * .016 * 1.380649e-23 / 1.602176634e-19
THETA = .5
MAX_ROWS = 1_000_000
MAX_BYTES = 96 * 1024 * 1024
MAX_METADATA = 32 * 1024
HEADER = b"offset_uev,t_norm,r_norm"
UNITS = {"offset_uev": "ueV", "t_norm": "e^2/h", "r_norm": "e^2/h"}
DECIMAL = re.compile(rb"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
FIXED = {
    "contract": CONTRACT, "source": "synthetic", "representation": "normalized_conductance",
    "conductance_unit": "e^2/h", "offset_unit": "ueV",
    "axis": "chemical_potential_minus_2v_kBTcold", "axis_calibrated": True,
    "channels": "t_CB_to_HA,r_HA_to_CB", "modes_per_lead": 1,
    "calibration_mK": 8, "electron_mK": 8, "cold_mK": 16, "hot_mK": 32,
    "bias_kBTcold": 1.28, "fixed_filter_under_load": True, "thermal_kernel_only": True,
    "error_type": "uniform_absolute_including_systematics",
    "mask_count": 0, "drift_abs": 0, "gain": 1, "sign": 1,
    "harmonic": 0, "phase_reference": "none_dc", "frequency_hz": 0,
    "time_constant_s": 0, "drive_uV_rms": 0, "amplitude_convention": "rms",
    "drive_handling": "zero_amplitude_limit", "divider": 1,
    "lever_arm_uev_per_V": None, "axis_source": "calibrated_energy",
    "sweep_rate_uev_s": 0,
}
IDS = ("run_id", "device_id", "cooldown_id", "instrument_id", "calibration_id", "normalization_id")
DATES = ("timestamp", "calibrated_at", "calibration_expires")
REQUIRED = set(FIXED).union(IDS, DATES, {
    "row_count", "scan_sha256", "error_abs", "stage_mK", "temperature_basis",
    "direction", "correction", "origins", "step_uev",
})


class Stop(Exception):
    def __init__(self, code: str, reason: str, next_test: str, *lines: int, outcome="invalid"):
        super().__init__(reason)
        self.details = dict(code=code, outcome=outcome, reason=reason,
                            next_test=next_test, lines=list(lines))


def _digest(data) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise Stop("duplicate_field", "The JSON repeats a field.",
                   "Provide a single unambiguous value per field.")
    return obj


def _number(token: str) -> float:
    # Reject nonfinite values, underflow and extra precision silently rounded to zero drive.
    if len(token) > 64:
        raise ValueError
    val = float(token)
    if not math.isfinite(val) or Decimal(str(val)) != Decimal(token):
        raise ValueError
    return val


def _fixed(value, expected):
    if isinstance(expected, bool) or expected is None:
        return value is expected
    if type(expected) in (int, float):
        return type(value) in (int, float) and value == expected
    return value == expected


def _positive(val):
    return type(val) in (int, float) and math.isfinite(val) and val > 0


def _manifest(data: bytes) -> dict:
    if not 0 < len(data) <= MAX_METADATA:
        raise Stop("metadata_size", "Missing or oversized metadata.", "Supply one JSON manifest up to 32 KiB.")
    try:
        d = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique,
                       parse_float=_number, parse_constant=_number)
    except (ValueError, RecursionError, OverflowError):
        raise Stop("json", "Malformed JSON or unsupported precision.",
                   "Export a UTF-8 JSON object with finite, round-trip decimal numbers.") from None
    if not isinstance(d, dict):
        raise Stop("manifest", "Expected a JSON object.", "Use the current fixture as a schema example.")
    if d.get("source") == "measured":
        raise Stop("measured", "Real acquisitions are outside this synthetic-only release.",
                   "Keep measured files in the approved lab archive pending independent calibration review.",
                   outcome="unsupported")
    if REQUIRED - set(d):
        missing = ", ".join(sorted(REQUIRED - set(d)))
        raise Stop("fields", f"Required metadata missing • {missing}.",
                   "Recover the missing fields from acquisition records and export a complete manifest.")
    if set(d) - REQUIRED:
        raise Stop("fields", "Unexpected metadata fields.", "Use the thermal-scan/2 schema exactly.")
    for key, expected in FIXED.items():
        if _fixed(d[key], expected):
            continue
        if key in {"drive_uV_rms", "drive_handling", "harmonic", "phase_reference",
                   "frequency_hz", "time_constant_s", "amplitude_convention", "divider"}:
            raise Stop("drive", f"{key} conflicts with the zero-drive DC profile.",
                       "Obtain the zero-amplitude limit. Use signed, phase-referenced harmonics separately.",
                       outcome="unsupported")
        if key in {"axis", "axis_calibrated", "axis_source", "offset_unit", "lever_arm_uev_per_V"}:
            raise Stop("axis", f"{key} conflicts with the calibrated energy axis.",
                       "Calibrate the lever arm and Fermi crossing separately. Supply energy offsets in ueV.",
                       outcome="unsupported")
        raise Stop("profile", f"{key} conflicts with the fixed synthetic profile.",
                   f"Verify the acquisition record. This model requires {key} = {json.dumps(expected)}.",
                   outcome="unsupported")
    for key in IDS:
        if not isinstance(d[key], str) or not IDENTIFIER.fullmatch(d[key]):
            raise Stop("identifier", f"Missing or invalid {key}.", "Use the recorded pseudonymous identifier.")
    try:
        times = [datetime.strptime(d[k], "%Y-%m-%dT%H:%M:%SZ") for k in DATES]
        if any(t.strftime("%Y-%m-%dT%H:%M:%SZ") != d[k] for t, k in zip(times, DATES)):
            raise ValueError
    except (ValueError, TypeError):
        raise Stop("time", "Missing or malformed UTC timestamp.",
                   "Use YYYY-MM-DDTHH:MM:SSZ for the scan and both calibration endpoints.") from None
    if not times[1] <= times[0] < times[2]:
        raise Stop("stale", "Calibration was invalid at acquisition.",
                   "Retrieve the valid calibration or recalibrate and repeat the scan.")
    if type(d["row_count"]) is not int or not 2 <= d["row_count"] <= MAX_ROWS:
        raise Stop("row_count", "Invalid row count.", "Declare 2 to 1,000,000 data rows excluding the header.")
    if not isinstance(d["scan_sha256"], str) or not re.fullmatch("[a-f0-9]{64}", d["scan_sha256"]):
        raise Stop("hash_format", "Missing or malformed CSV digest.",
                   "Verify the archived file and use its lowercase SHA-256 digest.")
    if not _positive(d["error_abs"]) or d["error_abs"] >= 1:
        raise Stop("error_abs", "Invalid uniform absolute error.",
                   "Provide a positive bound below one including systematic errors.")
    if not _positive(d["step_uev"]) or not _positive(d["stage_mK"]):
        raise Stop("scale", "Invalid stage temperature or grid step.",
                   "Record positive stage temperature in mK and energy step in ueV.")
    if d["temperature_basis"] not in ("known_simulation", "unverified"):
        raise Stop("temperature", "Unknown source for electron temperature.",
                   "Document the independent temperature setting or mark it unverified.")
    if d["direction"] not in ("ascending", "descending"):
        raise Stop("direction", "Undeclared scan order.", "Record one sweep direction per acquisition.")
    c = d["correction"]
    if d["direction"] == "ascending":
        if c is not None:
            raise Stop("correction", "Unexpected correction for an ascending scan.",
                       "Use a separately versioned conversion with evidence before import.",
                       outcome="unsupported")
    elif not (isinstance(c, dict) and set(c) == {"operation", "reason"} and
              c["operation"] == "reverse" and isinstance(c["reason"], str) and
              re.fullmatch(r"[ -~]{1,200}", c["reason"]) and c["reason"].strip()):
        raise Stop("correction", "Descending acquisition needs explicit reversal and a reason.",
                   "Declare correction.operation as reverse and include correction.reason.")
    # Synthetic acquisitions cannot be represented as measured evidence.
    origins = d["origins"]
    if not (isinstance(origins, dict) and set(origins) == REQUIRED - {"origins"} and
            all(x in ("assumed", "inferred") for x in origins.values()) and
            all(origins[k] == "assumed" for k in ("calibration_mK", "electron_mK"))):
        raise Stop("origin", "Every field needs a valid synthetic provenance label.",
                   "Label each value assumed or inferred. Temperature is a scenario assumption.")
    return d


def _read_samples(raw: bytes, d: dict, status: dict) -> np.ndarray:
    stream = io.BytesIO(raw)
    header = stream.readline(256).removesuffix(b"\n").removesuffix(b"\r").removeprefix(b"\xef\xbb\xbf")
    if header != HEADER:
        raise Stop("header", "Columns or units do not match the reference model.",
                   "Export the exact header offset_uev,t_norm,r_norm with no column remapping.", 1)
    n = d["row_count"]
    samples = np.empty((n, 3), dtype="<f8")
    e = d["error_abs"]
    descending = d["direction"] == "descending"
    step = d["step_uev"]
    previous = None
    for line in range(2, n + 2):
        row = stream.readline(200)
        if not row:
            raise Stop("row_count", "The CSV ended before the declared row count.",
                       "Recover the full sweep without dropping samples.", line)
        fields = row.removesuffix(b"\n").removesuffix(b"\r").split(b",")
        if len(fields) != 3 or any(len(v) > 64 or not DECIMAL.fullmatch(v) for v in fields):
            raise Stop("row", "Malformed, missing or nonnumeric sample.",
                       "Re-export three finite unquoted decimal values per row. No masks or gaps.", line)
        values = tuple(map(float, fields))
        for token, value in zip(fields, values):
            if not math.isfinite(value) or (value == 0 and re.search(rb"[1-9]", token.lower().split(b"e")[0])):
                raise Stop("finite", "A numeric sample overflows or underflows float64.",
                           "Verify scaling and export finite, representable decimal values.", line)
        u, t, r = values
        if not (-e <= t <= 1 + e and -e <= r <= 1 + e):
            raise Stop("range", "Transmission outside the declared one-mode allowance.",
                       "Recheck gain, offset and mode count. Do not clip the channel.", line)
        if previous is not None:
            gap = previous - u if descending else u - previous
            if gap <= 0:
                raise Stop("order", "Duplicate offset or reversal within a sweep.",
                           "Recover the original monotone sweep or reacquire it. Do not sort.", line - 1, line)
            if not math.isclose(gap, step, rel_tol=1e-7, abs_tol=1e-10):
                raise Stop("gap", "An energy increment differs from the declared uniform step.",
                           "Recover the original rows or repeat on a uniform grid. Do not fill gaps.",
                           line - 1, line)
        previous = u
        samples[line - 2] = values
        if line <= 6:
            status["preview"].append(list(values))
        status["rows"] = line - 1
    if stream.read(1):
        raise Stop("row_count", "Extra content after the declared final sample.",
                   "Verify the sample count and remove unrelated records in a documented export.", n + 2)
    if descending:
        samples = samples[::-1].copy()
    return samples


def _compatible(a: np.ndarray, d: dict, status: dict) -> None:
    n = len(a)
    reverse = d["direction"] == "descending"

    def line(i):
        return n + 1 - i if reverse else i + 2

    x = a[:, 0] / UEV
    if x[0] > -40 + 1e-9 or x[-1] < 40 - 1e-9:
        raise Stop("coverage", "Insufficient coverage around the Fermi crossing.",
                   "Extend the scan through both -40 and +40 kBT_c (about ±55.151 ueV).", 2, n + 1)
    e = d["error_abs"]
    gaps = np.diff(x)
    j = int(np.argmax(gaps))
    step = float(gaps[j])
    status["step_max_kBTcold"] = step
    if step > 1:
        raise Stop("spacing", "Spacing exceeds one thermal unit.",
                   "Repeat on a finer grid.", line(j), line(j + 1))
    budget = e + step**2 / (24 * math.sqrt(3) * THETA**2)
    status["input_error_budget"] = budget
    if budget > .001:
        raise Stop("budget", "Sample plus interpolation allowance exceeds 0.001.",
                   "Use a finer energy grid or reduce the independently justified error budget.",
                   line(j), line(j + 1), outcome="inconclusive")
    # Necessary thermal slope gate from reference/research/intake/preflight.py.
    # Propagate the full reachable interval, including cumulative drift.
    factors = np.exp(gaps / THETA)
    for col, name in [(1, "t_norm"), (2, "r_norm")]:
        lo, hi = 0., 1.
        for i, value in enumerate(a[:, col]):
            if i:
                factor = float(factors[i - 1])
                lo = lo / (lo + (1 - lo) * factor)
                hi = hi * factor / (1 - hi + hi * factor)
            v = float(value)
            lo, hi = max(lo, v - e - 1e-14), min(hi, v + e + 1e-14)
            if lo > hi:
                status["local_samples"] = [
                    {"line": line(k), "values": a[k].tolist()}
                    for k in range(max(0, i - 2), min(n, i + 3))
                ]
                raise Stop("thermal_slope", f"{name} violates the thermal slope limit at CSV line {line(i)}.",
                           "Repeat the affected region in both directions at lower sweep rate. Check drift and gain.",
                           line(i))


def inspect_scan(raw: bytes, metadata: bytes) -> tuple[dict[str, Any], np.ndarray | None]:
    """Return JSON-safe diagnostics and, only when eligible, ordered uev,t,r float64 rows."""
    status = dict(outcome="invalid", code="input", reason="Invalid input.", lines=[],
                  next_test="Supply CSV and JSON bytes.", rows=0, preview=[], metadata={},
                  error_abs=None, transform={}, units=UNITS.copy(), contract=CONTRACT,
                  affected="whole scan", evidence_class="synthetic-only profile",
                  inference_scope="Conditional simulation eligibility only")
    try:
        if not isinstance(raw, bytes) or not isinstance(metadata, bytes):
            return status, None
        if not 0 < len(raw) <= MAX_BYTES:
            raise Stop("size", "Missing or oversized CSV.", "Provide a single sweep up to 96 MiB.")
        status.update(raw_sha256=_digest(raw), metadata_sha256=_digest(metadata))
        d = _manifest(metadata)
        status.update(metadata=d, error_abs=d["error_abs"])
        if status["raw_sha256"] != d["scan_sha256"]:
            raise Stop("hash_mismatch", "The CSV no longer matches its manifest.",
                       "Recover the original matched pair. Record any correction as a new version.")
        samples = _read_samples(raw, d, status)
        c = d["correction"] or {"operation": "identity", "reason": "Acquired in increasing order."}
        status["transform"] = {
            **c, "version": "row-order/1", "input_sha256": status["raw_sha256"],
            "output_sha256": _digest(memoryview(samples)), "encoding": "float64-le, C-order, Nx3",
            "source_csv_line": "N+1-i" if d["direction"] == "descending" else "i+2",
            "index": "i is the zero-based output row, N is the number of samples",
        }
        _compatible(samples, d, status)
        if d["temperature_basis"] == "unverified":
            raise Stop("temperature_ambiguity", "The scan cannot separate intrinsic width and electron temperature.",
                       "Verify the 8 mK electron temperature independently and repeat at a second calibrated temperature.",
                       outcome="inconclusive")
        status.update(outcome="ready", affected="none", code="eligible", reason="Necessary thermal and metadata checks passed.",
                      next_test="Run conditional replay. Verify leakage and loaded spectral stability independently.")
        samples.flags.writeable = False
        return status, samples
    except Stop as exc:
        status.update(exc.details)
        if status["lines"]:
            status["affected"] = "CSV lines as listed"
    except (ArithmeticError, TypeError, ValueError, RecursionError):
        status.update(code="malformed", reason="Malformed input or unsupported numeric precision.",
                      next_test="Check finite decimal values, UTC dates and the exact JSON schema.")
    return status, None
