"""Trusted, fixed entry point. No uploaded code, pickle or shell interpolation."""
import json, sys
from pathlib import Path
from .core import CASES, MODEL, Integrity, encode, provenance, sha

def compute(folder:Path, model:str, progress=lambda n:None):
    if model in ("reference","intake"):
        from .intake import inspect_scan
        raw=(folder/"scan.csv").read_bytes()
        meta=(folder/"metadata.json").read_bytes()
        report,samples=inspect_scan(raw,meta)
        if model=="intake":
            if samples is not None or report["code"] not in ("thermal_slope","temperature_ambiguity"):
                raise Integrity("Only blocked, recognized fixtures can receive an intake report")
            return dict(outcome=report["outcome"],reason=report["reason"],next_test=report["next_test"],
                        affected="CSV lines "+str(report["lines"]) if report["lines"] else "All rows",
                        preflight=report,processing="blocked",scope="Intake check only. No solver was called.",
                        evidence_class="synthetic",gain_pct=None,missing=["Valid independent calibration and model checks"],
                        assumptions=["Fixed 8 mK thermal kernel, one external mode per lead.",
                                     "Eligibility requires an independent electron temperature and a compatible slope."])
        if samples is None: raise Integrity("Scan blocked by preflight")
        if report["transform"]["output_sha256"]!=sha((folder/"transformed.f64").read_bytes()):
            raise Integrity("Transformation mismatch")
        progress(50)
        from .physics import analyze
        result=analyze(samples,report["error_abs"],direction=report["metadata"]["direction"])
        result.update(preflight=report)
    elif model in CASES:
        from .research import run
        progress(50)
        result=run(model)
    else:
        raise ValueError("Unknown model")
    progress(90)
    result.update(evidence_class="synthetic",processing="completed",
                  scope=result.get("scope","Fixed-model regression only. No inference about a physical device."),
                  missing=["Independent review","Laboratory measurements","Validated leakage and operating-bias controls"])
    return result

def run(folder):
    def progress(n): (folder/"progress").write_text(str(n))
    spec=json.loads((folder/"spec.json").read_bytes())
    if provenance()!=spec["code"]: raise Integrity("Worker version changed")
    for name,key in spec["inputs"].items():
        if sha((folder/name).read_bytes())!=key: raise Integrity("Input checksum mismatch")
    result=compute(folder,spec["model"],progress)
    (folder/"result.json").write_bytes(encode(result))

if __name__=="__main__":
    run(Path(sys.argv[1]))
