"""Private, file-only audit of a declared measured acquisition. No device signoff."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import platform
import re
import shutil
import sys
import textwrap
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

if __name__ == "__main__":
    for var in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ[var] = "1"

from lab import __version__, intake

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = "reference/research/intake/preflight.py"
ORIGINAL_DIGEST = "ab268a91008487f7e1eb00da9f85f93ad22e25477d4066c86fcadf89a6a12d47"
FORMAT = "isotherm-audit/1"
INPUTS = {"manifest": "acquisition.json", "scan": "scan.csv", "raw": "instrument.bin",
          "evidence": "calibration.bin", "settings": "settings.json"}
LIMITS = dict(manifest=32768, scan=16 << 20, raw=64 << 20, evidence=64 << 20, settings=32768)
OUTPUTS = {"finding.json": 8 << 20, "report.pdf": 2 << 20, "verification.log": 32768,
           "REPLAY.txt": 32768}
FIXED = {
    "contract": "offline-dc/1", "direction": "ascending", "axis_source": "calibrated_energy",
    "lever_arm_uev_per_V": None, "temperature_basis": "independent_electron_thermometry",
    "electron_mK": 8, "drive_uV_rms": 0, "amplitude_convention": "rms",
    "harmonic": 0, "phase_reference": "none_dc", "frequency_hz": 0,
    "correction": "normalization_only", "measurement": "settled_dc",
    "mask_count": 0, "sweep_rate_uev_s": 0,
}
IDS = ("lab_id", "project_id", "analyst_id", "cooldown_id", "calibration_id",
       "thermometer_id", "normalization_id", "run_id", "instrument_id", "device_id")
DATES = ("timestamp", "calibrated_at", "calibration_expires")
FIELDS = set(FIXED).union(IDS, DATES, {
    "stage_mK", "step_uev", "drift_abs", "time_constant_s", "gain", "sign", "divider",
    "manifest_sha256", "normalization_reason",
})
MISSING = [
    "Independent review of raw-to-normalized conversion, calibration, polarity and thermometer.",
    "Independent checks of lag, heating, bias dependence and spectral stability.",
    "Measured heat losses for both islands and a complete energy inventory.",
    "Independent load-current and power measurements, uncertainty review and human signoff.",
]
NEXT = "Verify thermometry, repeat both sweep directions under load and measure leakage and terminal current."


class Blocked(ValueError):
    """Only sanitized diagnostic strings may appear on the console."""
    def __init__(self, reason, action, lines=(), outcome="invalid"):
        super().__init__(reason)
        self.result = dict(outcome=outcome, processing="blocked", scientific_support="withheld",
                           reviewer_approval="none", reason=reason, next_test=action, lines=list(lines),
                           affected="listed CSV lines" if lines else "whole scan")


def require(condition, reason, action="Check the original acquisition and calibration records.", **kwargs):
    if not condition:
        raise Blocked(reason, action, **kwargs)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=True, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode() + b"\n"


def read(path: Path, limit: int):
    require(not path.is_symlink() and path.is_file(), "Expected a regular file without links.")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(0 < len(data) <= limit, "Empty or oversized file.", "Check file sizes in docs/MEASURED.md.")
    return data


def strict_json(data):
    try:
        obj = json.loads(data.decode("utf-8-sig"), object_pairs_hook=intake._unique,
                         parse_float=intake._number, parse_constant=intake._number)
    except (ValueError, intake.Stop, ArithmeticError, RecursionError):
        raise Blocked("Invalid JSON, repeated fields or imprecise numbers.",
                      "Supply unique keys and finite round-trip decimals.") from None
    require(isinstance(obj, dict), "Expected one metadata object.")
    return obj


def template(manifest_bytes):
    """Produce a deliberately incomplete worksheet. Never infer physical settings."""
    m = strict_json(manifest_bytes)
    values = {k: None for k in FIELDS}
    values.update(FIXED, manifest_sha256=digest(manifest_bytes))
    for k in ("run_id", "device_id", "instrument_id", "normalization_id"):
        values[k] = m.get(k)
    return dict(values, origins=dict.fromkeys(FIELDS), manifest_origins=dict.fromkeys(m))


def validate_settings(s, m, manifest_hash):
    require(set(s) == FIELDS | {"origins", "manifest_origins"}, "Missing or unknown acquisition settings.",
            "Generate a settings worksheet, then complete it from acquisition evidence.")
    require(s["manifest_sha256"] == manifest_hash, "Settings refer to a different manifest.")
    for k in ("run_id", "instrument_id", "device_id", "normalization_id"):
        require(s[k] == m[k], f"Acquisition identifier mismatch in {k}.")
    for k in IDS:
        require(isinstance(s[k], str) and intake.IDENTIFIER.fullmatch(s[k]), f"Invalid {k}.")
    for k, expected in FIXED.items():
        if k in ("temperature_basis", "electron_mK"):
            require(intake._fixed(s[k], expected), "Electron temperature is unresolved.",
                    "Obtain independent 8 mK electron thermometry at the scan.", outcome="inconclusive")
        else:
            require(intake._fixed(s[k], expected), f"Unsupported setting for {k}.",
                    "Use one settled, ascending zero-drive DC sweep with calibrated energy offsets.",
                    outcome="unsupported")
    for k in ("stage_mK", "step_uev", "gain", "divider"):
        require(intake._positive(s[k]), f"Expected positive {k}.")
    for k in ("drift_abs", "time_constant_s"):
        require(type(s[k]) in (int, float) and math.isfinite(s[k]) and s[k] >= 0, f"Invalid {k}.")
    require(s["drift_abs"] <= m["error_abs"], "Drift exceeds the declared total error.",
            "Repeat the sweep with a stable baseline or justify a revised error budget.")
    require(type(s["sign"]) is int and s["sign"] in (-1, 1), "Record signed detector polarity.")
    why = s["normalization_reason"]
    require(isinstance(why, str) and re.fullmatch(r"[ -~]{1,200}", why) and why.strip(),
            "Normalization needs a documented reason.")
    try:
        times = [datetime.strptime(s[k], "%Y-%m-%dT%H:%M:%SZ") for k in DATES]
        require(all(t.strftime("%Y-%m-%dT%H:%M:%SZ") == s[k] for k, t in zip(DATES, times)),
                "Use canonical UTC timestamps.")
    except (TypeError, ValueError):
        raise Blocked("Missing or invalid UTC timestamp.", "Use YYYY-MM-DDTHH:MM:SSZ.") from None
    require(times[1] <= times[0] < times[2], "Calibration expired or not yet valid at acquisition.",
            "Locate a calibration valid at the scan time or repeat the measurement.")
    for labels, keys in ((s["origins"], FIELDS), (s["manifest_origins"], set(m))):
        require(isinstance(labels, dict) and set(labels) == keys and
                all(x in ("measured", "inferred", "assumed") for x in labels.values()),
                "Each field requires an origin label.", "Label every field as measured, inferred or assumed.")
    for k in ("electron_mK", "stage_mK", "drive_uV_rms"):
        require(s["origins"][k] == "measured", f"Independent evidence required for {k}.",
                "Verify thermometry and applied drive separately.", outcome="inconclusive")
    require(s["manifest_origins"]["calibration_mK"] == "measured" and
            s["manifest_origins"]["drive_uV_rms"] == "measured",
            "Calibration temperature and drive cannot be assumed.",
            "Check the thermometer and drive record.", outcome="inconclusive")


def provenance():
    sources = [ORIGINAL, "pilot/__init__.py", "pilot/audit.py", "lab/__init__.py",
               "lab/intake.py", "lab/physics.py", "requirements.lock"]
    revision = {k: digest((ROOT / k).read_bytes()) for k in sources}
    require(revision[ORIGINAL] == ORIGINAL_DIGEST, "Frozen validator mismatch.",
            "Restore the independently verified original release.")
    return dict(workbench=__version__, source_sha256=digest(encode(revision)), files=revision,
                python=platform.python_version(), platform=platform.system(), machine=platform.machine(),
                packages={k: version(k) for k in ("numpy", "scipy", "reportlab")})


def assess(paths, fit=False, include=False):
    identity = provenance()
    from reference.research.intake import preflight as gate
    require(Path(gate.__file__).resolve() == (ROOT / ORIGINAL).resolve(), "Unexpected validator location.")
    payload = {k: read(paths[k], LIMITS[k]) for k in INPUTS}
    hashes = {k: digest(data) for k, data in payload.items()}
    m = strict_json(payload["manifest"])
    s = strict_json(payload["settings"])
    require(m.get("source") == "measured", "This command expects a declared measured manifest.",
            "Use the separate synthetic workbench for calibration fixtures.", outcome="unsupported")
    require(intake._fixed(m.get("drive_uV_rms"), 0) and m.get("drive_handling") == "zero_amplitude_limit",
            "Nonzero or unknown excitation cannot enter this solver.",
            "Obtain the zero-drive limit. Analyze complex harmonics separately.", outcome="unsupported")
    try:
        # The original gate reads the caller's paths. Match its digests to our in-memory
        # snapshot before parsing or exporting, including the opaque raw and calibration files.
        checked = gate.preflight(paths["manifest"], paths["scan"], raw=paths["raw"],
                                 evidence=paths["evidence"], replay=False)
    except gate.Rejected as exc:
        hits = [int(n) for n in re.findall(r"record (\d+)", str(exc), re.I)]
        action = {"hash_mismatch": "Restore the exact original files and their paired manifest.",
                  "thermal_slope": "Repeat the affected region at lower sweep rate and check drift.",
                  "order": "Acquire a single ascending sweep without duplicates. Do not sort.",
                  "coverage": "Measure both endpoints through at least +/-40 kBTc.",
                  "budget": "Reduce the error allowance through improved calibration or finer sampling."}
        raise Blocked(f"Original preflight rejected the input ({exc.code}).",
                      action.get(exc.code, "Review the original preflight contract and reacquire affected samples."),
                      hits) from None
    require(checked["manifest_sha256"] == hashes["manifest"] and checked["validator_sha256"] == ORIGINAL_DIGEST
            and all(m[k+"_sha256"] == hashes[k] for k in ("raw", "evidence", "scan")),
            "The input changed during preflight.")
    validate_settings(s, m, hashes["manifest"])
    try:
        samples = intake._read_samples(payload["scan"], {**m, "direction": "ascending",
            "step_uev": s["step_uev"]}, {"preview": []})
    except intake.Stop as exc:
        d = exc.details
        raise Blocked(d["reason"], d["next_test"], d["lines"]) from None

    model = None
    if fit:
        from lab.physics import analyze
        model = analyze(samples, m["error_abs"])
        if not include:
            for field in ("plot", "plot_lines", "influence"):
                model.pop(field, None)
    del checked["manifest"]
    finding = dict(format=FORMAT, processing="completed", reviewer_approval="none",
                   outcome="inconclusive", evidence_class="declared measured inputs, unverified",
                   inference_scope="Conditional model only. Device decision withheld.",
                   reason="Opaque evidence and thermometry require independent inspection. Heat loss is illustrative.",
                   affected_csv_lines=[2, len(samples)+1], next_test=NEXT, missing=MISSING,
                   source=identity, input_sha256=hashes, inputs_included=include, fit_requested=fit,
                   acquisition=dict(direction=s["direction"], step_uev=s["step_uev"], row_count=len(samples),
                                    error_abs=m["error_abs"], drive_uV_rms=0, electron_mK=8,
                                    channels=m["channels"], units=intake.UNITS,
                                    raw_to_scan="Declared normalization only. Unverified.",
                                    ordered_f64le_sha256=digest(memoryview(samples))),
                   preflight=checked, conditional_model=model)
    return finding, payload


def make_pdf(f):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.colors import HexColor
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(612, 792), invariant=True)
    c.setTitle("Isotherm | Private off-line audit")
    c.setFillColor(HexColor("#123337"))
    c.rect(0, 657, 612, 135, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(40, 749, "ISOTHERM    /    PRIVATE ACQUISITION AUDIT                                    DC  01")
    c.setFont("Helvetica-Bold", 24)
    c.drawString(40, 709, "Device decision withheld")
    c.setFont("Helvetica", 11)
    c.drawString(40, 681, "Declared measured inputs   /   Evidence unverified   /   Independent review pending")
    y = 625

    def write(message, heading=False, mono=False):
        nonlocal y
        c.setFillColor(HexColor("#086358" if heading else "#193139"))
        c.setFont("Helvetica-Bold" if heading else "Courier" if mono else "Helvetica",
                  12 if heading else 9 if mono else 10.5)
        for line in textwrap.wrap(message, 89 if mono else 92):
            c.drawString(40, y, line)
            y -= 15
        y -= 5

    a = f["acquisition"]
    write("01   /   Eligibility", True)
    write(f'{a["row_count"]:,} ascending samples   |   DC limit   |   8 mK calibration   |   16 and 32 mK reservoirs')
    write(f'Uniform absolute error {a["error_abs"]:.6g}   |   Sample plus interpolation allowance '
          f'{f["preflight"]["input_error_budget"]:.6g}')
    write("CSV, instrument and calibration digests agree. The raw conversion and the physical contents of the evidence files have not been independently verified.")
    write("02   /   Conditional transport calculation", True)
    m = f["conditional_model"]
    if m:
        write("Model status   " + m["outcome"] + ". " + m["reason"])
        if m["power_aw"] is not None:
            write(f'Modeled power {m["power_aw"]:.6g} aW   |   Relative margin {m["gain_pct"]:+.4f}%   |   '
                  f'Maximum residual {m["residual"]:.2e}')
        write("One external mode, normalized bias 1.28 and two floating contacts with illustrative heat loss. Sensitivities are conditional. No guaranteed interval or global uniqueness claim.")
    else:
        write("Intake only. The nonlinear solver was not requested.")
    if m and m.get("sensitivity_pct"):
        lo, hi = m["sensitivity_pct"]
        write(f"Relative margins across the listed refits    {lo:+.4f}% to {hi:+.4f}%")
    write("03   /   Evidence needed before any device decision", True)
    for line in MISSING:
        write("-   " + line)
    write(NEXT)
    write("04   /   Exact input and source identifiers", True)
    write("CSV     " + f["input_sha256"]["scan"], mono=True)
    write("Raw     " + f["input_sha256"]["raw"], mono=True)
    write("Cal     " + f["input_sha256"]["evidence"], mono=True)
    write("Source  " + f["source"]["source_sha256"], mono=True)
    write("See finding.json for all file hashes. Use REPLAY.txt from a trusted matching installation.")
    c.setFont("Helvetica", 9)
    c.drawString(40, 32, "PRIVATE    /    No hardware approval, measured power claim or certification")
    c.save()
    return buf.getvalue()


def verify(folder, pin=None):
    require(folder.is_dir() and not folder.is_symlink(), "Expected a private audit directory.")
    record = read(folder / "manifest.json", 32768)
    if pin is not None:
        require(pin == digest(record), "Manifest does not match the trusted digest.")
    index = strict_json(record)
    require(set(index) == {"format", "files", "inputs_included"} and index["format"] == FORMAT
            and type(index["inputs_included"]) is bool and isinstance(index["files"], dict),
            "Unknown evidence manifest.")
    limits = OUTPUTS.copy()
    if index["inputs_included"]:
        limits.update({v: LIMITS[k] for k, v in INPUTS.items()})
    require(set(index["files"]) == set(limits) and
            {p.name for p in folder.iterdir()} == set(limits) | {"manifest.json"},
            "Unexpected or missing evidence files.")
    for name, limit in limits.items():
        data = read(folder / name, limit)
        require(digest(data) == index["files"][name], "Changed evidence file.",
                "Recover the original evidence bundle and verify a separate manifest digest.")
        if name == "finding.json":
            finding = strict_json(data)
    require(finding.get("format") == FORMAT and finding.get("inputs_included") is index["inputs_included"]
            and type(finding.get("fit_requested")) is bool, "Finding schema mismatch.")
    if index["inputs_included"]:
        require(finding.get("input_sha256") == {k: index["files"][v] for k, v in INPUTS.items()},
                "Finding refers to different inputs.")
    return digest(record), finding


def export(folder, paths, fit=False, include=False):
    require(not folder.exists() and not folder.is_symlink(), "Destination already exists.",
            "Choose a new directory. Existing evidence cannot be overwritten.")
    f, payload = assess(paths, fit, include)
    suffix = "" if include else " --manifest ACQUISITION --settings SETTINGS --scan CSV --raw RAW --evidence EVIDENCE"
    instructions = (
        "Use a separately trusted workbench installation. Never run code from an export.\n"
        "Replace BUNDLE with this directory and HASH with the separately retained SHA-256 of manifest.json.\n"
        "python -m pilot.audit verify BUNDLE --pin HASH\n"
        f"python -m pilot.audit replay BUNDLE --pin HASH{suffix}\n"
        "When inputs are omitted, supply the five original local files. A digest alone cannot prove authenticity.\n"
        "This audit is single-user and unsigned. Review the raw conversion and all physical assumptions.\n")
    files = {"finding.json": encode(f), "report.pdf": make_pdf(f), "REPLAY.txt": instructions.encode(),
             "verification.log": (
                 f"UTC {datetime.now(timezone.utc).isoformat()}\n"
                 "PASS original preflight and raw, evidence, scan and acquisition digest checks\n"
                 "PASS sidecar binding, timestamp, zero excitation, direction, spacing and origins\n"
                 f"Source revision {f['source']['source_sha256']}\n"
                 "No independent verification of physical evidence or device support.\n").encode()}
    if include:
        files.update({v: payload[k] for k, v in INPUTS.items()})
    record = encode(dict(format=FORMAT, files={k: digest(v) for k, v in files.items()}, inputs_included=include))
    folder.mkdir(mode=0o700)
    try:
        for name, data in {**files, "manifest.json": record}.items():
            with (folder / name).open("xb") as out:
                os.chmod(folder / name, 0o600)
                out.write(data)
        pin, _ = verify(folder, digest(record))
        return pin, f
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def replay(folder, pin=None, paths=None):
    sha, original = verify(folder, pin)
    if original["inputs_included"]:
        require(not paths, "Use only the included input set for this bundle.")
        paths = {k: folder / v for k, v in INPUTS.items()}
    else:
        require(paths and set(paths) == set(INPUTS), "The restricted export omits acquisition files.",
                "Provide the original manifest, settings, scan, raw and evidence files.")
    require(provenance() == original.get("source"), "Source or environment differs from the audit.",
            "Install the matching trusted release and pinned runtime.")
    fresh, _ = assess(paths, original["fit_requested"], original["inputs_included"])
    require(encode(original) == encode(fresh), "Exact replay diverged.",
            "Compare input digests, CPU, numerical runtime and all model outputs. Do not sign off.")
    return sha, fresh


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("template", allow_abbrev=False).add_argument("--manifest", type=Path, required=True)
    new = sub.add_parser("assess", allow_abbrev=False)
    new.add_argument("--out", required=True, type=Path)
    new.add_argument("--fit", action="store_true", help="Run conditional transport model after validation.")
    new.add_argument("--include-inputs", action="store_true", help="Authorize copying all five private inputs.")
    verify_cmd = sub.add_parser("verify", allow_abbrev=False)
    replay_cmd = sub.add_parser("replay", allow_abbrev=False)
    for cmd in (verify_cmd, replay_cmd):
        cmd.add_argument("folder", type=Path)
        cmd.add_argument("--pin", help="Expected SHA-256 of manifest.json from a trusted channel.")
    for k in INPUTS:
        new.add_argument("--" + k, type=Path, required=True)
        replay_cmd.add_argument("--" + k, type=Path)
    args = p.parse_args(argv)
    try:
        if args.command == "template":
            print(json.dumps(template(read(args.manifest, LIMITS["manifest"])), indent=2, sort_keys=True))
            return 0
        paths = {k: getattr(args, k) for k in INPUTS if getattr(args, k, None)}
        if args.command == "assess":
            pin, f = export(args.out, paths, args.fit, args.include_inputs)
        elif args.command == "verify":
            pin, f = verify(args.folder, args.pin)
        else:
            pin, f = replay(args.folder, args.pin, paths)
        print(json.dumps(dict(command=args.command, status="completed", manifest_sha256=pin,
                              pinned=bool(getattr(args, "pin", None)), device_decision="withheld",
                              reviewer_approval="none", inputs_included=f["inputs_included"])))
        return 0
    except Blocked as exc:
        print(json.dumps(exc.result))
    except (OSError, ValueError, TypeError, ArithmeticError, RecursionError, RuntimeError,
            csv.Error, ImportError, KeyError):
        print(json.dumps(Blocked("Unable to validate, compute or export.",
                                 "Check local permissions, exact file formats and the pinned runtime.").result))
    return 2


if __name__ == "__main__":
    sys.exit(main())
