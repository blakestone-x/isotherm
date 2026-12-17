"""Version 1 blinded, offline electrical power comparison. See docs/PILOT.md.

Only public, validated fields enter the seal. The observation file and the
random opening remain with the custodian until an independent witness signs.
No network or shared identity assumptions are hidden in this module.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import math
import os
import re
import secrets
import statistics
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

VERSION = "isotherm.blind/1"
ROLES = ("custodian", "analyst", "reviewer")
STAGES = ("sealed", "committed", "witnessed", "revealed")
SIGNERS = dict(zip(STAGES, (*ROLES, "custodian")), exploratory="analyst")
MAX_BYTES = 16 * 1024 * 1024
DEMO_ELASTIC_AW = 0.316346711370206 * (1.380649e-23 * 0.016)**2 / 6.62607015e-34 * 1e18


class ProtocolError(ValueError):
    """Fixed operator guidance, without customer data or local paths."""


def _need(test, message="Invalid record"):
    if not test:
        raise ProtocolError(message)


def _unique(items):
    fields = dict(items)
    _need(len(fields) == len(items), "Repeated JSON field")
    return fields


def _read(path):
    with Path(path).open("rb") as src:
        data = src.read(MAX_BYTES + 1)
    _need(len(data) <= MAX_BYTES, "Record too large")
    return json.loads(data.decode("utf8"), object_pairs_hook=_unique)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False,
                      ensure_ascii=True).encode("ascii")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _write(path, data):
    """Install complete bytes once, including on competing local writers."""
    path = Path(path)
    _need(len(data) <= MAX_BYTES, "Record too large")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        try:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
            fh.close()
            os.link(fh.name, path)
        finally:
            os.unlink(fh.name)


def _save(path, value):
    _write(path, canonical(value) + b"\n")


def _exact(item, fields):
    _need(isinstance(item, dict) and set(item) == set(fields.split()), "Wrong fields")


def _hex(value, n=64):
    _need(isinstance(value, str) and re.fullmatch("[0-9a-f]{%d}" % n, value), "Invalid hex digest")


def _id(value):
    _need(isinstance(value, str) and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}", value),
          "Use pseudonymous identifiers")


def _num(value):
    _need(type(value) in (float, int) and abs(value) < 1e100 and math.isfinite(value),
          "Expected finite number")
    return value


def _public(key):
    return key.public_key().public_bytes_raw().hex()


def _trust(roots):
    _exact(roots, "schema active retired revoked")
    _need(roots["schema"] == VERSION)
    _exact(roots["active"], " ".join(ROLES))
    _need(isinstance(roots["retired"], dict) and isinstance(roots["revoked"], list))
    seen = set()
    pairs = list(roots["active"].items()) + [(r, k) for k, r in roots["retired"].items()]
    for role, pub in pairs:
        _hex(pub)
        _need(pub not in seen and role in ROLES, "Use distinct keys, one per role")
        seen.add(pub)
    for kid in roots["revoked"]:
        _hex(kid)
    _need(set(roots["revoked"]) <= {digest(p) for p in seen}, "Unknown key ID")
    return roots


def trust(public_keys):
    return _trust(dict(schema=VERSION, active=dict(public_keys), retired={}, revoked=[]))


def rotate(roots, role, replacement):
    """Retired keys are accepted only with an externally pinned historical receipt."""
    _trust(roots)
    _need(role in ROLES)
    return _trust(dict(roots, active={**roots["active"], role: replacement},
                       retired={**roots["retired"], roots["active"][role]: role}))


def revoke(roots, kid):
    return _trust(dict(roots, revoked=sorted(set(roots["revoked"] + [kid]))))


def _check_plan(plan):
    _exact(plan, "trial profile evidence_class protocol_sha256 error_limit_aw cases training_devices training_cooldowns")
    _id(plan["trial"])
    _hex(plan["protocol_sha256"])
    _need(plan["profile"] in ("synthetic-demo", "holdout"))
    _need(plan["evidence_class"] in ("synthetic", "reported-measurement"))
    _need(plan["profile"] != "synthetic-demo" or plan["evidence_class"] == "synthetic")
    _need(_num(plan["error_limit_aw"]) > 0)
    cases = plan["cases"]
    _need(isinstance(cases, list) and 1 <= len(cases) <= 2000)
    for name in ("training_devices", "training_cooldowns"):
        _need(isinstance(plan[name], list))
        for item in plan[name]:
            _id(item)
    groups, owners, ids = {}, {}, []
    for c in cases:
        _exact(c, "id device cooldown input_sha256 elastic_aw")
        for name in ("id", "device", "cooldown"):
            _id(c[name])
        _hex(c["input_sha256"])
        _need(_num(c["elastic_aw"]) > 0)
        _need(c["device"] not in plan["training_devices"]
              and c["cooldown"] not in plan["training_cooldowns"], "Development overlap")
        _need(owners.setdefault(c["cooldown"], c["device"]) == c["device"],
              "Use independent, uniquely coded cooldowns for each device")
        groups.setdefault(c["device"], set()).add(c["cooldown"])
        ids.append(c["id"])
    _need(len(set(ids)) == len(ids), "Duplicate case")
    if plan["profile"] == "holdout":
        _need(len(groups) >= 2 and min(map(len, groups.values())) >= 2,
              "Require at least two test devices with two cooldowns each")


def _rows(plan, rows, predictions):
    _need(isinstance(rows, list) and len(rows) == len(plan["cases"]), "Include every planned case")
    for case, row in zip(plan["cases"], rows, strict=True):
        if predictions:
            _exact(row, "id run_id digest power_aw interval_aw decision reason")
            _id(row["run_id"])
            _hex(row["digest"])
            _need(isinstance(row["reason"], str) and 0 < len(row["reason"].strip()) <= 512)
            _need(row["decision"] in ("predict", "abstain", "exclude", "fail"))
            if row["decision"] == "predict":
                p = _num(row["power_aw"])
                band = row["interval_aw"]
                _need(p != case["elastic_aw"], "At decision threshold, abstain")
                if band is not None:
                    _need(isinstance(band, list) and len(band) == 2)
                    _need(_num(band[0]) <= p <= _num(band[1]))
                    _need(not band[0] <= case["elastic_aw"] <= band[1],
                          "Prediction band touches the threshold, abstain")
            else:
                _need(row["power_aw"] is None and row["interval_aw"] is None)
        else:
            _exact(row, "id power_aw error_aw lab_aw fitted_aw avoidable_rerun raw_sha256")
            _hex(row["raw_sha256"])
            _need(type(row["avoidable_rerun"]) is bool or row["avoidable_rerun"] is None)
            for name in ("power_aw", "lab_aw", "fitted_aw"):
                if row[name] is not None:
                    _num(row[name])
            if row["power_aw"] is None:
                _need(row["error_aw"] is None)
            else:
                _need(_num(row["error_aw"]) >= 0)
        _need(row["id"] == case["id"], "Case order or identity mismatch")


def _opening(plan, observations, nonce):
    return digest([VERSION, "observations", plan, observations, nonce])


def seal(roots, key, plan, observations):
    _check_plan(plan)
    _rows(plan, observations, False)
    nonce = secrets.token_hex(32)
    secret = {"observations": observations, "nonce": nonce}
    body = {"plan": plan, "commitment": _opening(plan, observations, nonce)}
    return _append(roots, key, [], "sealed", body), secret


def _check_body(stage, body, chain):
    if stage == "sealed":
        _exact(body, "plan commitment")
        _hex(body["commitment"])
        _check_plan(body["plan"])
        return
    seal_body = chain[0]["body"]
    plan = seal_body["plan"]
    if stage in ("committed", "exploratory"):
        _exact(body, "predictions")
        _rows(plan, body["predictions"], True)
    elif stage == "witnessed":
        _exact(body, "prediction_receipt review_minutes")
        _need(body["prediction_receipt"] == digest(chain[1]), "Reviewed a different prediction")
        _need(_num(body["review_minutes"]) >= 0)
    else:
        _exact(body, "observations nonce")
        _hex(body["nonce"])
        _rows(plan, body["observations"], False)
        _need(_opening(plan, **body) == seal_body["commitment"], "Observations differ from seal")


def verify(roots, chain, expected=None, archive=False):
    """Validate every role and link. An external tip pin also catches truncation."""
    _trust(roots)
    _need(isinstance(chain, list) and 1 <= len(chain) <= 64, "Invalid chain length")
    _need(not archive or expected is not None, "Pin an archived receipt")
    if expected is not None:
        _need(digest(chain[-1]) == expected, "Receipt mismatch")
    prev = None
    for i, event in enumerate(chain):
        _exact(event, "schema stage previous utc kid body signature")
        stage = STAGES[i] if i < len(STAGES) else "exploratory"
        _need(event["schema"] == VERSION and event["stage"] == stage and event["previous"] == prev,
              "Stage or previous event mismatch")
        _hex(event["kid"])
        _hex(event["signature"], 128)
        _need(event["kid"] not in roots["revoked"], "Revoked signer")
        role = SIGNERS[stage]
        keys = [roots["active"][role]]
        if archive:
            keys.extend(k for k, r in roots["retired"].items() if r == role)
        pub = next((k for k in keys if digest(k) == event["kid"]), None)
        _need(pub, "Signer role is untrusted or retired")
        data = dict(event)
        signature = bytes.fromhex(data.pop("signature"))
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub)).verify(signature, canonical(data))
        except InvalidSignature as exc:
            raise ProtocolError("Signature mismatch") from exc
        _check_body(stage, event["body"], chain)
        prev = digest(event)
    return prev


def _append(roots, key, chain, stage, body):
    prev = verify(roots, chain) if chain else None
    _need(len(chain) == STAGES.index(stage) if stage in STAGES else len(chain) >= 4,
          "Out-of-order transition")
    _check_body(stage, body, chain)
    event = dict(schema=VERSION, stage=stage, previous=prev, utc=datetime.now(timezone.utc).isoformat(),
                 kid=digest(_public(key)), body=body)
    event["signature"] = key.sign(canonical(event)).hex()
    result = chain + [event]
    verify(roots, result)
    return result


def predict(roots, key, chain, predictions):
    stage = "exploratory" if len(chain) >= 4 else "committed"
    return _append(roots, key, chain, stage, dict(predictions=predictions))


def witness(roots, key, chain, receipt, minutes):
    verify(roots, chain, receipt)
    return _append(roots, key, chain, "witnessed",
                   dict(prediction_receipt=receipt, review_minutes=minutes))


def unblind(roots, key, sealed, chain, receipt, secret):
    _need(sealed == chain[:1], "Wrong initial seal")
    verify(roots, chain, receipt)
    return _append(roots, key, chain, "revealed", secret)


def score(roots, chain, expected=None, archive=False):
    """Only the committed prediction counts, even after exploratory runs."""
    verify(roots, chain, expected, archive)
    _need(len(chain) >= 4, "Still sealed")
    plan = chain[0]["body"]["plan"]
    predictions = chain[1]["body"]["predictions"]
    observations = chain[3]["body"]["observations"]
    metrics = {k: [] for k in ("workbench", "lab", "fitted")}
    counts = Counter(p["decision"] for p in predictions)
    rows = []
    for c, p, o in zip(plan["cases"], predictions, observations, strict=True):
        target, est = o["power_aw"], p["power_aw"]
        row = dict(id=c["id"], device=c["device"], cooldown=c["cooldown"], decision=p["decision"])
        if o["avoidable_rerun"] is not None:
            counts["reruns_assessed"] += 1
            counts["avoidable_reruns"] += int(o["avoidable_rerun"])
        if target is None:
            counts["missing_truth"] += 1
        elif est is not None:
            row["error_aw"] = est - target
            counts["evaluated"] += 1
            counts["outside_limit"] += int(abs(est-target) > plan["error_limit_aw"])
            band = p["interval_aw"]
            if band is not None:
                counts["bands_scored"] += 1
                counts["covered"] += int(band[0] <= target <= band[1])
            threshold = c["elastic_aw"]
            if abs(target - threshold) > o["error_aw"]:
                counts["resolved_truth"] += 1
                row["wrong_direction"] = (est > threshold) != (target > threshold)
                counts["wrong_direction"] += int(row["wrong_direction"])
            if o["lab_aw"] is not None and o["fitted_aw"] is not None:
                for method, val in zip(metrics, [est, o["lab_aw"], o["fitted_aw"]]):
                    metrics[method].append(abs(val-target))
        rows.append(row)
    names = ("predict abstain exclude fail missing_truth evaluated outside_limit bands_scored "
             "covered resolved_truth wrong_direction reruns_assessed avoidable_reruns").split()
    return dict(total=len(predictions), counts={k: counts[k] for k in names}, rows=rows,
                review_minutes=chain[2]["body"]["review_minutes"],
                paired_n=len(metrics["lab"]), exploratory_runs=len(chain)-4,
                paired_median_absolute_error_aw={k: statistics.median(v) if v else None
                                                 for k, v in metrics.items()})


# Loopback training exercise. A single machine simulates the three roles.
# Production use must keep vault bytes and signing secrets on separate hosts.
def _demo_init(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (path / "roots.json").is_file():
        return
    keys = {role: Ed25519PrivateKey.generate() for role in ROLES}
    roots = trust({r: _public(k) for r, k in keys.items()})
    plan = dict(trial=secrets.token_hex(16), profile="synthetic-demo", evidence_class="synthetic",
                protocol_sha256=digest("Synthetic exercise, one unknown load power"),
                error_limit_aw=1.0, training_devices=[], training_cooldowns=[],
                cases=[dict(id="demo", device="demo", cooldown="C01",
                            input_sha256=digest("user-selected demo run"), elastic_aw=DEMO_ELASTIC_AW)])
    # Opaque random observation, not a physical measurement of any selected run.
    obs = [dict(id="demo", power_aw=(22000 + secrets.randbelow(4001))/1000,
                error_aw=0.1, lab_aw=None, fitted_aw=None, avoidable_rerun=None,
                raw_sha256=digest("No measurement, simulated local exercise"))]
    chain, secret = seal(roots, keys["custodian"], plan, obs)
    for role, key in keys.items():
        _write(path / (role + ".key"), key.private_bytes_raw())
    _save(path / "private.json", secret)
    _save(path / "sealed.json", chain)
    _save(path / "roots.json", roots)


def _demo_key(path, role):
    return Ed25519PrivateKey.from_private_bytes((path / (role + ".key")).read_bytes())


def _demo(path):
    _demo_init(path)
    roots = _read(path / "roots.json")
    chain = _read(path / "sealed.json")
    verify(roots, chain)
    _need(len(chain) == 1 and chain[0]["body"]["plan"]["profile"] == "synthetic-demo")
    for stage, length in (("committed", 2), ("revealed", 4)):
        file = path / (stage + ".json")
        if file.exists():
            newer = _read(file)
            verify(roots, newer)
            _need(len(newer) == length and newer[:len(chain)] == chain
                  and len(chain) == (1 if length == 2 else 2), "Broken demo chain")
            chain = newer
    return roots, chain


def status(path: Path) -> dict:
    """Never read or serialize the opening before unblinding."""
    roots, chain = _demo(Path(path))
    return dict(phase=chain[-1]["stage"], commitment=chain[0]["body"]["commitment"],
                prediction=chain[1]["body"]["predictions"][0] if len(chain) >= 2 else None,
                observation=chain[3]["body"]["observations"][0] if len(chain) >= 4 else None,
                verified=True, receipt=digest(chain[-1]), receipts=[digest(e) for e in chain],
                score=score(roots, chain) if len(chain) == 4 else None,
                scope="Local synthetic exercise. Roles simulated. No independent witness.")


def commit(path: Path, run_id: str, digest: str, power_aw: float | None) -> dict:
    path = Path(path)
    roots, chain = _demo(path)
    _need(len(chain) == 1, "Prediction already fixed")
    if power_aw == DEMO_ELASTIC_AW:
        power_aw = None
    decision = "predict" if power_aw is not None else "abstain"
    row = dict(id="demo", run_id=run_id, digest=digest, power_aw=power_aw, interval_aw=None,
               decision=decision, reason="Demonstration of signed prediction custody")
    after = predict(roots, _demo_key(path, "analyst"), chain, [row])
    _save(path / "committed.json", after)
    return status(path)


def reveal(path: Path) -> dict:
    path = Path(path)
    roots, chain = _demo(path)
    _need(len(chain) == 2, "Require one immutable prediction before reveal")
    checked = witness(roots, _demo_key(path, "reviewer"), chain, digest(chain[-1]), 0)
    after = unblind(roots, _demo_key(path, "custodian"), chain[:1], checked,
                    digest(checked[-1]), _read(path / "private.json"))
    _save(path / "revealed.json", after)
    return status(path)


def _record(key_path, chain):
    """Each key's local private journal admits a single primary branch per trial.

    A lost export may be re-created by copying its journal record. No later
    signing action can replace that entry using this interface.
    """
    journal = key_path.parent / (key_path.name + ".records")
    journal.mkdir(mode=0o700, exist_ok=True)
    trial = chain[0]["body"]["plan"]["trial"]
    step = chain[-1]["stage"]
    name = digest([trial, step] if step != "exploratory" else [trial, step, digest(chain[-1])])
    target = journal / (name + ".json")
    try:
        _save(target, chain)
    except FileExistsError as exc:
        raise ProtocolError("Trial stage already signed. Recover the original from the key journal.") from exc


def _load_signer(path):
    password = getpass.getpass("Signing passphrase: ").encode()
    key = serialization.load_pem_private_key(path.read_bytes(), password=password)
    _need(isinstance(key, Ed25519PrivateKey), "Expected Ed25519 signer")
    return key


def _print_result(roots, chain, args):
    expected = getattr(args, "expected", None)
    archive = getattr(args, "archive", False)
    tip = verify(roots, chain, expected, archive)
    report = dict(stage=chain[-1]["stage"], receipt=tip, profile=chain[0]["body"]["plan"]["profile"],
                  evidence_class=chain[0]["body"]["plan"]["evidence_class"],
                  trust_fingerprint=digest(roots), receipts=[digest(event) for event in chain])
    if len(chain) >= 4:
        report["score"] = score(roots, chain, expected, archive)
    print(json.dumps(report, indent=2))


def _example(folder):
    """Create a transparent protocol rehearsal. No scientific evaluation."""
    folder.mkdir(mode=0o700)
    plan = dict(trial="practice-01", profile="holdout", evidence_class="synthetic",
                protocol_sha256=digest("protocol rehearsal"), error_limit_aw=0.5,
                training_devices=["dev0"], training_cooldowns=["train0"], cases=[])
    observations, forecasts = [], []
    for i, decision in enumerate(("predict", "predict", "abstain", "exclude")):
        case = "sample" + str(i)
        plan["cases"].append(dict(id=case, device="dev" + str(i // 2 + 1),
                                  cooldown="test" + str(i), input_sha256=digest(["scan", i]),
                                  elastic_aw=23.3))
        observations.append(dict(id=case, power_aw=24.0 + i, error_aw=0.1, lab_aw=24.7 + i,
                                 fitted_aw=23.8 + i, avoidable_rerun=i == 3, raw_sha256=digest(["obs", i])))
        forecasts.append(dict(id=case, run_id="run" + str(i), digest=digest(["result", i]),
                              power_aw=(24.1, 22.0, None, None)[i],
                              interval_aw=([23.9, 24.3], [21.9, 22.1], None, None)[i],
                              decision=decision, reason="Protocol rehearsal, synthetic only"))
    _save(folder / "plan.json", plan)
    _save(folder / "observations.json", observations)
    _save(folder / "predictions.json", forecasts)


def _cli(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    commands = {
        "example": "folder",
        "keygen": "key public",
        "trust": "custodian analyst reviewer output",
        "rotate": "roots role public output",
        "revoke": "roots kid output",
        "seal": "roots key plan observations vault",
        "predict": "roots key chain predictions output",
        "witness": "roots key chain receipt minutes output",
        "unblind": "roots key vault chain receipt output",
        "verify": "roots chain",
    }
    for command, fields in commands.items():
        sub = subs.add_parser(command)
        for field in fields.split():
            t = float if field == "minutes" else str if field in ("receipt", "role", "kid") else Path
            sub.add_argument(field, type=t)
        if command == "verify":
            sub.add_argument("--expected", help="independently retained tip receipt")
            sub.add_argument("--archive", action="store_true", help="allow retired keys with --expected")
    args = parser.parse_args(argv)
    command = args.command
    if command == "example":
        _example(args.folder)
        return
    if command == "keygen":
        password = getpass.getpass("New signing passphrase: ").encode()
        _need(len(password) >= 14 and password == getpass.getpass("Repeat: ").encode(),
              "Passphrases must match and have at least 14 UTF-8 bytes")
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(password))
        _write(args.key, pem)
        _save(args.public, _public(key))
        print("Key ID", digest(_public(key)))
        return
    if command == "trust":
        roots = trust({r: _read(getattr(args, r)) for r in ROLES})
    else:
        roots = _trust(_read(args.roots))
        if command == "rotate":
            roots = rotate(roots, args.role, _read(args.public))
        if command == "revoke":
            roots = revoke(roots, args.kid)
    if command in ("trust", "rotate", "revoke"):
        _save(args.output, roots)
        print("Trust fingerprint", digest(roots))
        return
    if command == "verify":
        _print_result(roots, _read(args.chain), args)
        return
    key = _load_signer(args.key)
    if command == "seal":
        plan = _read(args.plan)
        _need(isinstance(plan, dict) and plan.get("profile") == "holdout",
              "Only the holdout profile may use offline custody")
        chain, secret = seal(roots, key, plan, _read(args.observations))
        args.vault.mkdir(mode=0o700)
        _save(args.vault / "private.json", secret)
        output = args.vault / "sealed.json"
    else:
        prior = _read(args.chain)
        verify(roots, prior)
        _need(prior[0]["body"]["plan"]["profile"] == "holdout")
        output = args.output
        if command == "predict":
            chain = predict(roots, key, prior, _read(args.predictions))
        elif command == "witness":
            chain = witness(roots, key, prior, args.receipt, args.minutes)
        else:
            chain = unblind(roots, key, _read(args.vault / "sealed.json"), prior,
                            args.receipt, _read(args.vault / "private.json"))
    _record(args.key, chain)
    _save(output, chain)
    _print_result(roots, chain, args)


def main():
    try:
        _cli(None)
    except ProtocolError as exc:
        raise SystemExit(str(exc)) from None
    except (ValueError, TypeError, OSError, RecursionError, OverflowError):
        raise SystemExit("Bad input, key or local file. Check paths, passphrase and file format.") from None


if __name__ == "__main__":
    main()
