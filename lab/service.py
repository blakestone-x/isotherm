"""Private service layer. Always pass the authenticated laboratory and project."""
import json, os, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import blind
from .core import (CASES,FIXTURES,MODEL,ROOT,Catalog,Integrity,encode,now,provenance,sha,uid)
from .intake import inspect_scan

def fixture(name):
    if name not in FIXTURES: raise ValueError("Unknown fixture")
    return tuple((ROOT/"fixtures"/(name+ext)).read_bytes() for ext in (".csv",".json"))

def import_scan(db:Catalog,l,p,raw,meta,preview=False):
    report,data=inspect_scan(raw,meta)
    key=sha(encode([p,sha(raw),sha(meta)]))
    md=report["metadata"]
    item=dict(id=None,name=md.get("run_id","Unverified scan"),sha256=sha(raw),report=report)
    if preview: return item
    if not md or md.get("source")!="synthetic" or report["code"] not in ("eligible","thermal_slope","temperature_ambiguity"):
        raise ValueError("Store only synthetic scans with validated metadata. Correct the flagged fields in preview.")
    with db.tx():
        existing=db.get(l,p,"Acquisition",key)
        if existing: return existing
        objects={"scan.csv":db.store(l,p,raw),"metadata.json":db.store(l,p,meta)}
        if data is not None:
            objects["transformed.f64"]=db.store(l,p,data.tobytes())
            db.put(l,p,"Transform",key,dict(parameters=report["transform"],objects=objects))
        for kind in ("Device","Instrument","Calibration"):
            name=md[kind.lower()+"_id"]
            db.put(l,p,kind,name,dict(acquisition=key,metadata_sha256=sha(meta)))
        return db.put(l,p,"Acquisition",key,dict(item,objects=objects,created=now()))

def checked(db,l,p,row,include_plot=True):
    if not row: raise LookupError
    result=None
    reviews=[]
    if row["status"]=="completed":
        data=db.read(l,p,row["objects"]["result.json"])
        if row["digest"]!=sha(encode(row["spec"])+data):
            raise Integrity("Result no longer matches its run")
        result=json.loads(data)
        if not include_plot:
            for k in ("plot","plot_lines","influence","refits","candidates"):
                result.pop(k,None)
        reviews=[x for x in reversed(db.items(l,p,"Review")) if x["run_id"]==row["id"] and x["digest"]==row["digest"]]
    return dict(row,result=result,reviews=reviews)

def require_result(db,l,p,r,digest=None):
    item=checked(db,l,p,db.get(l,p,"Run",r))
    if item["status"]!="completed" or (digest is not None and item["digest"]!=digest):
        raise Integrity("A fresh review requires an exact completed result")
    for key in item["spec"]["inputs"].values(): db.read(l,p,key)
    return item

def blind_path(db,l,p):
    return db.base/"trials"/l/p

def trial(db,l,p,action="status",run_id=None,digest=None):
    with db.tx():
        dest=blind_path(db,l,p)
        anchor=db.get(l,p,"BlindTest","local")
        if anchor and anchor["receipt"] not in blind.status(dest)["receipts"]:
            raise Integrity("Trial history rollback detected")
        if action=="commit":
            item=require_result(db,l,p,run_id,digest)
            if item["model"]!="reference" or item["exploratory"]:
                raise ValueError("Choose a primary reference replay")
            result=item["result"]
            power=result["power_aw"] if result["outcome"]=="model-supported" else None
            state=blind.commit(dest,run_id,digest,power)
        elif action=="reveal": state=blind.reveal(dest)
        else: state=blind.status(dest)
        prev=db.get(l,p,"BlindTest","local")
        if not prev or prev["receipt"]!=state["receipt"]:
            db.put(l,p,"BlindTest","local",dict(state,created=now()))
        return state

class Jobs:
    def __init__(self,db:Catalog,timeout=60,max_pending=8):
        self.db=db
        self.timeout=timeout
        self.max_pending=max_pending
        self.active={}
        self.pool=ThreadPoolExecutor(max_workers=2)
        with db.tx():
            for lab,project in db.db.execute("SELECT DISTINCT lab,project FROM events WHERE kind='Run'").fetchall():
                for r in db.items(lab,project,"Run"):
                    if r["status"] in ("queued","running"):
                        self._update(r,status="failed",error="Service restarted. Recheck and resubmit.")
    def _update(self,row,**fields):
        return self.db.put(row["lab_id"],row["project_id"],"Run",row["id"],dict(row,**fields))

    def submit(self,l,p,model,acquisition_id,subject="offline"):
        db=self.db
        with db.lock:
            if model in ("reference","intake"):
                a=db.get(l,p,"Acquisition",acquisition_id)
                if not a: raise LookupError
                if (a["report"]["outcome"]=="ready")!=(model=="reference"):
                    raise ValueError(a["report"]["reason"])
                inputs,name=a["objects"],a["name"]
            elif model in CASES and acquisition_id is None:
                inputs,name={},model
            else: raise ValueError("Choose one model with its own observation type")
            state=trial(db,l,p)
            exploratory=state["phase"]!="sealed"
            spec={"code":provenance(),"model":model,"policy":MODEL if model=="reference" else {"id":model+"/1"},
                  "inputs":inputs,"acquisition_id":acquisition_id,"project":p,"exploratory":exploratory,
                  "trial_commitment":state["commitment"]}
            key=sha(encode(spec))
            old=db.get(l,p,"Run",key)
            if old and old["status"] not in ("cancelled","failed"): return checked(db,l,p,old)
            if key in self.active or len(self.active)>=self.max_pending:
                raise ValueError("Queue full or job still stopping. Retry shortly.")
            with db.tx():
                if not db.get(l,p,"Model",model):
                    db.put(l,p,"Model",model,{"settings":spec["policy"]})
                row=db.put(l,p,"Run",key,dict(model=model,acquisition_id=acquisition_id,created=now(),
                    spec=spec,name=name,analyst=subject,status="queued",progress=0,error=None,
                    digest=None,exploratory=exploratory,objects={}))
            stop=threading.Event()
            self.active[key]=stop
            self.pool.submit(self._work,row,stop)
            return checked(db,l,p,row)

    def cancel(self,l,p,r):
        with self.db.tx():
            row=self.db.get(l,p,"Run",r)
            if not row: raise LookupError
            if row["status"] in ("queued","running"):
                self.active[r].set()
                row=self._update(row,status="cancelled",error="Cancelled by operator")
            return checked(self.db,l,p,row)

    def shutdown(self):
        with self.db.lock:
            for signal in self.active.values(): signal.set()
        self.pool.shutdown(wait=True)

    def _launch(self,folder):
        env={**os.environ,"OPENBLAS_NUM_THREADS":"1","OMP_NUM_THREADS":"1","MKL_NUM_THREADS":"1",
             "PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1"}
        env.pop("PYTHONPATH",None)
        return subprocess.Popen([sys.executable,"-B","-m","lab.worker",str(folder)],cwd=ROOT,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

    def _work(self,row,stop):
        l,p,r=row["lab_id"],row["project_id"],row["id"]
        db=self.db
        proc=None
        try:
            with tempfile.TemporaryDirectory(dir=db.base,prefix="job-") as tmp:
                folder=Path(tmp)
                with db.tx():
                    if stop.is_set(): return
                    row=self._update(row,status="running",progress=10)
                for name,key in row["spec"]["inputs"].items():
                    (folder/name).write_bytes(db.read(l,p,key))
                (folder/"spec.json").write_bytes(encode(row["spec"]))
                start=time.monotonic()
                proc=self._launch(folder)
                while proc.poll() is None:
                    if stop.wait(.05): return
                    if time.monotonic()-start>self.timeout: raise TimeoutError
                    if (folder/"progress").exists():
                        n=(folder/"progress").read_text()
                        with db.tx():
                            if stop.is_set(): return
                            if n.isdigit() and int(n)>row["progress"]:
                                row=self._update(row,progress=int(n))
                if proc.returncode: raise RuntimeError
                data=(folder/"result.json").read_bytes()
                result=json.loads(data)
                with db.tx():
                    if stop.is_set(): return
                    key=db.store(l,p,data)
                    digest=sha(encode(row["spec"])+data)
                    db.put(l,p,"Finding",r,dict(outcome=result["outcome"],digest=digest,objects={"result.json":key}))
                    self._update(row,status="completed",progress=100,digest=digest,
                                 objects={"result.json":key},finished=now())
        except Exception as exc:
            message="Time limit reached. Check row count and machine load." if isinstance(exc,TimeoutError) else (
                "Worker failed. Verify source and input checksums, environment and numerical assumptions.")
            with db.tx():
                if not stop.is_set(): self._update(row,status="failed",error=message)
        finally:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
            with db.lock: self.active.pop(r,None)
