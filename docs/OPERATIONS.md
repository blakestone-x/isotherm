# Local service, verification and recovery

## Operator sequence

The application has no remote services. Run from a trusted unpacked workbench with its offline environment activated. Keep it off shared machines. Place all real customer data on a separate encrypted volume. See MEASURED.md before working with any declared observations. The browser accepts synthetic cases only.

1. Run `python -m lab serve`. Use the printed IPv4 address. The initial page creates an isolated lab and replays the clean synthetic case. A second independent browser profile opens a different lab. Use Ctrl+C to stop.
2. The default eight-hour session is not renewable. To find a project after expiry run `python -m lab inventory` as the trusted OS account. Use `python -m lab ticket PROJECT_ID --role owner` to receive a fresh one-use, five-minute local URL to that project. Do not paste tickets into logs or send them anywhere. Use an isolated browser profile for each role. Loading a ticket replaces the current profile's session.
3. For a local reviewer, open a different browser profile with `python -m lab ticket PROJECT_ID --role reviewer`. This is a rehearsal of read, decision and export permissions. The user may inspect the same evidence independently, but the system cannot attest human identity. A synthetic approval changes only the review log. It cannot change scientific support.
4. The API returns progress by polling GET on each run, which reports queued, running, cancelled, failed or completed. The status and review fields remain separate from result.outcome. Use the inbox to inspect stalled work. Stop a job with Cancel. A queued cancellation is final for that attempt. Wait until an interrupted worker exits before resubmitting. Repeated identical successful requests reuse the run in the same trial phase.
5. The default storage directory is .local inside the workbench. Override it by placing `--data /private/path` before the subcommand, consistently for every command. Only a single process should serve a given directory. Stopping while jobs are active causes the next startup to mark abandoned attempts failed. No scientific failure is automatically retried.

## Verify a report

Use a matching independently trusted installation and a new evidence directory. Never execute code from a customer bundle. Create a fresh local example and repeat the verification. The example signer is disposable.

```sh
python -m lab replay --case clean --out ../example-to-verify
python -m lab verify ../example-to-verify
```

For an original application ZIP, use the same command with the archive path. There is no need to extract it manually.

```sh
python -m lab replay --case clean --zip ../example-to-verify.zip
python -m lab verify ../example-to-verify.zip
```

Use a fresh destination for each replay. A successful verification can report an invalid or inconclusive scientific outcome. Review the outcome and reasons separately. ZIP intake is limited to the original workbench format with at most 256 files and 160 MiB of expanded payload. Unexpected paths, duplicate files, links and encrypted members are rejected. Allow up to 280 MiB of private temporary storage for ZIP staging and the input snapshot combined. Keep any separately recorded archive SHA-256 to identify the original container. The signature covers the manifest of files, not the ZIP compression metadata.

The command checks the closed file set, Ed25519 signature, record identity, input hashes, review bindings, optional revealed custody chain, exact recorded runtime and source fingerprint. It fits again and compares the entire JSON tree, with relative 1e-9 or absolute 1e-10 tolerance for floats. A machine may produce different low-order digits or a different iteration count. A mismatch stops the check. Investigate before review. This software tolerance is separate from the 0.0001 normalized direct-solver acceptance limit.

A signature covers the publisher's bytes. The verifier also checks whether those bytes agree with this installation and the recorded run. It compares every supplied source file and the dependency lock with the trusted release, checks the model policy and acquisition identity, verifies the transformation against intake and rebuilds the PDF from the checked result and review log. A substituted source copy, contradictory report or unsupported approval fails even if someone signs the changed manifest. Keep the original export intact, including line endings and PDF metadata. Re-saving the PDF in a viewer creates a different file.

Verification uses temporary disk space for a private copy of the authenticated inputs, up to about 120 MiB for a maximum-size scan. Choose access-controlled temporary storage. Treat both the original directory and installed release as read-only during verification. Use a matching release for old exports because source and runtime mismatches stop verification.

An included key alone gives no identity guarantee. Pin a fingerprint provided by a trusted administrator through a separate authenticated channel. Retain the original receipt outside the export to identify a wholly replaced bundle. A self-consistent local review history cannot prove that older decisions were never omitted. If the opened trial is included, the verifier checks the full four-step demo chain against the run and its prediction. Verify expected trial receipts and signer identities independently before relying on the order of events.

For a new local export, an administrator can obtain the service's public fingerprint independently of the ZIP. From the workbench with the offline environment active run the following against the trusted data directory after the first export.

```sh
python - <<'PY'
import hashlib
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
k = Ed25519PrivateKey.from_private_bytes(Path(".local/export.key").read_bytes())
print(hashlib.sha256(k.public_key().public_bytes_raw()).hexdigest())
PY
```

Never share the key file. Review the inputs against independently preserved records. Check the benchmark mode count, energy units, gain sign, assumed heat links and missing controls. Retain a copy of the digest and record contrary evidence in the review note. The separate blind custody procedure uses its own authenticated trust roots.

## Recovery drill

Choose new, access-restricted sibling directories. Stop the server first. Never use a live database file copy. Verify backup provenance separately, as its manifest is unsigned.

```sh
umask 077
python -m lab --data /private/current backup /private/snapshot
python -m lab --data /private/restored restore /private/snapshot
python -m lab --data /private/restored inventory
python -m lab --data /private/restored serve
```

Restore discards sessions. Use an inventory ID and an owner ticket to reopen a restored project. Preserve the old instance and restore the same authenticated backup into another fresh directory to roll back. Tests cover version 1 opening again, refusal of an unknown schema, rollback to a v1 snapshot, concurrent maintenance rejection, session removal and changed backups. No schema upgrade from an earlier production release exists yet.

## Support and monitoring

Use the inbox for status and the host's disk and memory monitors. Keep enough space for the 512 MiB per-project object quota, job scratch copies, exports, WAL and recovery copies. A single one-million-row JSON request can require many times the scan size in memory. Run large cases serially. No external alerts are configured. The service does not log HTTP requests. Treat console errors, screenshots and filesystem paths as confidential.

| Symptom | Operator response |
| --- | --- |
| Unavailable session or denied route | Verify loopback, port, project and assigned role. Use a new ticket if needed. Never relax Host or proxy checks. |
| Import failed | Keep raw bytes intact. Inspect the reported lines, acquisition direction, dates, energy axis, sample error and phase. Reacquire or create an explicitly identified corrected version. |
| Worker crash or timeout | Preserve the run ID, idle other workloads, inspect disk and available memory. Check runtime, source and input checksums. Retry once only after correcting a transient fault. |
| Digest, signature or blind chain mismatch | Quarantine the copy, withhold approval, compare with independent receipts and restore trusted originals in a separate directory. Never regenerate a primary prediction to resolve a mismatch. |
| Suspected disclosure or wrong inference | Stop processing, protect evidence, follow the data owner's incident process and reassess affected reports. Clear trust in compromised keys before resuming. |
