# Blinded electrical power pilot

**Status**  Private rehearsal, synthetic tests only. The browser runs a one-case exercise. The offline command line implements custody for a frozen list of predictions. Neither mode certifies the equipment, independently verifies a person’s identity or qualifies a measured deployment. The analysis service in this release accepts synthetic scans only. The custody tool works on numeric records and digests. A real pilot requires a separate measured-input review and authorization.

## What the demonstration proves

Open **Blind pilot** after running a reference scan. Record the displayed commitment and retain a copy of the prediction receipt before revealing. Only the signed forecast or an abstention can unlock the reveal step. The revealed observation is a random training value from 22 to 26 aW, with an assumed 0.1 aW error. It has no physical relationship to the selected scan. The single-channel threshold uses the reference coefficient and 16 mK temperature difference. The exercise assigns zero minutes to the automatic witness. A score from this exercise has no scientific meaning.

The local demonstration simulates three roles on the same computer. Signing keys and the opening are accessible to its operating system owner. The API withholds them. Use separate hosts and actual independent reviewers before relying on blinding. Never transfer the entire demo directory. The two public verification files after release are `roots.json` and `revealed.json` within the project's trials directory. The remaining files include secrets.

## Freeze the study before viewing outcomes

1. **Decision.** At a specified load, should the lab repeat an electrical scan before acting on a predicted power comparison? Use independently measured signed current and voltage for delivered load power in attowatts. Lock conventions, synchronization, amplifier offsets, uncertainties, channel counts, threshold and valid topology in a signed protocol. Total hot heat, heat-engine efficiency, open-circuit voltage and short-circuit current require different tests. The command line scores power only.
2. **Population.** Reserve at least two pseudonymous devices and two distinct cooldowns apiece, separate from all development devices and cooldowns. The program checks those identifiers. The custodian verifies their actual independence against laboratory records. Keep all repeats and controls in their assigned group. Avoid filenames, timestamps and acquisition order leaking the target. Preserve the identity mapping on the custodian’s machine.
3. **Inputs.** Collect unprocessed scans with a common calibrated energy axis, both sweep directions and rates, normalization, lever arm, gain, polarity, phase, divider, excitation, filter settings, independent electron thermometry, time-stamped calibration and leakage measurements. Retain complex harmonic traces where available. Compare zero-drive controls with stepped drive, bias reversal and independent thermometer readings. Include missing calibration, swapped channels, a damaged scan and a temperature ambiguity. Lock expected control responses separately.
4. **Comparators.** Freeze the lab’s own procedure and an expert fit of thermally convolved transmission curves using separate development data. Require the same input access, mode accounting, sign, power units, and decision threshold. Keep comparator outputs, reviewer records, direct measurements and outcome uncertainty under custody. Bind the frozen comparator files, case ledger, preselected tolerances, method versions, allowed exclusions and missing-data treatment into the protocol hash.
5. **Precommit.** Independently choose an absolute error limit in aW, a defensible uncertainty method, and what would constitute a wrong decision. Require every scheduled row, including exclusions and failures. A prediction interval that touches the threshold is rejected. Submit an explicit abstention instead. No sensitivity sweep is a guaranteed interval. A point estimate without an interval cannot establish uncertainty coverage. Require the reviewer to compare each run digest against the original report, independently replay supporting analyses, challenge assumptions, and retain the signed receipt before release.
6. **Release.** The independent custodian opens the original observations against the witnessed prediction. An independent observer retains the full sequence of receipt digests. Analyze only the initial forecast as primary. Any later fit is exploratory, including a changed exclusion rule or calibration choice. Freeze a new trial on fresh devices for any revised primary claim.

## Run a complete rehearsal

For a one-command test with temporary signing keys and synthetic files, run the following from the application directory.

```bash
python -m unittest -v tests.test_blind.Pilot.test_cli_encrypted_keys_and_journal_rejection
```

The full rehearsal below lets a reviewer inspect each receipt. Its four invented cases yield two predictions, one abstention and one exclusion. One prediction gets the direction wrong and one band covers the target. The paired median absolute errors are 1.55 aW for the intentionally poor workbench forecasts, 0.70 aW for the mock lab workflow and 0.20 aW for the mock fit. All values are fixtures designed to demonstrate failure reporting.

Run from the application directory with its dependencies active. Use a private scratch directory outside the source repository. Use a filesystem with local hard-link support. The following is a single-host rehearsal. In separate custody, each role generates and retains only its own private key. Exchange public keys through an authenticated out-of-band process. Verify all three key IDs and the trust fingerprint independently. Do not accept a trust file solely because it came with a result.

```bash
umask 077
D=$(mktemp -d)
python -m lab.blind example "$D/input"
python -m lab.blind keygen "$D/c.key" "$D/c.pub"
python -m lab.blind keygen "$D/a.key" "$D/a.pub"
python -m lab.blind keygen "$D/r.key" "$D/r.pub"
python -m lab.blind trust "$D/c.pub" "$D/a.pub" "$D/r.pub" "$D/roots.json"
python -m lab.blind seal "$D/roots.json" "$D/c.key" "$D/input/plan.json" "$D/input/observations.json" "$D/vault"
```

The example creates transparent practice data to explain the file formats. Actual study participants must keep the observation file, nonce and all private keys out of the analyst’s workspace. Move **only** `vault/sealed.json` from the vault to the analyst. The analyst receives only the approved blinded inputs and the public study plan along with the seal. The analyst checks the initial receipt against the custodian's independently retained copy, then signs the complete forecast list.

```bash
python -m lab.blind verify "$D/roots.json" "$D/vault/sealed.json"
python -m lab.blind predict "$D/roots.json" "$D/a.key" "$D/vault/sealed.json" "$D/input/predictions.json" "$D/forecast.json"
```

The reviewer independently compares the forecast and the retained prediction receipt. At the prompt enter the 64-character `receipt` printed by the prediction command, obtained independently. The value 12.5 is an example review time in minutes. Replace it with recorded reviewer time.

```bash
read -r -p 'Retained prediction receipt > ' P
python -m lab.blind verify "$D/roots.json" "$D/forecast.json" --expected "$P"
python -m lab.blind witness "$D/roots.json" "$D/r.key" "$D/forecast.json" "$P" 12.5 "$D/witness.json"
```

The custodian pins the reviewer's independent receipt and checks the exact study seal. Authorize release to the agreed audience before transferring opened data. The final review compares `receipts` at indices 1 and 2 with the retained prediction and witness digests. Index 0 identifies the initial seal. Index 3 identifies the release.

```bash
read -r -p 'Retained witness receipt > ' W
python -m lab.blind unblind "$D/roots.json" "$D/c.key" "$D/vault" "$D/witness.json" "$W" "$D/open.json"
read -r -p 'Retained release receipt > ' R
python -m lab.blind verify "$D/roots.json" "$D/open.json" --expected "$R"
python -m lab.blind predict "$D/roots.json" "$D/a.key" "$D/open.json" "$D/input/predictions.json" "$D/exploratory.json"
```

A new prediction on a revealed chain adds a signed exploratory record. The primary score remains fixed. The commands use encrypted PKCS#8 keys with interactive passphrases. Every key has an adjacent private `.records` directory. The CLI records each primary stage once per trial and refuses overwrite. If export fails after journaling, recover the original matching signed record from the journal. Do not rerun with a replacement key or discard the journal.

## File contract

Use UTF-8 JSON with unique fields. `example` generates the exact accepted shapes. Fingerprints and artifact digests are lowercase SHA-256 hex. Keep pseudonyms free of personal information. There are at most 2,000 cases and each JSON file must fit in 16 MiB. The signed envelope is `isotherm.blind/1`.

| Input | Requirements |
| --- | --- |
| plan.json | Unique trial ID, profile `holdout`, declared `evidence_class` of `synthetic` or `reported-measurement`, protocol digest, positive error limit, development groups, ordered cases with ID, device, cooldown, blinded input digest and matched positive elastic power in aW. |
| observations.json | Ordered array of case ID, direct power and absolute error, lab and fitted baseline powers, prior assessment of avoidable rerun, and digest of source evidence. A missing direct measurement requires null power and null error. Missing comparators and rerun assessment use null. |
| predictions.json | Ordered array of case ID, run ID, exact result digest, decision, explanatory reason, power and optional interval in aW. Use `predict`, `abstain`, `exclude` or `fail`. Only `predict` carries numeric power. Use a digest of the rejection record if no solve was possible. |
| roots.json | Three distinct public keys assigned to custodian, analyst and reviewer, retired public keys and revoked key IDs. Recheck the externally approved fingerprint at every stage. |

The example digests stand for synthetic inputs. The offline tool checks the format and signed binding of the provided digests. The reviewer must compare them with the actual files and reproduce the scientific analysis. For a workbench run the digest binds the encoded run specification followed by the result bytes. Use the exported run digest. Use the original bytes for protocol and source artifact hashes.

## Custody limits and rotation

The custodian commits to the version, plan, ordered observations and a secret 256-bit nonce. An Ed25519 signature binds each event to its role, previous signed-event digest and payload. Hashes of signed records use sorted ASCII-escaped compact JSON with finite numbers as implemented by `canonical`. Preserve numeric types across transfers. Witness signatures establish event order conditional on key custody and honest release. Signed workstation times are untrusted. Collusion, advance disclosure, cloned keys, reset journals and a rewritten trust file require independent controls. Retain receipts outside the participating systems to detect substitution or truncation.

Rotate between trials. Authenticate the replacement key and distribute a separately approved trust file. A usual verifier rejects retired keys. To verify a historical chain, provide its previously retained tip and `--archive`. Revocation rejects a key even in that mode. Stop an in-progress study on suspected compromise. Preserve all branches for investigation. Never silently re-sign the original trial.

```bash
python -m lab.blind keygen "$D/a2.key" "$D/a2.pub"
python -m lab.blind rotate "$D/roots.json" analyst "$D/a2.pub" "$D/new-roots.json"
python -m lab.blind verify "$D/new-roots.json" "$D/open.json" --archive --expected "$R"
read -r -p 'Verified compromised key ID > ' K
python -m lab.blind revoke "$D/new-roots.json" "$K" "$D/revoked-roots.json"
```

Keep each host and backups encrypted, including the vault and journals, which contain plaintext records. Keep passphrases separate. Apply the agreed retention window and destruction procedure to every copy. There is no network time service, hardware key isolation, shared identity provider or independent key registrar in this release.

## Read the score responsibly

The verifier returns the full denominator, predictions, abstentions, exclusions, failures, missing truth, signed per-case errors, errors beyond the frozen tolerance, direction errors against resolved truth, and interval coverage counts. Divide `covered` by `bands_scored` only if that denominator is positive. Coverage counts a direct point within a supplied band. The direct measurement error is used to suppress unresolved directional labels. These counts provide no population confidence guarantee. The paired median absolute errors use only rows with both comparator values, a primary estimate and observed power. Report the paired count and all missing comparisons. Reviewer minutes are entered for the complete review. The custodian assesses which reruns were avoidable. Verify savings separately. Track matched lab review time, actual repeat decisions and operator hours separately.
