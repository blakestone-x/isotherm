# Single-analyst acquisition audit

The application and its browser API remain synthetic only. This separate, opt-in CLI checks an existing electronic scan against a declared measurement record on one trusted computer. It has no sessions, network listener, equipment control, shared catalog, reviewer role or capability to approve a device. Its top-level decision is always withheld. An eligible input may optionally yield a **conditional** model calculation. Neither the metadata nor a successful calculation verifies that a measurement occurred.

The acceptance tests use temporary, explicitly fake instrument and calibration payloads with synthetic scans. No laboratory acquisition has been evaluated. Opaque files with consistent hashes can pass even if their contents prove nothing. Never infer calibration accuracy, leakage, efficiency, confidence coverage or a positive device decision from this workflow.

## Before using private inputs

Use a separately verified installation with the pinned runtime. Work as one authorized person on a restricted workstation with encrypted storage, no syncing and a controlled backup policy. Obtain permission from the data owner before processing, retaining or copying records. Use pseudonymous filenames since process arguments and shell history may be visible. Keep the data, outputs and logs outside the source tree and synthetic catalog. Do not include held-out observations. This audit has no blinding mechanism.

Start with a copy of each original file on protected storage. Keep the originals immutable. Run commands from the workbench root after activating the offline environment. Choose an existing private parent directory for new outputs. The commands below use example paths.

## Five required files

| Flag | File and required contents |
| --- | --- |
| `--manifest` | UTF-8 JSON up to 32 KiB following `reference/research/intake/scan.schema.json` and the corresponding README. Use the archived `thermal-scan/1` contract with `source` set to `measured`. Include exact, distinct lowercase SHA-256 digests for the scan, original instrument file and calibration evidence. |
| `--scan` | Pre-normalized UTF-8 CSV up to 16 MiB and 100,000 samples. Exactly `offset_uev,t_norm,r_norm` in one ascending, uniform, unmasked sweep. No sorting, clipping, gap filling or gate voltage conversion. |
| `--raw` | Original instrument output, up to 64 MiB. The bytes are hashed, never executed or deserialized. |
| `--evidence` | Separate calibration and processing record up to 64 MiB. Include gain, sign, axis calibration, independent thermometry, conversion steps, applied drive verification, drift and the simultaneous error budget. Only its byte identity is checked. A human reviewer must inspect its contents separately. |
| `--settings` | A completed `offline-dc/1` worksheet up to 32 KiB. Its `manifest_sha256` binds it to the exact acquisition manifest. Regenerate it if the manifest changes. |

The model requires conductance in e²/h, one spin-resolved external channel per lead and energy offsets in µeV relative to the Fermi crossing. t routes C,B toward H,A. r routes H,A toward C,B. The calibration is 8 mK, target reservoirs are 16 and 32 mK and normalized bias is 1.28. Cover both ±40 kBT_c endpoints. The input allowance including grid interpolation must be at most 0.001. The same necessary thermal-slope check catches the contradictory line 602 in the deceptive test. None of these tests authenticates the raw-to-scan transformation.

## Prepare the sidecar

Generate a private worksheet with shell no-clobber protection. Use a new filename.

```sh
umask 077
set -C
python -m pilot.audit template --manifest /private/input/acquisition.json > /private/input/settings.json
```

The worksheet includes **profile requirements** and deliberately incomplete fields. Check each prefilled value against the acquisition evidence. Never change an instrument reading to match the worksheet. Stop if an assumption is unsupported. No values are inferred from the width of a scan.

- Supply the lab, project, analyst, cooldown, calibration and independent thermometer identifiers. The device, run, normalization and instrument IDs must match the acquisition manifest. Use 1–80 alphanumeric characters with dots, underscores or dashes allowed after the first character.
- Enter `timestamp`, `calibrated_at` and `calibration_expires` in UTC using YYYY-MM-DDTHH:MM:SSZ. The start is inclusive and expiry exclusive at acquisition time.
- Require independently measured electron temperature at 8 mK. Supply positive `stage_mK` separately. An assumed or width-derived temperature blocks analysis. Only direct, calibrated energy is supported. The inapplicable lever arm stays null. Supply the positive `step_uev` from the acquisition plan.
- Only settled DC at the zero-amplitude limit is admitted. The sweep-rate and frequency fields are zero for this profile. Enter a nonnegative detector `time_constant_s`, positive gain and divider magnitudes and sign +1 or −1. Any finite excitation, lock-in harmonic, unknown phase, nonzero sweep rate or claim of correction to zero is outside scope.
- Record the positive conversion factors that were applied upstream. Describe normalization in `normalization_reason` using 1–200 printable ASCII characters. Include a nonnegative `drift_abs` no larger than the uniform absolute error in the manifest. This audit does not apply gains, offsets, sign changes, leakage fits or other corrections.
- Fill every field in the two origin maps. Use `measured`, `inferred` or `assumed` for each sidecar and manifest value respectively. The settings for electron and stage temperature, calibration temperature in the manifest, and drive in both records require measured evidence. These labels are declarations. The software does not interpret certificates or infer reliability from the labels.

## Run and verify

The default verifies intake alone. It omits all five source files, the raw display traces, and the sample-level influence table from the export. The restricted bundle still contains private hashes, derived parameters and diagnostics. Protect the entire directory.

```sh
python -m pilot.audit assess \
  --manifest /private/input/acquisition.json --settings /private/input/settings.json \
  --scan /private/input/scan.csv --raw /private/input/instrument.bin \
  --evidence /private/input/calibration.bin --out /private/results/audit-01
```

Add `--fit` to request nonlinear analysis after all gates pass. Add `--include-inputs` **only with explicit data-owner permission** to copy all five files into the new folder and retain detailed row diagnostics for a requested fit. These switches are independent. The destination must be new and its parent must exist. No other destination is used. A blocked acquisition returns exit code 2 with the reason, line references where applicable and the next check. It creates no evidence folder. Use a new version with a documented correction and new digests after resolving a discrepancy.

The output includes `finding.json`, `report.pdf`, `verification.log`, `REPLAY.txt` and a closed list of hashes in `manifest.json`. The JSON distinguishes device support from the nested conditional model and retains numerical diagnostics, candidate fits and refits. The gate is pinned to its SHA-256 after adapting its reference path to this repository. A source revision covers the audit, validator, parser, model and dependency lock. Exact source files, input hashes, environment versions and ordered little-endian float64 sample digest are identified in the JSON. Keep the trusted release separately.

Retain the printed `manifest_sha256` independently. Replace HASH below with that value. The verify command enforces the exact file list and hashes. Replay checks the source and environment and runs the calculation again, requiring the exact canonical finding. A changed CPU, library or reduction order may fail exact replay and requires investigation. A matching hash verifies consistency only. This unsigned process does not prove identity, chronology or human approval.

```sh
python -m pilot.audit verify /private/results/audit-01 --pin HASH
python -m pilot.audit replay /private/results/audit-01 --pin HASH \
  --manifest /private/input/acquisition.json --settings /private/input/settings.json \
  --scan /private/input/scan.csv --raw /private/input/instrument.bin \
  --evidence /private/input/calibration.bin
```

For an authorized full bundle, omit all five input flags when replaying. Never run code from a supplied bundle. Retain or remove results, original copies and backups under the lab's agreed retention rules. This CLI offers neither automatic destruction nor shared access control.

## What to challenge next

Independently verify the conversion, polarities, thermometry, channel counts and evidence of zero drive. Repeat at lower rate, in both directions, under bias and with independently known temperature. Measure thermal leakage at both islands and compare a precommitted prediction against independently recorded load current before considering a device inference. The illustrative heat law does not supply this evidence.

To exercise the temporary fake-data tests locally, run `python -m unittest -v tests.test_pilot_audit`.
