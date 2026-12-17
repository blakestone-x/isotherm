"""Sign a closed file list and replay using only the installed trusted engine."""
import io, json, math, os, zipfile
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from .core import ROOT, Integrity, encode, sha, source_files, provenance, now, uid
from .report import report
from .service import blind_path, require_result, trial
from . import blind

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
    entries["README.txt"]=(
        "ISOTHERM   |   PRIVATE SYNTHETIC EVIDENCE\n\n"
        "Unpack into a new empty directory. From a separately trusted matching workbench installation run\n"
        "python -m lab verify /path/to/extracted-evidence --fingerprint <trusted-public-key-sha256>\n"
        "Omit the final option for a local consistency check with an untrusted included key.\n"
        "The source directory is provided for inspection. Never run code from an untrusted export.\n"
        "Review the exact policy, inputs and code hash in run.json, findings in result.json and local\n"
        "decisions in reviews.json. Synthetic signatures establish no human or laboratory identity.\n"
        "The optional blind chain uses independent role keys. Authenticate their roots out of band.\n"
        "Original CSV line numbers include the header. Transformed samples are little-endian float64 triples.\n"
        "Analytic device decisions, efficiency and statistical coverage require separate evidence.\n").encode()
    entries["verification.log"]=(
        f"Export {now()}\nPASS stored object hashes and scope\nPASS run digest {row['digest']}\n"
        f"PASS source identity {row['spec']['code']['source_sha256']}\n"
        f"Local signing key SHA-256 {sha(pub)}\n"
        "Replay and independent signoff require separate verification.\n").encode()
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

def verify(folder:Path,fingerprint=None):
    """Only read from this directory. Do not import from the export."""
    from .worker import compute
    if folder.is_symlink() or not folder.is_dir(): raise Integrity("Use an extracted evidence folder")
    files={}
    for item in folder.rglob("*"):
        if item.is_symlink(): raise Integrity("Link in evidence")
        if item.is_file(): files[item.relative_to(folder).as_posix()]=item
    def get(name):
        if name not in files: raise Integrity("Missing file "+name)
        return files[name].read_bytes()
    msg=get("manifest.json")
    manifest=json.loads(msg)
    if manifest["format"]!="isotherm-evidence/1": raise Integrity("Unknown evidence format")
    pub=bytes.fromhex(manifest["public_key"])
    if fingerprint and fingerprint!=sha(pub): raise Integrity("Untrusted signing key")
    try: Ed25519PublicKey.from_public_bytes(pub).verify(get("manifest.sig"),msg)
    except InvalidSignature: raise Integrity("Invalid signature") from None
    if set(files)!=set(manifest["files"])|{"manifest.json","manifest.sig"}: raise Integrity("File set mismatch")
    for name,digest in manifest["files"].items():
        if sha(get(name))!=digest: raise Integrity("Changed file "+name)
    row=json.loads(get("run.json"))
    spec=row["spec"]
    result=get("result.json")
    if sha(encode(spec))!=row["id"] or sha(encode(spec)+result)!=row["digest"]:
        raise Integrity("Result identity mismatch")
    if spec["code"]!=provenance():
        raise Integrity("Source or environment drift. Use the exact workbench release and runtime.")
    if row["model"]!=spec["model"] or row["project_id"]!=spec["project"] or row["exploratory"]!=spec["exploratory"]:
        raise Integrity("Run context changed")
    for name,k in spec["inputs"].items():
        if sha(get(name))!=k: raise Integrity("Input mismatch")
    for review in json.loads(get("reviews.json")):
        if review["digest"]!=row["digest"] or review["run_id"]!=row["id"]:
            raise Integrity("Review attached to different result")
    if "revealed.json" in files:
        roots=json.loads(get("roots.json"))
        chain=json.loads(get("revealed.json"))
        blind.verify(roots,chain)
        if chain[1]["body"]["predictions"][0]["digest"]!=row["digest"] or (
                chain[0]["body"]["commitment"]!=spec["trial_commitment"]):
            raise Integrity("Different prediction or trial")
    replay=compute(folder,spec["model"])
    compare(json.loads(result),replay)
    return dict(verification="PASS",files=len(files),key_sha256=sha(pub),
                trust="pinned" if fingerprint else "included key only",run=row["id"],
                outcome=replay["outcome"],gain_pct=replay.get("gain_pct"),
                comparison="all fields, absolute 1e-10 or relative 1e-9 on floats")
