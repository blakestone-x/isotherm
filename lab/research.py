"""Separate, opt-in synthetic observation models for the private workbench.

Only named shipped fixtures are accepted. No customer code or user-selected path
is read. This module never returns a corrected scan to the thermal solver.
"""
from decimal import Context, Decimal as D, ROUND_FLOOR, ROUND_CEILING, localcontext
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from scipy.integrate import quad_vec
from scipy.special import expit


ROOT = Path(__file__).resolve().parents[1]
CASES = ("voltage-002", "voltage-003", "equal-scan", "harmonic", "flat", "conflict", "cycles", "controls")
HARMONICS = {"harmonic": "nominal", "flat": "flat", "conflict": "varying"}
REFERENCE = D("0.316346711370206")
POLICY = "research/1"
PHASE = {"signed": True, "reference": "cosine", "phase_deg": [0, 0, 0, 0],
         "quantity": "in_phase", "orders": [1, 2, 3, 4], "amplitude": "peak"}


def _source_hashes(paths):
    names = ["lab/research.py"] + ["reference/" + p for p in paths]
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}


def _float_outward(x, upper):
    f = float(x)
    if not math.isfinite(f):
        raise ArithmeticError("Nonfinite endpoint")
    if (upper and D.from_float(f) < x) or (not upper and D.from_float(f) > x):
        return math.nextafter(f, math.inf if upper else -math.inf)
    return f


def _bounds(data, rho):
    """Directed bounds on the printed Decimal inputs for one four-port example.

    V, rho and benchmark coefficient are fixed. The entire routing correction
    is nonnegative, so only its upper bound is needed for both endpoints.
    """
    def endpoints(port, key):
        a, b = data[port][key]
        if not (a.is_finite() and b.is_finite() and a <= b and (key != "T" or a > 0)):
            raise ValueError("Need ordered finite endpoints and positive temperatures")
        return a, b

    v = data["V"]
    if not (rho.is_finite() and 0 <= rho <= 2 and v.is_finite() and v > 0):
        raise ValueError("Unsupported group error or bias")
    a, b = (endpoints(port, "mu") for port in ("A", "B"))
    temps = [D(1), D(2), *endpoints("A", "T"), *endpoints("B", "T")]
    potentials = [D(0), v, *a, *b]
    with localcontext(Context(prec=60, rounding=ROUND_CEILING)):
        # Decimal.ln rounds to nearest even independently of context. Enlarge
        # by one representable step before the directed products and sums.
        ln2_hi = D(2).ln().next_plus()
        area_hi = max(potentials) - min(potentials) + 2 * ln2_hi * (max(temps) - min(temps))
        correction_hi = rho * area_hi
        hi = v * (a[1] - b[0] - v + correction_hi)
        gain_hi = 100 * (hi / REFERENCE - 1)
    with localcontext(Context(prec=60, rounding=ROUND_FLOOR)):
        lo = v * (a[0] - b[1] - v - correction_hi)
        gain_lo = 100 * (lo / REFERENCE - 1)
    return (lo, hi), (gain_lo, gain_hi), area_hi


def _voltage(case):
    path = "landscape/example.json"
    inputs = (ROOT / "reference" / path).read_bytes()
    if hashlib.sha256(inputs).hexdigest() != "1bed38f8d7b8b5a8cd8b32dbf91a879213b73e5ae81f376b0fee0811637a4ee8":
        raise ValueError("The voltage experiment accepts only its frozen example")
    d = json.loads(inputs, parse_float=D, parse_int=D)
    rho = D("0.002" if case == "voltage-002" else "0.003")
    power, gain, area = _bounds(d, rho)
    crossing = gain[0] <= 0 <= gain[1]
    low, high = _float_outward(gain[0], False), _float_outward(gain[1], True)
    summary = "Both signs remain possible." if crossing else (
        "The entire range is above the elastic reference." if low > 0 else
        "The entire range is below the elastic reference.")
    return {
        "scope": "Conditional electrical power from two island voltage ranges",
        "outcome": "inconclusive" if crossing else "model-supported",
        "interval_pct": [low, high],
        "reason": f"Grouped routing error {rho} gives {low:+.4f}% to {high:+.4f}%. {summary}",
        "affected": "Both island voltage and temperature ranges in example.json",
        "next_test": "Measure the joint routing bound over the operating window and compare with direct load power.",
        "assumptions": [
            "Four Fermi contacts have one spin-resolved mode each and remote band edges. The two islands float with zero net particle current.",
            "At each energy the four-by-four probability matrix is nonnegative and every row and column sums to one.",
            "The group error bounds the sum of all H,A to H,A probabilities at each energy. Per-port reflection alone is insufficient.",
            "Temperature and potential intervals cover all simultaneous errors. Bias and benchmark coefficient are fixed.",
            "Decimal endpoints are rounded outwards. Independent signoff and measured routing evidence are pending."
        ],
        "details": {
            "group_error": float(rho), "V_kBTc": float(d["V"]), "island_A": {k: list(map(float, d["A"][k])) for k in ("mu", "T")},
            "island_B": {k: list(map(float, d["B"][k])) for k in ("mu", "T")},
            "units": "Potential in kBTc relative to the hot lead, T in Tc, power in kB^2 Tc^2/h",
            "benchmark": str(REFERENCE), "power_decimal": list(map(str, power)),
            "gain_percent_decimal": list(map(str, gain)), "area_upper": str(area),
            "rounding": "Decimal 60 digits, directed, ln(2) rounded up by one step",
            "used_fields": ["V", "A.mu", "A.T", "B.mu", "B.T"],
        },
        "source_hashes": _source_hashes([path]),
    }


def _convolution(x, thermal_uev, width_uev):
    """G = L_thermal * F_width. Diagnostic quadrature for a logistic opening."""
    def f(z):
        return expit(z) * expit(-z) * expit((x - thermal_uev * z) / width_uev)
    y, err = quad_vec(f, -50., 50., epsabs=1e-12, epsrel=1e-12, norm="max")
    if not math.isfinite(err) or err > 1e-10 or not np.isfinite(y).all():
        raise ArithmeticError("Convolution did not converge")
    return y


def _solve_width(width):
    """Reference simulations only. Each width re-solves the floating contacts."""
    if not __debug__:
        raise RuntimeError("Direct reference checks require assertions enabled")
    from reference.engineering.feasibility import grid, solve
    coarse = solve(grid(24, 70), width=width)
    fine = solve(grid(44, 90), width=width, matrix=True)
    delta = abs(coarse["gain"] - fine["gain"])
    if not math.isfinite(delta) or delta > 1e-9:
        raise ArithmeticError("Two direct simulations disagree")
    return {"width_uev": float(width), "gain_pct": float(100 * fine["gain"]),
            "power": float(fine["p"]), "hot_heat": float(fine["heat"] / fine["P0"]),
            "residual": float(fine["residual"]), "gain_change_pct": float(100 * delta),
            "A_mK": float(1000 * fine["TA"]), "B_mK": float(1000 * fine["TB"])}


def _equal():
    from reference.research.adversary.thermometer import K
    x = np.linspace(-16., 16., 641)
    # Match the direct solver center of 0.75 kBTc at Tc = 16 mK.
    center_uev = .75 * 16 * K
    pairs = []
    for a, b in [(K * 8, .30), (K * 5.8, K * 5.6)]:
        gap = np.abs(_convolution(x - center_uev, a, b) - _convolution(x - center_uev, b, a))
        models = [dict(scan_mK=t / K, **_solve_width(width)) for t, width in ((a, b), (b, a))]
        if np.max(gap) > 1e-11 or not models[0]["gain_pct"] > 0 > models[1]["gain_pct"]:
            raise ArithmeticError("Equal-scan regression failed")
        pairs.append({"models": models, "max_abs_scan_difference": float(np.max(gap)),
                      "worst_sample_1based": int(np.argmax(gap)) + 1})
    a, b = pairs[0]["models"]
    return {
        "outcome": "inconclusive",
        "scope": "Identifiability of intrinsic width and electron temperature",
        "reason": f"The same scan predicts {a['gain_pct']:+.4f}% or {b['gain_pct']:+.4f}% when thermal and intrinsic widths exchange roles.",
        "next_test": "Measure electron temperature independently at the scan bias, then repeat at operating bias.",
        "affected": "All 641 simulated samples in each pair. The ambiguity also holds between samples.",
        "assumptions": [
            "The intrinsic opening is logistic. The temperature kernel is the derivative of a logistic step.",
            "The direct comparison assumes identical gate widths, fixed 16/32 mK baths, bias 1.28, one external mode and the illustrative phonon law.",
            "Each power is a separate model sensitivity. No temperature or width was selected from the trace."
        ],
        "details": {"pairs": pairs, "scan_energy_uev": [-16., 16.], "grid_count": 641,
                    "scan_center_uev": center_uev, "operating_centers_kBTc": [.75, .75],
                    "kernel_cutoff": 50., "direct_orders": [[24, 70], [44, 90]],
                    "power_and_heat_unit": "kB^2 Tc^2/h"},
        "source_hashes": _source_hashes(["engineering/feasibility.py", "research/adversary/thermometer.py"]),
    }


def _phase_guard(profile):
    # A magnitude-only measurement can never establish the sign required here.
    if not isinstance(profile, dict) or json.dumps(profile, sort_keys=True, allow_nan=False) != json.dumps(PHASE, sort_keys=True):
        raise ValueError("Signed H1 to H4, calibrated polarity, cosine phase and peak convention required")


def _harmonic(case):
    from reference.research.harmonics import harmonic
    filename = HARMONICS[case]
    path = "research/harmonics/" + filename + ".csv"
    # The shipped demo.py generator projects onto the signed cosine basis.
    # These declarations apply only to the exact bytes of its three fixtures.
    signed_hash = {
        "nominal": "4da1ee881144aa5552b282aaf8ba9a0a7fd610aef1cf4a59a4c9e3d2e8af743b",
        "flat": "b63a9fa0a9fe7970160018de41aa9c3bf6c0801836450dcfe4ca0347841961df",
        "varying": "643324cd408aa3840a9bb381bf170a84a74b4dc3ca3c6bb07598ae20ab599eb3",
    }
    provenance = _source_hashes([path, "research/harmonics/harmonic.py", "research/harmonics/demo.py"])
    if provenance["reference/" + path] != signed_hash[filename]:
        raise ValueError("Fixture changed. Its phase and polarity declarations no longer apply.")
    profile = {"signed": True, "reference": "cosine", "phase_deg": [0, 0, 0, 0],
               "quantity": "in_phase", "orders": [1, 2, 3, 4], "amplitude": "peak"}
    _phase_guard(profile)
    rows = harmonic.load(ROOT / "reference" / path)
    eps, curvature = harmonic.decimal("0.000002"), harmonic.decimal("4")
    try:
        answer = harmonic.enclose(rows, eps, curvature)
    except harmonic.Conflict as exc:
        answer = {"status": "inconsistent_with_assumptions", "reason": str(exc)}
    # Auxiliary noise-aware rank diagnostic. Centering the window slopes
    # removes a common offset. Orthogonal projection cannot increase the
    # Frobenius bound on endpoint errors. Classification uses exact rationals.
    points = np.asarray(rows[::240], float)
    spans = np.diff(points[:, 0])[:, None]
    bound = float(2 * float(eps) * np.sqrt(2 * np.sum(1 / spans**2)))
    sv = {}
    for order in (2, 3):
        slopes = np.diff(points[:, [order - 1, order + 1]], axis=0) / spans
        sv[f"H{order}"] = np.linalg.svd(slopes - slopes.mean(axis=0), compute_uv=False).tolist()
    status = answer["status"]
    affected = "CSV lines 2–2402, ten overlapping-endpoint windows"
    if status == "bounded_under_model":
        lo, hi = answer["peak"]
        outcome = "model-supported"
        reason = f"Signed harmonics constrain the sinusoidal peak to {lo}–{hi} scan units under the stated model."
        next_test = "Compare with a calibrated divider and repeat at lower drive with independent electron thermometry."
    elif status == "insufficient_information":
        outcome = "inconclusive"
        reason = "The flat trace cannot resolve harmonic rank above its error budget. The peak is unidentified."
        next_test = "Include a nonlinear calibration feature, preserve phase, and reacquire all four harmonics."
    elif status == "inconsistent_with_assumptions":
        outcome = "unsupported"
        reason = "No common positive harmonic solution fits the stated budgets. This fixture varies drive with offset."
        next_test = "Measure drive versus offset and verify divider, phase, frequency response and heating."
        # Localize a conflicting group of windows without assigning blame to one row.
        for start in range(0, 6 * 240 + 1, 240):
            try:
                harmonic.enclose(rows[start:start + 961], eps, curvature, windows=4)
            except harmonic.Conflict:
                affected = f"Conflict already present in CSV lines {start + 2}–{start + 962}, four windows"
                break
    else:
        raise ArithmeticError("Unknown harmonic result")
    return {
        "outcome": outcome, "reason": reason, "next_test": next_test, "affected": affected,
        "scope": "Necessary consistency of finite-drive harmonics only",
        "assumptions": [
            "Signed in-phase cosine projections H1 through H4 with calibrated polarity and a common phase origin.",
            "One static current law and a constant sinusoidal peak, with fixed gains and offsets per channel.",
            "Uniform error 0.000002 per signed sample, curvature cap 4 on H2 and H3 in scan units.",
            "No inference of zero-drive conductance, heat, or power."
        ],
        "details": {"profile": profile, "verification": answer, "window_singular_values": sv,
                    "slope_error_frobenius": bound, "window_lines_inclusive": [[2 + 240*i, 242 + 240*i] for i in range(10)],
                    "error_abs": float(eps), "curvature_cap": float(curvature)},
        "source_hashes": provenance,
    }


def _scope(values, threshold):
    """Locate all contiguous affected spans with one-based synthetic sample indices."""
    indices = np.flatnonzero(values > threshold) + 1
    spans = np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1)
    return [[int(span[0]), int(span[-1])] for span in spans if len(span)]


def _rate_control():
    x = np.linspace(-8., 8., 641)
    tau, eps = .1, .0005
    static = expit(x / .69)

    def apply(values, dwell):
        previous = values[0]
        decay = math.exp(-dwell / tau)
        observed = np.empty_like(values)
        for i, sample in enumerate(values):
            previous = sample + (previous - sample) * decay
            observed[i] = previous
        return observed

    sweeps = {}
    for name, dwell in [("fast", .005), ("slow", .5)]:
        # Explicitly align a separate descending acquisition to the ascending grid.
        difference = np.abs(apply(static, dwell) - apply(static[::-1], dwell)[::-1])
        spans = _scope(difference, 2 * eps)
        sweeps[name] = {"dwell_s": dwell, "rate_uev_s": .025 / dwell,
                        "max_up_down_difference": float(difference.max()),
                        "affected_samples": spans, "conflict": bool(spans)}
    return {"time_constant_s": tau, "per_trace_error": eps, "x_uev": [-8, 8], "samples": 641,
            "static_scale_uev": .69, **sweeps,
            "next_test": "Increase dwell time and compare aligned forward and reverse sweeps at both rates."}


def _heating_control():
    # Synthetic independent thermometer with a hypothetical quadratic heating
    # response. Compare intervals directly without fitting a transport curve.
    uncertainty = .03
    readouts = []
    for peak in (0., .08, .8):
        temperature = 8 + .4 * (peak / .8)**2
        readouts.append({"peak_uV": peak, "temperature_mK": temperature,
                         "conflict_with_zero": abs(temperature - 8) > 2 * uncertainty})
    return {"readouts": readouts, "error_mK": uncertainty, "affected_samples": [i for i,r in enumerate(readouts, 1) if r["conflict_with_zero"]],
            "next_test": "Repeat independent thermometry during a descending excitation series."}


def _shape_control():
    from reference.research.adversary import thermometer as model
    # Hold the fourth spectral frequency out of fitting. These frequencies
    # run along a calibrated scan axis. They are unrelated to lock-in orders.
    paths = [ROOT / "reference/research/adversary" / name for name in ("cold.csv", "hot.csv")]
    for path, expected in zip(paths, ("ec74397b193450fc44758aae0a73bec24c11d90ed2d69037563acbba0b4bc42a",
                                      "f9436eb7a19a958d85ed7f244e61b45e8a50993cccf54938246f144234a092e9")):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Two-temperature fixture changed")
    (x, cold), (y, hot) = map(model.read, paths)
    if not np.array_equal(x, y):
        raise ValueError("Reference grids changed")
    settings = dict(omega=.45, eta=1e-6, tail=1e-7, min_mK=2., tv=1.2)

    def check(upper):
        result = model.infer(model.uniform(x, cold, **settings),
                             model.uniform(y, upper, **settings), settings["omega"])
        # A conflicting inverse fit does not supply temperature estimates.
        return {k: v for k, v in result.items() if k in (
            "status", "predicted_4_over_2", "observed_4_over_2", "relative_holdout_residual", "reason")}

    def warm(separation):
        return -.05 + 1.08 * (.73 * _convolution(y - .27, 8 * model.K, .30)
                             + .27 * _convolution(y - .27 - separation, 8 * model.K, .17))

    nominal, changed = warm(1.15), warm(1.20)
    return {"settings": settings, "original": check(hot), "warm_shoulder_shift_uev": .05,
            "modified": check(changed), "affected_samples": _scope(abs(changed - nominal), 2e-6),
            "next_test": "Interleave cold, warm and return-to-cold sweeps. Validate the energy scale and gate stability independently."}


def _bias_control():
    stable, changed = _solve_width(.30), _solve_width(.50)
    return {"zero_bias_width_uev": .30, "operating_bias_kBTc": 1.28,
            "fixed_width": stable, "changed_width": changed,
            "sign_reversal": stable["gain_pct"] * changed["gain_pct"] < 0,
            "affected": "Both modeled gates at operating bias",
            "next_test": "Recalibrate both gates under load and compare with independent current at the target bias."}


def _cycles():
    """Use the archived exact rational estimator only on its two signed fixtures."""
    from fractions import Fraction
    from reference.research.benchmark import sparse
    base = "research/benchmark/"
    paths = [base + name for name in ("sparse.py", "sparse.txt", "sparse_check.py", "case-plus.csv", "case-minus.csv")]
    radius = Fraction(742, 1000000)
    data = {}
    for name in ("plus", "minus"):
        with (ROOT / "reference" / base / f"case-{name}.csv").open(encoding="utf-8-sig") as stream:
            readings = sparse.read(stream)
        m = sparse.estimate(readings)
        lo, hi = m - radius, m + radius
        data[name] = dict(sample_count=len(readings), centers=len({i for i, _ in readings}),
                          center_exact=str(m), interval_exact=[str(lo), str(hi)],
                          sign="positive" if lo > 0 else "negative" if hi < 0 else "unresolved")
    signs = [data[k]["sign"] for k in ("plus", "minus")]
    resolved = "unresolved" not in signs
    return {
        "scope": "Dimensionless first transport moment M1 only, two synthetic signed current traces",
        "outcome": "model-supported" if resolved else "inconclusive",
        "reason": f"The two M1 signs are {signs[0]} and {signs[1]} with conditional radius 0.000742. This does not determine power or efficiency.",
        "affected": "Lines 2–65 of case-plus.csv and case-minus.csv. See exact intervals and phase schedules.",
        "next_test": "Verify the moving Fermi edge, phase, gain, independent electron temperature and error budget before acquiring the signed repeated cycles.",
        "assumptions": [
            "One spin channel, rigid transmission and one moving Fermi edge. Current in units of e kBT/h.",
            "Center i/10 in kBT units, phase (2k+1)pi/512 and peak a=3. Each reading is I/a.",
            "An unknown constant per center is allowed. Every I/a error including axis error is bounded by 1/40000.",
            "The conditional radius relies on the specified finite sampling model. No statistical coverage or independent scientific review."
        ],
        "details": data, "source_hashes": _source_hashes(paths),
    }


def _controls():
    checks = dict(lag=_rate_control(), heating=_heating_control(),
                  shared_spectrum=_shape_control(), operating_bias=_bias_control())
    if not (checks["lag"]["fast"]["conflict"] and not checks["lag"]["slow"]["conflict"]
            and [r["conflict_with_zero"] for r in checks["heating"]["readouts"]] == [False, False, True]
            and checks["shared_spectrum"]["original"]["status"] == "CONDITIONAL_ONLY"
            and checks["shared_spectrum"]["modified"]["status"] == "MODEL_CONFLICT"
            and checks["operating_bias"]["sign_reversal"]):
        raise ArithmeticError("Control regression failed")
    return {
        "scope": "Four deliberately perturbed synthetic controls, each a separate test",
        "outcome": "unsupported",
        "reason": "Fast sweeps disagree, high drive heats the electrons, a shifted shoulder fails the fourth-frequency test and operating bias reverses modeled gain.",
        "affected": "Fast up/down pair, thermometer sample 3, shifted warm spectrum and both gates under load. See per-test sample spans.",
        "next_test": "Repeat at slower rates and lower drive with independent thermometry. Recheck spectral shape under the operating bias.",
        "assumptions": [
            "Synthetic first-order settling and quadratic thermometer responses use illustrative parameters.",
            "The two-scan diagnostic assumes a calibrated energy axis and fixed intrinsic shape plus rigid shifts, gains and offsets.",
            "A held-out spectral check can falsify assumptions. Its success cannot establish that the gate stayed unchanged.",
            "The bias comparison is a direct-model sensitivity with fixed baths and an illustrative leakage law."
        ],
        "details": checks,
        "source_hashes": _source_hashes(["engineering/feasibility.py", "research/adversary/thermometer.py",
                                         "research/adversary/cold.csv", "research/adversary/hot.csv"]),
    }


def run(case: str) -> dict:
    """Run a named synthetic research check. Never inspect an active project."""
    if case not in CASES:
        raise ValueError("Unknown research fixture")
    if case.startswith("voltage-"):
        result = _voltage(case)
    elif case in HARMONICS:
        result = _harmonic(case)
    elif case == "cycles":
        result = _cycles()
    elif case == "equal-scan":
        result = _equal()
    else:
        result = _controls()
    result.update(case=case, policy=POLICY, evidence_class="synthetic", gain_pct=None)
    result.setdefault("interval_pct", None)
    json.dumps(result, allow_nan=False)
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run a shipped synthetic research fixture in isolation.")
    parser.add_argument("case", choices=CASES)
    print(json.dumps(run(parser.parse_args().case), indent=2, ensure_ascii=True, allow_nan=False))
