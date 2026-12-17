"""Narrow software-only intake gate for the fixed 8/16/32 mK replay."""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
from pathlib import Path

VERSION = "thermal-scan/1"
UEV = 1e6 * .016 * 1.380649e-23 / 1.602176634e-19
THETA = .5
HEADER = ["offset_uev", "t_norm", "r_norm"]
FIXED = {
    "contract": VERSION, "representation": "normalized_conductance",
    "conductance_unit": "e^2/h", "offset_unit": "ueV",
    "axis": "chemical_potential_minus_2v_kBTcold",
    "channels": "t_CB_to_HA,r_HA_to_CB", "modes_per_lead": 1,
    "calibration_mK": 8, "cold_mK": 16, "hot_mK": 32, "bias_kBTcold": 1.28,
    "mask_count": 0, "axis_calibrated": True, "fixed_filter_under_load": True,
    "thermal_kernel_only": True, "error_type": "uniform_absolute_including_systematics"
}
IDS = ("run_id", "device_id", "instrument_id", "normalization_id")
HASHES = ("scan_sha256", "raw_sha256", "evidence_sha256")
NUM = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}"
SHA = r"[0-9a-f]{64}"

class Rejected(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(detail)

def need(ok, code, detail):
    if not ok:
        raise Rejected(code, detail)

def schema():
    """Documentation for interchange. Runtime checks also enforce conditional rules."""
    props = {k: {"const": v} for k, v in FIXED.items()}
    props.update({k: {"type":"string", "pattern":"^"+ID+"$"} for k in IDS})
    props.update({k: {"type":"string", "pattern":"^"+SHA+"$"} for k in HASHES})
    props.update({
        "source":{"enum":["synthetic", "measured"]},
        "drive_uV_rms":{"type":"number", "minimum":0},
        "drive_handling":{"enum":["zero_amplitude_limit", "corrected_to_zero"]},
        "error_abs":{"type":"number", "exclusiveMinimum":0, "exclusiveMaximum":1},
        "row_count":{"type":"integer", "minimum":2, "maximum":100000}
    })
    common = sorted(set(props)-set(HASHES[1:]))
    return {"$schema":"https://json-schema.org/draft/2020-12/schema",
            "type":"object", "properties":props, "required":common,
            "additionalProperties":False,
            "allOf":[{"if":{"properties":{"source":{"const":"measured"}}},
                      "then":{"required":list(HASHES[1:])},
                      "else":{"maxProperties":len(common)}},
                     {"if":{"properties":{"drive_uV_rms":{"const":0}}},
                      "then":{"properties":{"drive_handling":{"const":"zero_amplitude_limit"}}},
                      "else":{"properties":{"drive_handling":{"const":"corrected_to_zero"}}}}]}

def unique(items):
    d = dict(items)
    need(len(d)==len(items), "duplicate_field", "Repeated manifest key")
    return d

def number(v):
    return type(v) in (float, int) and math.isfinite(v)

def validate(d):
    need(isinstance(d,dict), "manifest", "Expected a JSON object")
    keys = set(schema()["required"])
    if d.get("source") == "measured":
        keys.update(HASHES[1:])
    need(set(d)==keys, "fields", "Missing or unexpected manifest fields")
    need(d["source"] in ("synthetic", "measured"), "source", "Unknown source class")
    for key,value in FIXED.items():
        v = d[key]
        ok = v is value if value is True else (number(v) and v==value if number(value) else v==value)
        need(ok, "unsupported_profile", key)
    for key in IDS:
        need(isinstance(d[key],str) and re.fullmatch(ID,d[key]),"identifier",key)
    for key in keys.intersection(HASHES):
        need(isinstance(d[key],str) and re.fullmatch(SHA,d[key]),"hash_format",key)
    v = d["drive_uV_rms"]
    need(number(v) and v>=0,"drive","Unknown or invalid RMS drive")
    expected = "corrected_to_zero" if v>0 else "zero_amplitude_limit"
    need(d["drive_handling"]==expected,"drive","Finite excitation requires verified correction")
    n = d["row_count"]
    need(type(n) is int and 2<=n<=100000,"row_count","Expected 2 to 100000 samples")
    e = d["error_abs"]
    need(number(e) and 0<e<1,"error_abs","Expected a positive absolute error below one")

def digest(b):
    return hashlib.sha256(b).hexdigest()

def read(path, limit):
    p = Path(path)
    need(p.is_file(), "file", "Expected a regular file")
    with p.open("rb") as f:
        b = f.read(limit+1)
    need(0<len(b)<=limit,"size","Empty or oversized file")
    return b

def provenance(d,raw,evidence):
    if d["source"]=="synthetic":
        need(raw is None and evidence is None,"source","Unexpected measurement evidence")
        return
    need(raw and evidence, "provenance", "Supply --raw and --evidence")
    for key,path in zip(HASHES[1:], (raw,evidence)):
        need(digest(read(path,64*1024*1024))==d[key],"hash_mismatch",key)
    need(len({d[key] for key in HASHES})==3,"provenance","Use distinct raw, normalized and evidence records")

def numbers(b,n):
    rows = csv.reader(io.StringIO(b.decode("utf-8-sig"),newline=""),strict=True)
    need(next(rows,None)==HEADER,"header","Expected "+",".join(HEADER))
    samples = []
    for i,row in enumerate(rows,2):
        need(i<=n+1 and len(row)==3 and all(len(v)<=64 and NUM.fullmatch(v) for v in row),
             "row",f"Malformed, masked or unexpected record {i}")
        u,t,r = map(float,row)
        u /= UEV
        need(all(math.isfinite(v) for v in (u,t,r)), "finite", f"Record {i}")
        need(not samples or samples[-1][0]<u, "order", f"Record {i}")
        samples.append((u,t,r))
    need(len(samples)==n,"row_count","Declared count does not match CSV")
    need(samples[0][0]<=-40+1e-9 and samples[-1][0]>=40-1e-9,
         "coverage", "Need both thermal-window endpoints")
    return samples

def compatible(rows,e):
    """Exact interval propagation for the necessary log-odds slope test, up to roundoff."""
    maxstep = max(v[0]-u[0] for u,v in zip(rows,rows[1:]))
    need(maxstep<=1, "spacing", "Gap above one thermal unit")
    err = e + maxstep**2 / (24*math.sqrt(3)*THETA**2)
    need(err<=.001,"budget","Sample plus interpolation budget exceeds this pilot profile")
    for col in (1,2):
        lo,hi = 0.,1.
        for i,row in enumerate(rows):
            v = row[col]
            need(-e<=v<=1+e,"range",f"{HEADER[col]} record {i+2}")
            if i:
                factor = math.exp((row[0]-rows[i-1][0])/THETA)
                lo = lo/(lo+(1-lo)*factor)
                hi = hi*factor/(1-hi+hi*factor)
            lo,hi = max(0.,lo,v-e-1e-14),min(1.,hi,v+e+1e-14)
            need(lo<=hi, "thermal_slope", f"{HEADER[col]} incompatible by record {i+2}")
    return maxstep,err

def run_replay(rows,e):
    import numpy as np
    from importlib.metadata import version
    folder = Path(__file__).resolve().parents[2]/"engineering"
    sys.path.insert(0,str(folder))
    try:
        import replay
        import feasibility
    finally:
        sys.path.pop(0)
    for module in (replay,feasibility):
        need(Path(module.__file__).resolve()==folder/(module.__name__+".py"),"engine","Wrong engine file")
    need(replay.V==1.28 and replay.T==.016 and replay.THETA==.5 and replay.R==40,
         "engine","Replay constants changed")
    a = np.array(rows)
    results = []
    for n,m in ((16,20),(32,30)):
        z = replay.replay(a[:,0],a[:,1:],e,n,m)
        need(all(np.isfinite(y).all() for y in z.values()),"solver","Nonfinite replay")
        results.append({k:float(z[k]) for k in ("P","Q","gain","T_A","T_B")})
    need(max(abs(results[0][k]-results[1][k]) for k in results[0])<=1e-4,
         "resolution","Quadrature disagreement")
    return {"coarse":results[0], "fine":results[1],
            "engine_sha256":{k:digest((folder/k).read_bytes()) for k in ("replay.py","feasibility.py")},
            "packages":{k:version(k) for k in ("numpy","scipy")}}

def preflight(manifest,scan,raw=None,evidence=None,replay=False):
    mb = read(manifest,32768)
    d = json.loads(mb.decode("utf-8-sig"),object_pairs_hook=unique)
    validate(d)
    provenance(d,raw,evidence)
    b = read(scan,16*1024*1024)
    need(digest(b)==d["scan_sha256"],"hash_mismatch","scan_sha256")
    rows = numbers(b,d["row_count"])
    step,err = compatible(rows,d["error_abs"])
    report = {"status":"eligible_for_conditional_replay","manifest":d,
              "manifest_sha256":digest(mb),"validator_sha256":digest(Path(__file__).read_bytes()),
              "step_max_kBTcold":step,"input_error_budget":err,
              "flags":["SYNTHETIC" if d["source"]=="synthetic" else "EVIDENCE_REVIEW_REQUIRED",
                       "ASSUMPTIONS_DECLARED","NECESSARY_TESTS_ONLY","NO_HARDWARE_APPROVAL"]}
    if d["drive_uV_rms"]:
        report["flags"].append("CORRECTION_REVIEW_REQUIRED")
    if replay:
        report["flags"].extend(["BORROWED_PHONON_FIT","NO_SOLVED_POWER_INTERVAL"])
        report["replay"] = run_replay(rows,d["error_abs"])
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest")
    p.add_argument("scan")
    p.add_argument("--raw")
    p.add_argument("--evidence")
    p.add_argument("--replay",action="store_true")
    args=p.parse_args()
    try:
        result=preflight(**vars(args))
        print(json.dumps(result,allow_nan=False,indent=2))
    except (ValueError,TypeError,ImportError,ArithmeticError,csv.Error,OSError,RuntimeError) as ex:
        print(json.dumps({"status":"rejected","reason":getattr(ex,"code",type(ex).__name__),
                          "detail":str(ex) if isinstance(ex,Rejected) else "Check file, input or engine"}))
        return 2
    return 0

if __name__=="__main__":
    sys.exit(main())
