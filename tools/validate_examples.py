"""Rehearse every shipped example offline, verify signed exports, retain each evidence folder."""
import json, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from subprocess import run
ROOT=Path(__file__).resolve().parents[1]
def check(pair):
    tmp,case=pair
    result=run([sys.executable,"-B","-m","lab","replay","--case",case,"--out",str(tmp/case)],cwd=ROOT,
        capture_output=True,text=True,timeout=80)
    if result.returncode: raise ValueError(case+" "+result.stderr)
    data=json.loads(result.stdout)
    expected={"clean":"model-supported","asymmetric-a":"model-supported","asymmetric-b":"model-supported",
            "deceptive":"invalid","ambiguous":"inconclusive","voltage-002":"model-supported",
            "voltage-003":"inconclusive","flat":"inconclusive","equal-scan":"inconclusive",
            "harmonic":"model-supported","conflict":"unsupported","cycles":"model-supported","controls":"unsupported"}
    if data["verification"]!="PASS" or data["outcome"]!=expected[case]: raise ValueError(str(data))
    return [case,data["outcome"],data["power"],data["gain_pct"]]
if __name__=="__main__":
    sys.path.insert(0,str(ROOT))
    from lab.core import FIXTURES, CASES
    folder=Path(sys.argv[1]).resolve()
    folder.mkdir(mode=0o700)
    with ThreadPoolExecutor(2) as pool:
        for line in pool.map(check,[(folder,item) for item in FIXTURES+CASES]):
            print("PASS  export + signature + full replay",*line,flush=True)
