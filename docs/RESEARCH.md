# Research diagnostics · synthetic only

These checks run independently. Choosing one loads its named example. No project acquisition is used, and none of these checks produces a corrected zero-drive scan. Only the grouped-voltage cases return a power interval. All other percentages are separate model sensitivities. An independent scientific review is outstanding.

## Reproduce

Run from the extracted project root with dependencies installed and Python assertions enabled.

```sh
python -B -m lab.research equal-scan
python -B -m lab.research voltage-003
python -B -m unittest -v tests.test_research
```

Substitute any case name in the table. Each command with a case emits a complete JSON result with settings, interpretation and source hashes. The original preflight suite covers its own contract. The workbench applies a stricter gate.

| Case | Result | Measurement that would help |
|---|---|---|
| `voltage-002` | Model range +0.8906% to +7.2439% | Verify routing across the full energy window and compare direct load power. |
| `voltage-003` | Inconclusive, −0.2931% to +8.4276% | Reduce uncertainty in the grouped routing probability or directly measure power. |
| `equal-scan` | Inconclusive, either +4.0673% or −6.5394% fits the same trace | Calibrate electron temperature independently at the scan bias. |
| `harmonic` | Conditional peak 0.799605077 to 0.800380105 in scan units | Verify the divider and repeat at lower drive. |
| `flat` | Inconclusive, rank unresolved across all ten windows | Measure a feature with nonzero higher harmonics. |
| `conflict` | Unsupported, CSV lines 2–962 already contradict a constant peak | Verify phase and peak as functions of offset. |
| `cycles` | Opposing signs of the first moment M1 from two sets of 64 signed cycle samples | Establish the moving edge, electronics gain and full error budget independently. |
| `controls` | Four deliberate counterexamples | Check settling time, thermometry, return sweeps and operating bias separately. |

## Grouped voltage calculation

The inputs are the printed decimals for `V`, `A.mu`, `A.T`, `B.mu` and `B.T` in `reference/landscape/example.json`. Potential is relative to the hot lead in units of kBTc. Temperature is in units of Tc. The hot and cold leads have potentials 0 and V and temperatures 2 and 1. The two floating islands have zero net particle current. Each port has one spin-resolved mode and equilibrium Fermi occupations with distant band edges. All entries of the four-port probability matrix must be nonnegative. Its rows and columns must each sum to one at every energy. There are no additional terminals or unaccounted drains.

The unknown routing term is bounded by ρ, the sum of all probabilities from the H,A group back into that group at every energy. This includes off-diagonal transitions. A reflection bound for one port cannot establish this sum. The independent spectral-bin calculation in `port_bounds.py` uses additional transmission assumptions and is kept separate.

Let Δμ and ΔT span all possible potentials and temperatures across the four ports. The calculation enlarges the interval for μA − μB − V by ρ(Δμ + 2 ln(2) ΔT) on each side, then multiplies by positive V. Power is normalized by kB²Tc²/h. The gain uses the fixed benchmark 0.316346711370206, which assumes the specified temperatures and external channel count. The result does not measure total input heat or establish efficiency.

The arithmetic uses 60-digit Decimal inputs and directed rounding. The nearest-even value of ln(2) is enlarged by one representable step before computing the positive error term. Binary endpoints are rounded outward again where needed. The JSON decimal strings preserve full precision. Displayed percentages in prose are rounded for readability. A second implementation checks containment using exact fractions and the first 90 terms of 2 atanh(1/3) plus a geometric remainder. These tests assume exact printed inputs, exact bias, a fixed benchmark and simultaneous error limits. They provide no statistical confidence level or independent attestation.

## Temperature and width ambiguity

Let F be a logistic step and L its derivative. The derivative of a scan with thermal scale a and intrinsic width b is the convolution Lₐ ∗ Lᵦ. Exchanging a and b leaves the derivative unchanged. Both scans vanish at negative infinity, so the entire scans coincide. More samples alone cannot distinguish them.

The workbench numerically compares both orderings at 641 energies over ±16 µeV. It places the opening at 0.75 kBTc to match the operating calculation. The original shape example places it at 0.75 µeV. Translation preserves the identity. The synthetic traces are a separate diagnostic and do not enter the reference replay intake, which requires a wider window and a known 8 mK calibration.

The contact solver rebalances the probes at each width, using both a reduced current formula and a four-port matrix at different integration orders. The bath temperatures remain 16 and 32 mK with normalized bias 1.28, one external mode and the illustrative phonon law. The coarse and fine fractional gains must agree within 10⁻⁹. The scan difference must stay below 10⁻¹¹ in normalized conductance. Even the close pair 5.8 and 5.6 mK gives +0.2466% and −0.2185%. These are alternatives, with no inferred probabilities. Direct numerical roots give no global uniqueness guarantee.

## Signed harmonics

The shipped generator projects one current law onto the first four signed cosine components. Each fixture is bound by SHA-256 to this convention. The verifier requires calibrated polarity and zero reference phase, fixed channel gains and offsets, a constant sinusoidal peak and ten equal windows. Uniform per-sample errors of 0.000002 and a curvature cap of 4 for H2 and H3 are assumed in synthetic scan units. Imported lock-in channels, magnitudes alone, and unreferenced phases cannot use this route.

The original rational verifier projects differences of window-integrated harmonic identities onto positive scale parameters. A finite interval is a necessary condition. Model validity remains a separate question. Window endpoints are shared. The reported conflicting span identifies a sufficient subset of rows, without assigning fault to a particular sample. The flat example has no detectable curvature in the underlying current response. Its small measured singular values fall below a conservative norm bound on endpoint noise. This auxiliary rank check uses floating point. The fitter makes its classification from rational constraints.

## Four stress tests

- **Lag.** A synthetic first-order detector with a 0.1 s time constant observes a step on a 0.025 µeV grid. Reversing the descending acquisition for comparison is explicit. Forward and reverse scans differ by more than the combined 0.001 allowance on samples 103–539 at 5 µeV/s. At 0.05 µeV/s the maximum difference falls to 0.000123.
- **Heating.** Independent synthetic thermometer readings have a ±0.03 mK allowance. The assumed response rises from 8 to 8.4 mK at 0.8 µV peak. The high-drive interval no longer overlaps the zero-drive interval. This calculation tests rejection logic without establishing a physical heating law.
- **Common shape.** The two-temperature calculation fits three Fourier frequencies along the energy axis at integer multiples of 0.45 rad/µeV and reserves the fourth for checking. The original cold and warm traces agree under the model. Moving one warm shoulder by 0.05 µeV makes the predicted fourth ratio incompatible with the observation. The workbench suppresses the resulting temperature estimates. These spectral frequencies are distinct from temporal lock-in harmonics. A changing intrinsic spectrum can mimic a new temperature at every frequency.
- **Bias dependence.** Two hypothetical filters agree at zero bias. One widens from 0.30 to 0.50 µeV under load, changing predicted gain from +4.0673% to −0.2238%. Repeat the measurement at the operating bias before drawing a device conclusion.

Sample spans use one-based data indices unless explicitly labeled as CSV lines. Acquisition setup, drift, cooling, temperature, routing, sign and model invariance require evidence from an actual lab. All numbers here are synthetic.

## Signed raw cycles

Run `python -m lab.research cycles` to reproduce the sparse estimator in the archived benchmark. Each reading is a signed current primitive divided by peak amplitude a. The translation must describe one Fermi edge moving against a fixed transmission. It does not describe an arbitrary symmetric bias sweep. Energy units are kBT for independently known electron temperature T, current units are e kBT/h, and a = 3. The nominal shift is i/10 + a cos((2k+1)π/512). Each center i may have a different constant offset. Total sample error after division by a, including phase, position and aperture, must be at most 1/40000.

The two archived adversaries have almost identical first two projected harmonics under the constructed errors. This example assesses the two fixed traces under the stated error model. For each stored trace, the workbench applies the hash-pinned integer weights directly to the 64 decimal values as exact rational numbers. The conditional centers are about +0.0016632 and −0.0016632. With the stated deterministic radius 0.000742, each sign is resolved. See the exact fractions in the evidence JSON. This is a sign of the dimensionless first moment M1 only. The analysis provides no device power, efficiency, confidence level or validation of a measured calibration. Abstain outside the stated model. Run `python sparse_check.py` from `reference/research/benchmark` for the integer check. See tests/test_research.py for offset invariance and missing-phase rejection.
