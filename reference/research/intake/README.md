# Intake for a fixed thermal scan experiment

This software-only gate tests whether two scans can enter the archived 8 mK calibration and 16/32 mK research replay. A pass permits conditional modeling only. Source classification and assumptions are declarations. No instrument, operator, identity or calibration certificate is authenticated.

## Run

Run the following in this directory using the activated Python environment. The last example should stop at CSV line 602.

    python preflight.py fixtures/synthetic.json fixtures/synthetic.csv --replay
    python preflight.py fixtures/corrupted.json fixtures/corrupted.csv

No measurement files are bundled. Inspect the evidence and model constraints before using the optional replay. The code reads explicit local file arguments. Do not expose these paths as a remote upload API. Production deployments should stage immutable objects in a restricted workspace, verify identity and access, pin a reviewed engine and preserve signed independent evidence.

## Data dictionary

The template is fixtures/synthetic.json. scan.schema.json documents the interchange format. preflight.py additionally checks hashes, bounds, CSV structure and spectral compatibility. Use a flat UTF-8 manifest with unique keys, at most 32 KiB. Unknown fields fail.

| Field | Contract |
|---|---|
| contract, source | thermal-scan/1 and synthetic or measured |
| run_id, device_id, instrument_id, normalization_id | Pseudonymous identifiers, one to 80 letters, digits, dots, underscores or hyphens starting with a letter or digit. The normalization record should preserve raw transformations and correction versions. |
| representation, conductance_unit, offset_unit | normalized_conductance, e^2/h, ueV. Keep raw currents, instrument volts and gains in a separate record. |
| axis, channels | chemical_potential_minus_2v_kBTcold and t_CB_to_HA,r_HA_to_CB. The t curve maps C,B toward H,A. The r curve maps H,A toward C,B. They need not sum to one. |
| calibration_mK, cold_mK, hot_mK, bias_kBTcold, modes_per_lead | The current profile fixes these to 8, 16, 32, 1.28 and 1 respectively. No automatic rescaling. |
| drive_uV_rms, drive_handling | Record the actual nonnegative RMS excitation. A zero-amplitude limit uses zero_amplitude_limit. A positive value requires corrected_to_zero with separate correction evidence and residuals included in the error budget. An uncorrected lock-in trace fails this profile. |
| fixed_filter_under_load, thermal_kernel_only, axis_calibrated | All true. Independently verify bias and temperature invariance of the filter, thermal broadening alone after corrections, and translation on the specified energy axis. |
| error_type, error_abs | uniform_absolute_including_systematics and a strictly positive common bound on both normalized curves. Include gain, offsets, axis and temperature uncertainty, drift and residual excitation at each sample. Supply a conservative translated bound or abstain. An RMS standard deviation alone is inadequate. |
| row_count, mask_count | Number of data rows excluding header and count of masked rows. This first profile rejects masked data and unmodeled gaps. Do not drop points silently. |
| scan_sha256 | SHA-256 over the exact normalized CSV bytes, lowercase hex. |
| raw_sha256, evidence_sha256 | Required only for measured input. Bind two distinct files of at most 64 MiB each. The first holds original instrument output, the second holds evidence of unit conversions, controls, calibrations, error budgets and operator review. No parsing of their contents is implied. |

The exact column names in order are offset_uev,t_norm,r_norm. Use a UTF-8 CSV, at most 16 MiB and 100,000 data rows. Enter finite decimal numbers in strictly increasing energy order. Never reverse or reorder data implicitly. Use separate run IDs for sweep directions and document any transformation. Offset is the scanned chemical potential relative to the crossing 2v times the cold thermal energy. One normalized unit is 1.3787733219432285 microelectronvolts. Cover at least plus and minus 40 normalized units. Use the exact conversion for endpoints.

For normalized step h and temperature ratio θ = 1/2 the interpolation allowance is h²/(24√3 θ²). At step 0.05 and declared sample bound 0.0005 the combined budget is about 0.000741. For this pilot only, reject a combined budget above 0.001. The threshold is an engineering choice. It does not bound uncertainty in the final inferred power.

## Why the extra shape test can catch faulty scans

Let G(u) be the normalized conductance from a fixed measurable transmission p between zero and one, convolved with the logistic density at temperature θ. Under that density centered at u the transformed coordinate q = σ((x−u)/θ) is uniform on [0,1]. Write a(q) = p(u + θ logit(q)). Differentiation of the density gives

    G = ∫ a(q) dq
    θ G′ = ∫ (2q−1) a(q) dq

Holding the first integral fixed, the second is maximal by placing all allowed mass in the top G fraction. To verify, subtract the unit step at q = 1−G from a and multiply by 2(q−1+G). The product is nonpositive everywhere and the constant shift integrates to zero. The corresponding lower-tail step minimizes the integral. Thus

    |θ G′| ≤ G(1−G)     and     |Δ logit G| ≤ |Δu|/θ.

A half-line transmission attains equality. Constant zero or one is handled separately by continuity. This is a pointwise necessary condition for the stated thermal model. No novelty claim is made.

The gate propagates the smallest and largest possible next probability through the logit slope inequality and intersects that interval with the next measurement interval. Both maps are monotonic. The retained interval equals the reachable set under the slope constraint in exact arithmetic. This is a linear-time test, including accumulation of small errors over many points. The implementation uses floating point and a 1e−14 slack on each measured interval. Passing does not establish the existence of a physical underlying spectrum. An incorrect operating bias or swapped channel labels can pass. Verify the control scans independently.
