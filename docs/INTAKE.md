# Synthetic intake · thermal-scan/2

A scan can enter the fixed 8/16/32 mK model only after passing format, provenance, grid and thermal-shape checks. A pass means the declared synthetic scenario is eligible for replay. It cannot establish the identity of a device, the calibration accuracy of an instrument, or the constancy of a filter under bias.

## Try the five examples

Pair each CSV in `fixtures/` with its matching JSON file. For a programmatic check from the release root, run

```python
from pathlib import Path
from lab.intake import inspect_scan

raw = Path("fixtures/clean.csv").read_bytes()
manifest = Path("fixtures/clean.json").read_bytes()
report, samples = inspect_scan(raw, manifest)
print(report["outcome"], report["reason"], report["lines"], report["next_test"])
```

Only a `ready` response returns samples, in a read-only N × 3 array. All other responses return `None`. An empty `lines` array with `affected = whole scan` identifies a scan-wide issue. A line number counts the header as physical line 1. The preview preserves the first five valid raw rows in recorded order. For a thermal failure, `local_samples` includes up to two neighboring samples on each side, with original line numbers.

| Stem | Expected outcome | Reason or next action |
| --- | --- | --- |
| clean | ready | Two identical 0.30 µeV logistic steps centered at 0.75 cold thermal units. The simulation fixes the electron temperature independently of the width. |
| deceptive | invalid | The t plateau has an extra 0.004 at line 602. Its hash and coarse range pass. Recheck drift and repeat in both directions at a lower rate. |
| ambiguous | inconclusive | The CSV is identical to clean. Without an independent temperature setting, an equally broadened trace can support the opposite sign. Verify electron temperature before fitting. |
| asymmetric-a | ready | t and r centers are 0.5 and 1.1 cold thermal units. |
| asymmetric-b | ready | Centers are interchanged. Confirm polarity with a directional control, since the shape test accepts either pairing. |

The two original CSVs and the thermal-slope algorithm come from the recovered research intake directory. Version 2 adds the strict metadata fields below, a declared grid, explicit reversal, a larger row limit and tighter source restrictions. The archived version 1 validator remains a separate test reference. It must never grant permission to analyze measured or finite-drive data here.

## Acquisition contract

Use `fixtures/clean.json` as the complete field template. Every listed field is required. Repeated or unknown keys are rejected. UTF-8 JSON is limited to 32 KiB. Numeric quantities must be finite. Fractional metadata should use round-trip decimal serializations. The fixed profile rejects boolean substitutions for numeric values.

| Fields | Meaning and constraint |
| --- | --- |
| `contract`, `source`, `representation` | `thermal-scan/2`, `synthetic`, `normalized_conductance`. Never relabel a real scan as synthetic. |
| `run_id`, `device_id`, `cooldown_id`, `instrument_id`, `calibration_id`, `normalization_id` | Pseudonymous identifiers of 1–80 ASCII characters. Start with a letter or digit. Dots, underscores and dashes may follow. |
| `timestamp`, `calibrated_at`, `calibration_expires` | UTC with second precision in YYYY-MM-DDTHH:MM:SSZ form. Calibration must be valid at acquisition, including the start and excluding expiry. |
| `scan_sha256`, `row_count`, `step_uev` | Lowercase SHA-256 over the exact CSV bytes. Declare the data count and absolute increment in µeV. |
| `axis`, `axis_calibrated`, `axis_source`, `offset_unit`, `lever_arm_uev_per_V` | The calibrated energy relative to the crossing uses `chemical_potential_minus_2v_kBTcold`, true, `calibrated_energy`, `ueV`, null. Gate voltages require a separate lever-arm calibration and are unsupported. |
| `channels`, `conductance_unit`, `modes_per_lead` | `t_CB_to_HA,r_HA_to_CB`, `e^2/h`, one spin-resolved mode. The columns describe opposite routing directions and need not sum to one. |
| `calibration_mK`, `electron_mK`, `stage_mK`, `temperature_basis` | The profile fixes the calibration and electron temperatures at 8. Record stage temperature separately as a positive value. `known_simulation` asserts a fixed input to the simulator. `unverified` forces abstention even if 8 mK was nominally assumed. |
| `cold_mK`, `hot_mK`, `bias_kBTcold` | The target values are 16, 32 and 1.28. |
| `gain`, `sign`, `divider` | All are +1 because both channels are already normalized. |
| `drive_uV_rms`, `amplitude_convention`, `drive_handling` | Zero, `rms`, `zero_amplitude_limit`. A claim of correction cannot admit nonzero drive. |
| `harmonic`, `phase_reference`, `frequency_hz`, `time_constant_s` | DC simulation uses 0, `none_dc`, 0, 0. Signed phase-referenced harmonics have a separate observation model. |
| `direction`, `correction` | Ascending with null correction, or descending with an explicit reversal as described below. |
| `mask_count`, `drift_abs`, `sweep_rate_uev_s` | All zero for this static reference profile. |
| `fixed_filter_under_load`, `thermal_kernel_only` | Both true as scenario assumptions. A clean fit cannot verify these conditions. |
| `error_abs`, `error_type` | A strictly positive uniform absolute allowance in normalized units, including systematics. The type is `uniform_absolute_including_systematics`. |
| `origins` | Each other field has its own tag, `assumed` for declared scenario inputs or `inferred` for derived quantities. The synthetic profile rejects `measured` tags. The three CSV columns are inferred simulator outputs. |

Use the exact CSV header `offset_uev,t_norm,r_norm`. The parser accepts LF or CRLF, an optional initial UTF-8 BOM, and 2 to 1,000,000 rows within 96 MiB. Each row contains three unquoted decimal values with at most 64 characters per value. Decimal exponents are allowed. There is no whitespace trimming, missing-value coercion, sorting, clipping or interpolation during intake. Floating-point parsing rejects nonfinite values and nonzero samples rounded all the way to zero. Normalized readings may extend outside [0, 1] only by their declared absolute error. Values are preserved as entered.

## Transform and traceability

For a descending sweep, keep every row in the original CSV. Set direction to `descending` and supply an object such as

```json
{"operation":"reverse","reason":"Acquired from positive to negative energy."}
```

The reason must contain visible ASCII text, up to 200 characters. The validator checks monotonic order and spacing before reversing the full sequence. No other correction is supported. A new manifest or CSV changes its digest and must be treated as a fresh version. The transformation record identifies the raw SHA-256, operation, reason and digest of the contiguous, header-free, little-endian float64 array. For output index i starting at zero, the physical CSV line is i + 2 for identity and N + 1 − i for reverse. Compare the digest using `hashlib.sha256(samples.tobytes()).hexdigest()`. Hashes alone cannot establish who supplied the evidence.

## Necessary scientific checks

The energy unit is kBT_c = 1.3787733219432285 µeV at 16 mK. The grid must cover both ±40 kBT_c endpoints, allowing 10⁻⁹ thermal units for rounding. The declared uniform step is checked with a relative tolerance of 10⁻⁷ and absolute tolerance of 10⁻¹⁰ µeV. A larger variable grid or omitted sample requires a different acquisition or a separately validated model.

For the maximum step h in cold thermal units and θ = 8/16, the sample allowance plus h²/(24√3 θ²) must be at most 0.001. This local eligibility threshold is an engineering choice inherited from the earlier preflight. It carries no confidence level and gives no bound on solved power.

The necessary shape inequality for a thermally broadened transmission in [0, 1] is |θ G′| ≤ G(1 − G). Each channel propagates the reachable probability interval through the equivalent bound on log-odds slope, then intersects it with the next sample allowance using a 10⁻¹⁴ floating-point slack. This linear scan catches cumulative inconsistencies. A first failed line marks a contradiction with earlier data. It does not uniquely identify the faulty instrument reading. See the derivation in `reference/research/intake/README.md`.

## Rebuild and performance

Run `python -m unittest -v tests.test_intake` for deterministic checks. The optional command `python -B tools/intake_fixtures.py` overwrites only the five named synthetic pairs using the frozen references. Run it in a disposable extraction with the pinned runtime. BLAS variation can change least-significant CSV digits and therefore raw hashes.

Run `python tools/benchmark.py` on Linux for separate performance measurements. The benchmark uses a fresh child process per size, three trials, and synthetic broadened asymmetric steps. Timings cover intake and solver work with input bytes already in memory. Peak resident memory includes fixture generation, imports and solver caches. Measurements exclude the web layer, job dispatch, storage and PDF generation. They establish no throughput guarantee for shared use.
