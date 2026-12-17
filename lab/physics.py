"""Fixed 8/16/32 mK transport replay with analytic derivatives and full refits.

Implements the two-switch balance law in Transport-Lab, Engineering §§2,4,5.
No hardware, configuration inference or approval logic. Call only after intake.
"""
from __future__ import annotations

from functools import lru_cache
from math import log, pi, sqrt

import numpy as np
from scipy.constants import Boltzmann, Planck, elementary_charge
from scipy.optimize import least_squares
from scipy.special import expit, roots_legendre

PROFILE = "thermal-replay/1.0"
TC = .016
THETA = .5
V = 1.28
UNIT = 1e6 * Boltzmann * TC / elementary_charge
P0 = Boltzmann**2 * TC**2 / Planck
REF = .316346711370206
HOT = (-2 * V, 2.)
COLD = (-V, 1.)
EXPONENT = 5.709
LEAKAGE_FACTORS = (.5, 1., 2.5)
SCALE = 2.752e-8 * TC**EXPONENT / P0
SEEDS = ((-1.25, 1.15, -2.7, 1.8), (-3., 1.85, -.7, 1.1), (-.25, 1.5, -3.8, 1.5))
RES_TOL, GRID_TOL, JAC_TOL, COND_MAX = 1e-9, 1e-4, 1e-7, 1e8
NEXT = ("Check electron temperature independently, repeat the energy scan under load "
        "and measure both islands' heat losses and terminal current.")
ASSUMPTIONS = [
    "Fixed, rigidly translated filters. One spin-resolved mode per lead, t maps C,B to H,A and r maps H,A to C,B.",
    "Thermal broadening alone at 8 mK. Reservoirs at 16 and 32 mK. Bias 1.28 kBTc.",
    "Two equilibrated floating islands. Each loses heat to the cold bath by an illustrative power law.",
    "No extra contacts, coherent return, measurement heating, pump work or other heat paths.",
    "A local root and a finite sensitivity sweep establish neither uniqueness nor a guaranteed interval.",
]


def _native(value):
    if isinstance(value, dict):
        return {k: _native(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native(v) for v in value]
    if isinstance(value, np.ndarray):
        return _native(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def _M(m, t):
    return np.array([m, .5*m*m + pi*pi*t*t/6.])


def _dM(m, t):
    return np.array([[1., 0.], [m, pi*pi*t/3.]])


def _grid(method):
    if method == "gauss32":
        nodes, weights = roots_legendre(32)
        x = (np.arange(-40, 40)[:, None] + .5*(1 + nodes)).ravel()
        w = np.tile(.5*weights, 80)
        p, q = roots_legendre(24)
        return x, w, .5j*pi*THETA*(p + 1), q/2
    if method == "simpson":
        x = np.linspace(-40, 40, 3201)
        w = np.full(len(x), 2.)
        w[1::2] = 4
        w[[0, -1]] = 1
        # Independent half-strip midpoint integration, real-axis Simpson.
        return x, w/120, 1j*pi*THETA*(np.arange(64) + .5)/64, np.full(64, 1/64)
    raise ValueError("Unknown grid")


class _Kernel:
    """Moment kernels on the half-strip, with a separable exponential."""
    def __init__(self, x, w, iy, q):
        self.x, self.w, self.iy, self.q = x, w, iy, q
        self.z = x[:, None] + iy
        self.h = self.basis(*HOT)
        self.c = self.basis(*COLD)

    def basis(self, m, t, derivatives=False):
        # f - 1_{x<0}. Subtraction cancels in all differences, and this
        # form avoids subtracting nearly identical unit occupations.
        e = np.exp((self.x - m)/t)[:, None] * np.exp(self.iy/t)
        inv = 1/(1 + e)
        f = np.where(self.x[:, None] < 0, -e*inv, inv)

        def moment(g):
            return np.column_stack((g.real @ self.q, (g*self.z).real @ self.q))

        if not derivatives:
            return moment(f)
        dm = e * inv * inv / t
        return moment(f), moment(dm), moment(dm*((self.z - m)/t))


@lru_cache(maxsize=2)
def _kernel(method):
    return _Kernel(*_grid(method))


def _projection(u, g, method):
    k = _kernel(method)
    return k, np.column_stack([np.interp(k.x, u, col) for col in g.T])


class _Fit:
    def __init__(self, k, projected, offsets=None, multiplier=1.):
        self.k = k
        self.gt, self.gr = (projected * k.w[:, None]).T
        self.offsets = np.zeros(4) if offsets is None else offsets
        self.multiplier = multiplier
        self.last = None

    def eval(self, y, derivatives=True):
        if derivatives and np.array_equal(self.last, y):
            return self.f, self.jac
        ma, ta, mb, tb = y
        k = self.k
        if derivatives:
            a, am, at = k.basis(ma, ta, True)
            b, bm, bt = k.basis(mb, tb, True)
        else:
            a, b = k.basis(ma, ta), k.basis(mb, tb)
        kt, kr = b - k.c, k.h - a
        dt = self.gt @ kt + self.offsets[:2]
        dr = self.gr @ kr + self.offsets[2:]
        a_minus_c = _M(ma, ta) - _M(*COLD)
        b_minus_h = _M(mb, tb) - _M(*HOT)
        temp = np.array([ta, tb])
        leak = self.multiplier*SCALE*(temp**EXPONENT - 1)
        f = np.concatenate((a_minus_c - dt, b_minus_h + dr))
        f[1::2] += leak
        if not derivatives:
            return f
        da, db = _dM(ma, ta), _dM(mb, tb)
        dt_b = np.column_stack((self.gt @ bm, self.gt @ bt))
        dr_a = -np.column_stack((self.gr @ am, self.gr @ at))
        self.jac = np.block([[da, -dt_b], [dr_a, db]])
        self.jac[[1, 3], [1, 3]] += self.multiplier*SCALE*EXPONENT*temp**(EXPONENT - 1)
        self.dp = np.r_[0., 0., V*(dt_b[0] - db[0])]
        self.last = np.array(y)
        self.f = f
        self.loss = leak
        self.kt, self.kr = kt, kr
        # H,A,C,B. First column is charge in units e kBTc/h. Second
        # is energy relative to the crossing, in units kB²Tc²/h.
        self.currents = np.array([dt - b_minus_h, a_minus_c - dt,
                                  -a_minus_c - dr, b_minus_h + dr])
        return f, self.jac

    def solve(self, seed):
        sol = least_squares(lambda z: self.eval(z)[0], seed, jac=lambda z: self.eval(z)[1],
                            bounds=([-5., .8, -5., .8], [5., 2.3, 5., 2.3]),
                            max_nfev=48, xtol=2e-13, ftol=2e-13, gtol=2e-13)
        f, jac = self.eval(sol.x)
        charge, energy = self.currents.T
        power = V * charge[0]
        heat = energy[0] + 2*power
        cold_heat = energy[2] + V*charge[2]
        err = max(abs(f))
        cond = np.linalg.cond(jac)
        in_window = (max(abs(sol.x[::2])) <= 4 and
                     min(sol.x[1::2]) >= 1 and max(sol.x[1::2]) <= 2)
        reasons = []
        if not sol.success or err > RES_TOL:
            reasons.append("Balance residual or convergence failed.")
        if not in_window:
            reasons.append("Fitted state outside the tail window.")
        if not np.isfinite(cond) or cond > COND_MAX:
            reasons.append("Ill-conditioned balance Jacobian.")
        return dict(seed=seed, state=sol.x, evaluations=sol.nfev, residual=err, condition=cond,
                    balance=f, power=power, heat=heat, cold_heat=cold_heat,
                    gain_pct=100*(power/REF - 1), reasons=reasons, accepted=not reasons)

    def adjoint(self):
        """Derivative of optimized power with respect to the four moments."""
        lagrange = np.linalg.solve(self.jac.T, self.dp)
        return np.array([V, 0., 0., 0.]) - lagrange * [-1., -1., 1., 1.]


def _ledger(system, chosen):
    charge, shifted = system.currents.T
    absolute = shifted + 2*V*charge
    leak = system.loss
    entropy = -.5*chosen["heat"] - chosen["cold_heat"] + sum(leak)
    return dict(order=["H", "A", "C", "B"], charge=charge,
                electronic_energy=absolute, electronic_energy_shifted=shifted,
                island_to_cold=leak, leak_aw=leak*P0*1e18,
                hot_electronic_heat=chosen["heat"], cold_electronic_heat=chosen["cold_heat"],
                electrical_work=chosen["power"], entropy_production=entropy,
                charge_sum=charge.sum(), energy_sum=absolute.sum(),
                heat_closure=chosen["heat"] + chosen["cold_heat"] - leak.sum() - chosen["power"],
                bias_uv=V*UNIT, current_pa=chosen["power"]*P0*1e18/(V*UNIT),
                benchmark_aw=REF*P0*1e18, mode_count=1, floating_reservoirs=2,
                heat_links="A to cold bath, B to cold bath. All other links assumed absent.",
                efficiency_claim=False)


def _perturbations(system, y, gq, e, budget):
    # Independent moment box tails at fixed states. The sign choice is
    # a local stress direction. Re-solve the nonlinear balances for each.
    coef = system.adjoint()
    grad = np.column_stack((system.kt @ coef[:2], system.kr @ coef[2:]))
    grad *= system.k.w[:, None]
    tail = 8*np.exp(-18)*np.array([1., 42 + pi*THETA]*2)
    l1 = np.r_[system.k.w @ np.abs(system.kt), system.k.w @ np.abs(system.kr)]
    stresses = []
    for name, step, offsets in [
        ("sample", e, np.zeros(4)),
        ("sample+spacing+tail", budget, tail*np.sign(coef))
    ]:
        for sign in (-1, 1):
            perturbed = gq + sign*step*np.sign(grad)
            refit = _Fit(system.k, perturbed, offsets=sign*offsets, multiplier=system.multiplier)
            result = refit.solve(y)
            stresses.append(dict(source=name, direction=sign, **result))
    return stresses, dict(moment_order=["t_number", "t_energy", "r_number", "r_energy"],
                          fixed_state_error=l1*budget + tail, adjoint=coef, tail=tail,
                          linearized_power_shift=budget*np.abs(grad).sum() + np.abs(coef)@tail,
                          scan_error=e, scan_plus_spacing=budget,
                          scope="Adversarial directions with nonlinear refits. Sensitivity only, no coverage guarantee.")


@lru_cache(maxsize=1)
def _logistic_nodes():
    p, w = roots_legendre(192)
    z = p*32
    return z, 32*w*expit(z)*expit(-z)


def _step(x, center, width):
    # A convolution of logistic laws is symmetric in the two scales.
    z, w = _logistic_nodes()
    narrow, wide = sorted([width, THETA*UNIT])
    return expit(((x[:, None]-center) + narrow*z)/wide) @ w


def _overlay(samples):
    idx = np.linspace(0, len(samples)-1, min(1601, len(samples)), dtype=int)
    x, t, r = samples[idx].T
    table = []
    fits = []
    for channel, g in zip(("t", "r"), (t, r)):
        # Fit an *illustrative* step on the display grid, never used in replay.
        center = x[np.argmin(abs(g-.5))]
        fit = least_squares(lambda v: _step(x[::4], *v) - g[::4],
                            [center, .3], bounds=([-np.inf, .001], [np.inf, 10.]),
                            max_nfev=25)
        line = _step(x, *fit.x)
        fits.append(line)
        table.append(dict(channel=channel, center_uev=fit.x[0], width_uev=fit.x[1],
                          converged=fit.success, rms=float(np.mean((line-g)**2)**.5),
                          max_error=max(abs(line-g))))
    return dict(plot=np.column_stack((x, t, r, *fits)), plot_lines=idx+2,
                overlay={"method": "8 mK broadened logistic step. Display fit only. Residual = scan minus fit.",
                         "channels": table})


def _step_power(center, width):
    # A different observation model: direct, unbroadened logistic transmission.
    # Integrate on the real axis with a composite Simpson rule and no strip.
    x = np.linspace(-80, 80, 16001)
    w = np.full(len(x), 2.)
    w[1::2] = 4
    w[[0, -1]] = 1
    k = _Kernel(x, w/300, np.zeros(1, complex), np.ones(1))
    g = expit((UNIT*x - center)/width)
    return _Fit(k, np.column_stack((g, g))).solve(SEEDS[0])


def _width_demo(samples, overlay):
    item = overlay["channels"][0]
    if (not item["converged"] or item["max_error"] > 1e-6 or item["width_uev"] < .05
            or np.max(abs(samples[:, 1] - samples[:, 2])) > 1e-9):
        return None
    x, g = samples[:, :2].T
    if np.min(np.diff(g)) < -1e-12 or g[0] > .1 or g[-1] < .9:
        return None
    # Acknowledge negligible plateau jitter without sorting the raw samples.
    def crossing(q):
        i = np.argmax(g >= q)
        return np.interp(q, g[i-1:i+1], x[i-1:i+1])
    width = crossing(.9) - crossing(.1)
    if width <= 0:
        return None
    naive = _step_power(item["center_uev"], width/(2*log(9)))
    fitted = _step_power(item["center_uev"], item["width_uev"])
    if not (naive["accepted"] and fitted["accepted"]):
        return None
    return dict(observed_10_90_uev=width, naive_gain_pct=naive["gain_pct"],
                fitted_gain_pct=fitted["gain_pct"], direct_fitted=fitted, direct_naive=naive,
                scope="Symmetric logistic illustration only. Treating observed width as intrinsic is incorrect.")


def _check(samples, error_abs):
    a = np.asarray(samples, dtype=float)
    if a.ndim != 2 or a.shape[1] != 3 or len(a) < 2 or not np.isfinite(a).all():
        raise ValueError("Expected finite energy, t and r data.")
    if isinstance(error_abs, (bool, np.bool_)) or not 0 <= error_abs < .001:
        raise ValueError("Absolute error outside the fixed profile.")
    u = a[:, 0]/UNIT
    delta = np.diff(u)
    if delta.min() <= 0 or u[0] > -40 + 1e-9 or u[-1] < 40 - 1e-9:
        raise ValueError("Strict ascending offsets spanning both 40 kBTc endpoints required.")
    if delta.max() > 1:
        raise ValueError("Gap outside the thermal profile.")
    budget = error_abs + delta.max()**2/(24*sqrt(3)*THETA**2)
    if budget > .001:
        raise ValueError("Sampling plus declared error exceeds 0.001.")
    if np.min(a[:, 1:]) < -error_abs or np.max(a[:, 1:]) > 1 + error_abs:
        raise ValueError("Conductance outside [0,1] including the declared allowance.")
    return a, u, budget


def _influences(system, u, data, reversed_order):
    """Local change in fitted power per unit change in each raw reading.

    Differentiate the linear interpolation operator by its transpose. Work
    with the active stencils only, independent of the input trace length.
    """
    coef = system.adjoint()
    x = system.k.x
    upper = np.searchsorted(u, x)
    lower = upper - 1
    blend = (x - u[lower])/(u[upper] - u[lower])
    neighbors = np.r_[lower, upper]
    weight = np.r_[1 - blend, blend]
    indices, inverse = np.unique(neighbors, return_inverse=True)

    def project(kernel, direction):
        delta = system.k.w * (kernel @ direction)
        return np.bincount(inverse, weights=weight*np.r_[delta, delta])

    weights = np.column_stack((project(system.kt, coef[:2]), project(system.kr, coef[2:])))
    rows = np.argsort(-np.linalg.norm(weights, axis=1), kind="stable")[:12]
    lines = len(data)+1-indices if reversed_order else indices+2
    return dict(scope="Local power derivatives after refitting, holding offsets and the model fixed.",
                primary_grid_rows=len(indices), total_rows=len(data),
                columns=["csv_line", "energy_uev", "t", "r", "dP_dt", "dP_dr"],
                top_by_derivative=[[lines[j], *data[indices[j]], *weights[j]] for j in rows],
                sum_abs=np.abs(weights).sum(axis=0))


def _balance(k, gq, alternate_grid, error_abs, budget, multiplier):
    """Re-solve the four coupled equations and stress cases at a single heat law."""
    system = _Fit(k, gq, multiplier=multiplier)
    candidates = [system.solve(seed) for seed in SEEDS]
    valid = [c for c in candidates if c["accepted"]]
    detail = dict(candidates=candidates, numerically_valid=False)
    if not valid:
        detail.update(outcome="inconclusive", reason="No admissible, well-conditioned root. Inspect all candidates.",
                      gain_pct=None, power=None, heat=None, power_aw=None, residual=None, condition=None,
                      sensitivity_pct=None, refits=[])
        return system, detail
    chosen = valid[0]
    y = chosen["state"]
    _, jac = system.eval(y)
    ledger = _ledger(system, chosen)
    failures = []
    if len(valid) != len(SEEDS):
        failures.append("One or more starting states failed.")
    if any(np.max(abs(c["state"] - y)) > 1e-6 for c in valid):
        failures.append("Starting states found distinct solutions.")
    if (max(abs(ledger[f]) for f in ("charge_sum", "energy_sum", "heat_closure")) > 1e-8
            or ledger["entropy_production"] < -1e-9):
        failures.append("Conservation or entropy check failed.")
    # Cross-check analytic Jacobian against centered differences in all states.
    h = 1e-5
    j_fd = np.column_stack([(system.eval(y+d, False) - system.eval(y-d, False))/(2*h)
                            for d in h*np.eye(4)])
    j_err = np.max(abs(j_fd-jac))
    if j_err > JAC_TOL:
        failures.append("Jacobian and finite differences disagree.")
    alternate = _Fit(*alternate_grid, multiplier=multiplier).solve(y)
    delta = max(abs(alternate["power"] - chosen["power"]), abs(alternate["heat"] - chosen["heat"]),
                abs(alternate["gain_pct"] - chosen["gain_pct"])/100, max(abs(alternate["state"] - y)))
    if not alternate["accepted"] or delta > GRID_TOL:
        failures.append("The alternative quadrature disagrees or failed.")
    stresses, perturb = _perturbations(system, y, gq, error_abs, budget)
    if not all(s["accepted"] for s in stresses):
        failures.append("A sensitivity refit left the admissible domain.")
    gains = [s["gain_pct"] for s in [*valid, alternate, *stresses] if s["accepted"]]
    numerically_valid = not failures
    if min(gains) <= 0 <= max(gains):
        failures.append("Refitted sensitivities or numerical grids allow both sides of the reference.")
    if abs(chosen["power"] - REF) <= GRID_TOL:
        failures.append("The margin is within the numerical decision tolerance.")
    details = dict(primary="32 Gauss nodes per thermal unit, 24 half-strip Gauss nodes",
                   alternate="Simpson 0.025 kBTc, 64 half-strip midpoints",
                   alternate_fit=alternate, grid_max_delta=delta, grid_tolerance=GRID_TOL,
                   residual_tolerance=RES_TOL, jacobian=jac, jacobian_max_error=j_err,
                   jacobian_tolerance=JAC_TOL, condition_max=COND_MAX, uniqueness="not established")
    sign = "above" if chosen["gain_pct"] > 0 else "below"
    detail.update(numerically_valid=numerically_valid,
                  outcome="inconclusive" if failures else "model-supported",
                  reason=" ".join(failures) if failures else
                  f"All starts, quadratures and fixed-law refits remain {sign} the elastic reference under the fixed model.",
                  gain_pct=chosen["gain_pct"], power=chosen["power"], heat=chosen["heat"],
                  power_aw=chosen["power"]*P0*1e18, residual=chosen["residual"], condition=chosen["condition"],
                  sensitivity_pct=[min(gains), max(gains)] if all(s["accepted"] for s in stresses) else None,
                  uncertainties=perturb, refits=stresses, ledger=ledger, numerical=details)
    return system, detail


def _leakage_sensitivity(k, gq, alternate_grid, error_abs, budget, baseline):
    """Compare fixed coefficients on the same projected scan. No interpolation or probability model."""
    cases = []
    for factor in LEAKAGE_FACTORS:
        if factor == 1.:
            result = baseline
        else:
            _, result = _balance(k, gq, alternate_grid, error_abs, budget, factor)
        accepted = result["numerically_valid"]
        state = result["candidates"][0]["state"] if accepted else None
        gain = result["gain_pct"] if accepted else None
        resolved = result["outcome"] == "model-supported"
        case = dict(multiplier=factor, accepted=accepted, gain_pct=gain,
                    delta_gain_pp=gain-baseline["gain_pct"] if accepted else None,
                    power_aw=result["power_aw"] if accepted else None,
                    sensitivity_pct=result["sensitivity_pct"] if accepted else None,
                    state=state, temperature_mK=state[1::2]*TC*1000 if accepted else None,
                    ledger=result.get("ledger") if accepted else None,
                    direction=("above" if gain > 0 else "below") if resolved else "inconclusive",
                    reasons=[] if resolved else [result["reason"]])
        # The baseline evidence already lives in the parent result.
        if factor != 1.:
            case.update(candidates=result["candidates"], refits=result["refits"],
                        numerical=result.get("numerical"))
        cases.append(case)
    directions = {row["direction"] for row in cases}
    central = [row["gain_pct"] for row in cases if row["accepted"]]
    tolerance = 100*GRID_TOL/REF
    if min(central) < -tolerance and max(central) > tolerance:
        reversal = True
    elif len(central) < len(cases) or any(abs(x) <= tolerance for x in central):
        reversal = None
    else:
        reversal = False
    return dict(
        scope="Sensitivity of central gains to a common island heat-loss coefficient. "
              "Three illustrative cases only. No guaranteed interval or statistical coverage.",
        driver="Scale both island heat-loss coefficients together and rebalance both temperatures "
               "and potentials at fixed scan, bias, bath temperatures and exponent.",
        next_test="Measure both islands' heat losses and electron temperatures under load, "
                  "then compare with independent terminal current.",
        certified=False, baseline_gain_pct=baseline["gain_pct"], sign_reversal=reversal,
        direction=cases[0]["direction"] if len(directions) == 1 else "inconclusive",
        cases=cases)


def analyze(samples: np.ndarray, error_abs: float, *, direction: str = "ascending",
            include_leakage_sensitivity: bool = True) -> dict:
    """Replay preflighted micro-eV, t, r data. An intake pass is a prerequisite."""
    if direction not in ("ascending", "descending"):
        raise ValueError("Direction must describe the original sweep.")
    if type(include_leakage_sensitivity) is not bool:
        raise ValueError("Leakage sensitivity must be enabled or disabled explicitly.")
    data, u, budget = _check(samples, error_abs)
    k, gq = _projection(u, data[:, 1:], "gauss32")
    detail = dict(profile=PROFILE, assumptions=ASSUMPTIONS,
                  state_order=["muA_shift_kBTc", "TA_over_Tc", "muB_shift_kBTc", "TB_over_Tc"],
                  inference_scope="Conditional power relative to a matched elastic channel under the fixed heat law.",
                  next_test=NEXT, reference=REF, power_unit_aw=P0*1e18,
                  units={"offset": "ueV", "t": "e^2/h", "r": "e^2/h", "power": "kB^2 Tc^2 / h",
                         "heat": "kB^2 Tc^2 / h", "charge": "e kB Tc / h", "gain_pct": "%"},
                  model={"scan_mK": 8, "cold_mK": 16, "hot_mK": 32, "bias_kBTc": V,
                         "phonon_W_per_Kn": 2.752e-8, "n": EXPONENT, "measured_leak": False},
                  affected_lines=[2, len(data)+1], **_overlay(data))
    if direction == "descending":
        detail["plot_lines"] = len(data) + 3 - detail["plot_lines"]
    alternate_grid = _projection(u, data[:, 1:], "simpson")
    system, nominal = _balance(k, gq, alternate_grid, error_abs, budget, 1.)
    detail.update(nominal)
    if nominal["power"] is None:
        return _native(detail)
    detail["influence"] = _influences(system, u, data, direction == "descending")
    # Never pool the model sweep with the reference-law refits or its outcome.
    if include_leakage_sensitivity and nominal["outcome"] == "model-supported":
        detail["leakage_sensitivity"] = _leakage_sensitivity(
            k, gq, alternate_grid, error_abs, budget, nominal)
    demo = _width_demo(data, detail["overlay"])
    if demo:
        detail["width_demo"] = demo
    return _native(detail)
