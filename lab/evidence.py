"""Sign a closed file list and replay using only the installed trusted engine."""
import io, json, math, os, re, tempfile, zipfile
from datetime import datetime
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from .core import CASES, MODEL, ROOT, Integrity, encode, sha, source_files, provenance, now, uid
from .report import report
from .service import blind_path, require_result, trial
from . import blind

README = (
        "ISOTHERM   |   PRIVATE SYNTHETIC EVIDENCE\n\n"
        "From a trusted matching installation, verify either the original ZIP or its evidence folder.\n"
        "python -m lab verify /path/to/evidence.zip --fingerprint <trusted-public-key-sha256>\n"
        "Omit the final option for a local consistency check with an untrusted included key.\n"
        "The source directory is provided for inspection. Never run code from an untrusted export.\n"
        "Review the exact policy, inputs and code hash in run.json, findings in result.json and local\n"
        "decisions in reviews.json. Synthetic signatures establish no human or laboratory identity.\n"
        "The optional blind chain uses independent role keys. Authenticate their roots out of band.\n"
        "Original CSV line numbers include the header. Transformed samples are little-endian float64 triples.\n"
        "Analytic device decisions, efficiency and statistical coverage require separate evidence.\n").encode()


def verification_log(timestamp,row,pub):
    return (
        f"Export {timestamp}\nPASS stored object hashes and scope\nPASS run digest {row['digest']}\n"
        f"PASS source identity {row['spec']['code']['source_sha256']}\n"
        f"Local signing key SHA-256 {sha(pub)}\n"
        "Replay and independent signoff require separate verification.\n").encode()

def signing_key(db):
    path=db.base/"export.key"
    if not path.exists():
        with path.open("xb") as f:
            os.chmod(path,0o600)
            f.write(Ed25519PrivateKey.generate().private_bytes_raw())
            f.flush()
            os.fsync(f.fileno())
    return Ed25519PrivateKey.from_private_bytes(path.read_bytes())

def bundle(db,l,p,r):
    with db.lock:
        row=require_result(db,l,p,r)
        result=row.pop("result")
        reviews=row.pop("reviews")
        if row["spec"]["code"]!=provenance():
            raise Integrity("Reopen this result using the matching source and environment before exporting.")
        if result["evidence_class"]!="synthetic": raise Integrity("Measured export blocked")
        entries={name:db.read(l,p,k) for name,k in row["spec"]["inputs"].items()}
        entries.update({"result.json":encode(result),"run.json":encode(row),
            "reviews.json":encode(reviews),"report.pdf":report(dict(row,result=result,reviews=reviews)),
            "requirements.lock":(ROOT/"requirements.lock").read_bytes()})
        if "preflight" in result: entries["transform.json"]=encode(result["preflight"]["transform"])
        state=trial(db,l,p)
        if state["phase"]=="revealed" and state["prediction"]["digest"]==row["digest"]:
            for fname in ("roots.json","revealed.json"):
                entries[fname]=(blind_path(db,l,p)/fname).read_bytes()
        key=signing_key(db)
        pub=key.public_key().public_bytes_raw()
    for name,file in source_files():
        entries["source/"+name]=file.read_bytes()
    entries["README.txt"]=README
    entries["verification.log"]=verification_log(now(),row,pub)
    manifest=encode({"format":"isotherm-evidence/1","public_key":pub.hex(),
                     "files":{n:sha(data) for n,data in entries.items()}})
    entries["manifest.json"]=manifest
    entries["manifest.sig"]=key.sign(manifest)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for name,data in sorted(entries.items()): z.writestr(name,data)
    archive=out.getvalue()
    with db.tx():
        db.put(l,p,"Export",uid(),dict(run_id=r,digest=row["digest"],archive_sha256=sha(archive),
            created=now(),manifest_sha256=sha(manifest),key_sha256=sha(pub)))
    return archive

def compare(x,y,where="result"):
    if type(x)!=type(y): raise Integrity("Type mismatch in "+where)
    if isinstance(x,dict):
        if x.keys()!=y.keys(): raise Integrity("Field mismatch in "+where)
        for k in x: compare(x[k],y[k],where+"."+k)
    elif isinstance(x,list):
        if len(x)!=len(y): raise Integrity("Length mismatch in "+where)
        for i,(a,b) in enumerate(zip(x,y)): compare(a,b,f"{where}[{i}]")
    elif isinstance(x,float):
        if not math.isclose(x,y,rel_tol=1e-9,abs_tol=1e-10):
            raise Integrity("Numerical mismatch in "+where)
    elif x!=y: raise Integrity("Mismatch in "+where)

def _canonical(data, newline=False):
    """Generated JSON has a unique encoding. Reject duplicate fields and nonfinite values."""
    value=json.loads(data)
    if encode(value)+(b"\n" if newline else b"")!=data:
        raise Integrity("Ambiguous or noncanonical evidence record")
    return value


def _timestamp(value):
    if datetime.fromisoformat(value).isoformat(timespec="microseconds")!=value or not value.endswith("+00:00"):
        raise Integrity("Invalid UTC timestamp")
    return value


def _check_run(row,result):
    spec=row["spec"]
    model=spec["model"]
    if model not in ("reference","intake",*CASES):
        raise Integrity("Unknown model")
    if (row["schema"]!="Run/1" or row["status"]!="completed" or row["progress"]!=100
            or row["error"] is not None or type(row["exploratory"]) is not bool
            or row["objects"]!={"result.json":sha(result)}):
        raise Integrity("Invalid completed run")
    _timestamp(row["created"])
    _timestamp(row["finished"])
    if sha(encode(spec))!=row["id"] or sha(encode(spec)+result)!=row["digest"]:
        raise Integrity("Result identity mismatch")
    if encode(spec["code"])!=encode(provenance()):
        raise Integrity("Source or environment drift. Use the exact workbench release and runtime.")
    if (row["model"]!=model or row["project_id"]!=spec["project"]
            or row["exploratory"] is not spec["exploratory"]
            or row["acquisition_id"]!=spec["acquisition_id"]
            or not re.fullmatch("[0-9a-f]{64}",spec["trial_commitment"])):
        raise Integrity("Run context changed")
    expected=MODEL if model=="reference" else {"id":model+"/1"}
    if encode(spec["policy"])!=encode(expected):
        raise Integrity("Run policy does not match the installed model")
    inputs=spec["inputs"]
    names=set()
    acquisition=None
    if model in ("reference","intake"):
        names={"scan.csv","metadata.json"}
        if model=="reference":
            names.add("transformed.f64")
        acquisition=sha(encode([spec["project"],inputs["scan.csv"],inputs["metadata.json"]]))
    if not isinstance(inputs,dict) or set(inputs)!=names or row["acquisition_id"]!=acquisition:
        raise Integrity("Unexpected input set or acquisition identity")


def _check_reviews(row,result,reviews):
    if not isinstance(reviews,list):
        raise Integrity("Invalid review list")
    seen=set()
    for review in reviews:
        if (review["schema"]!="Review/1" or review["lab_id"]!=row["lab_id"]
                or review["project_id"]!=row["project_id"] or review["digest"]!=row["digest"]
                or review["run_id"]!=row["id"] or review["id"] in seen):
            raise Integrity("Review attached to different result or duplicated")
        if (review["simulated"] is not True or type(review["distinct_session"]) is not bool
                or review["decision"] not in ("approve","reject")
                or not isinstance(review["note"],str) or not 1<=len(review["note"])<=2000
                or (review["decision"]=="approve" and result["outcome"]!="model-supported")):
            raise Integrity("Invalid simulated review")
        _timestamp(review["created"])
        seen.add(review["id"])


def _check_opening(row,result,roots,chain):
    blind.verify(roots,chain)
    spec=row["spec"]
    seal=chain[0]["body"]
    if (len(chain)!=4 or seal["plan"]["profile"]!="synthetic-demo"
            or seal["commitment"]!=spec["trial_commitment"] or row["exploratory"]
            or row["model"]!="reference" or len(chain[1]["body"]["predictions"])!=1):
        raise Integrity("Different prediction or trial")
    prediction=chain[1]["body"]["predictions"][0]
    power=result["power_aw"] if result["outcome"]=="model-supported" else None
    if power==blind.DEMO_ELASTIC_AW:
        power=None
    if (prediction["digest"]!=row["digest"] or prediction["run_id"]!=row["id"]
            or prediction["power_aw"]!=power or prediction["interval_aw"] is not None
            or prediction["decision"]!=("predict" if power is not None else "abstain")):
        raise Integrity("Forecast differs from the recorded run")


def _verify(folder,fingerprint):
    from .intake import MAX_BYTES, MAX_ROWS, MAX_METADATA
    from .worker import compute
    if folder.is_symlink() or not folder.is_dir():
        raise Integrity("Use an extracted evidence folder")
    files={}
    for item in folder.rglob("*"):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise Integrity("Unsafe evidence entry")
        if item.is_file():
            files[item.relative_to(folder).as_posix()]=item

    def read(name,limit):
        if name not in files:
            raise Integrity("Missing required evidence file")
        with files[name].open("rb") as stream:
            data=stream.read(limit+1)
        if len(data)>limit:
            raise Integrity("Oversized evidence file")
        return data

    msg=read("manifest.json",1024**2)
    manifest=_canonical(msg)
    if (set(manifest)!={"format","public_key","files"} or manifest["format"]!="isotherm-evidence/1"
            or not isinstance(manifest["files"],dict) or not re.fullmatch("[0-9a-f]{64}",manifest["public_key"])):
        raise Integrity("Unknown evidence format")
    pub=bytes.fromhex(manifest["public_key"])
    if fingerprint is not None and fingerprint!=sha(pub):
        raise Integrity("Untrusted signing key")
    Ed25519PublicKey.from_public_bytes(pub).verify(read("manifest.sig",64),msg)
    signed=manifest["files"]
    if set(files)!=set(signed)|{"manifest.json","manifest.sig"}:
        raise Integrity("File set mismatch")

    def get(name,limit=16*1024**2):
        data=read(name,limit)
        if sha(data)!=signed[name]:
            raise Integrity("Changed file "+name)
        return data

    row=_canonical(get("run.json",65536))
    encoded=get("result.json")
    _check_run(row,encoded)
    spec=row["spec"]
    result=_canonical(encoded)
    reviews=_canonical(get("reviews.json"))
    _check_reviews(row,result,reviews)
    sources={"source/"+name:path for name,path in source_files()}
    expected={"report.pdf","README.txt","verification.log","requirements.lock","run.json",
              "result.json","reviews.json",*spec["inputs"],*sources}
    if spec["inputs"]:
        expected.add("transform.json")
    if "revealed.json" in files:
        expected.update(("revealed.json","roots.json"))
    if set(signed)!=expected:
        raise Integrity("Evidence inventory does not match the model and release")
    # Signatures cover bytes. Independently check what those bytes represent.
    for name,path in {**sources,"requirements.lock":ROOT/"requirements.lock"}.items():
        trusted=path.read_bytes()
        if get(name,len(trusted))!=trusted:
            raise Integrity("Source or dependency mismatch in "+name)
    log=get("verification.log",4096)
    stamp=_timestamp(log.split(b"\n",1)[0].removeprefix(b"Export ").decode("ascii"))
    if get("README.txt")!=README or log!=verification_log(stamp,row,pub):
        raise Integrity("Verification instructions or receipt changed")
    if "revealed.json" in files:
        _check_opening(row,result,_canonical(get("roots.json"),True),_canonical(get("revealed.json"),True))

    # Use a private snapshot so a later change to an input cannot affect the fitted state.
    limits={"scan.csv":MAX_BYTES,"metadata.json":MAX_METADATA,"transformed.f64":24*MAX_ROWS}
    with tempfile.TemporaryDirectory() as tmp:
        for name,key in spec["inputs"].items():
            if signed[name]!=key:
                raise Integrity("Input mismatch")
            (Path(tmp)/name).write_bytes(get(name,limits[name]))
        replay=compute(Path(tmp),spec["model"])
    compare(result,replay)
    if spec["inputs"]:
        if get("transform.json")!=encode(replay["preflight"]["transform"]):
            raise Integrity("Transformation differs from verified intake")
        if row["name"]!=replay["preflight"]["metadata"]["run_id"]:
            raise Integrity("Different acquisition label")
    elif row["name"]!=row["model"]:
        raise Integrity("Different diagnostic label")
    if get("report.pdf")!=report(dict(row,result=result,reviews=reviews)):
        raise Integrity("PDF does not reproduce the verified decision and review status")
    return dict(verification="PASS",files=len(files),key_sha256=sha(pub),
                trust="pinned" if fingerprint else "included key only",run=row["id"],
                outcome=replay["outcome"],gain_pct=replay.get("gain_pct"),
                comparison="all fields, absolute 1e-10 or relative 1e-9 on floats")


def verify(folder:Path,fingerprint=None):
    """Replay with the trusted installation. Never execute bundled source."""
    try:
        return _verify(folder,fingerprint)
    except Integrity:
        raise
    except InvalidSignature:
        raise Integrity("Invalid signature") from None
    except (KeyError,TypeError,IndexError,AttributeError,ValueError,OverflowError,RecursionError,OSError):
        raise Integrity("Malformed or unreadable evidence. Re-export from the original run.") from None
