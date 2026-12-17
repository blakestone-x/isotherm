"""Transactions, authorization, integrity and job lifetime tests. Synthetic inputs only."""
import base64, io, json, sqlite3, subprocess, sys, tempfile, time, unittest, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from lab.api import create_app
from lab.core import Catalog, Integrity, encode, sha, uid
from lab.evidence import verify
from lab.service import Jobs, fixture, import_scan, trial, blind_path
from lab.ops import snapshot,restore,exclusive

URL="http://127.0.0.1:8765"
def await_result(client,base,item):
    for _ in range(240):
        response=client.get(base+"/runs/"+item["id"])
        response.raise_for_status()
        data=response.json()
        if data["status"] not in ("running","queued"): return data
        time.sleep(.05)
    raise AssertionError("Job did not exit")

class Boundary(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.app=create_app(self.path/"lab")
        self.db=self.app.state.db
        self.c=self.enterContext(TestClient(self.app,base_url=URL,headers={"X-Workbench":"1"}))
        self.assertEqual(self.c.get("/").status_code,200)
        project=self.c.get("/api/projects").json()[0]
        self.l,self.p=project["lab_id"],project["id"]
        self.base="/api/projects/"+self.p
    def ticket(self,role="reviewer"):
        with self.db.tx(): return self.db.session(self.l,self.p,role,ticket=True,ttl=60)
    def send(self,route,body=None,expected=200):
        resp=self.c.post(self.base+route,json=body or {})
        self.assertEqual(resp.status_code,expected,resp.text[:120] if resp.status_code!=expected else "")
        return resp.json()
    def submit(self,case="clean"):
        if case=="clean":
            a=self.send("/imports",{"fixture":case})
            body=dict(model="reference",acquisition_id=a["id"])
        else: body=dict(model=case)
        r=await_result(self.c,self.base,self.send("/runs",body))
        self.assertEqual(r["status"],"completed",r.get("error"))
        return r

    def test_boundary_origin_expiry_shared(self):
        self.assertEqual(self.c.get("/openapi.json").status_code,200)
        for h in [{"Host":"external.example"},{"Origin":"http://evil.test"},{"X-Forwarded-For":"127.0.0.1"}]:
            self.assertEqual(self.c.get("/api/projects",headers=h).status_code,403)
        self.assertEqual(self.c.get("/api/projects",headers={"X-Workbench":""}).status_code,401)
        with patch("lab.core.time.time",return_value=1e11):
            self.assertEqual(self.c.get("/api/projects").status_code,401)
        with self.assertRaises(RuntimeError): create_app(self.path/"shared","shared")
        with patch.dict("os.environ",ISOTHERM_MODE="network"), self.assertRaises(RuntimeError):
            create_app(self.path/"other")

    def test_preview_idempotency_and_abstention(self):
        raw,meta=fixture("clean")
        body={"csv_b64":base64.b64encode(raw).decode(),"metadata_b64":base64.b64encode(meta).decode()}
        a=self.send("/preview",body)
        self.assertIsNone(a["id"])
        self.assertEqual(self.c.get(self.base+"/imports").json(),[])
        self.assertEqual(self.send("/imports",body),self.send("/imports",{"fixture":"clean"}))
        self.send("/preview",{"csv_b64":"..","metadata_b64":".."},422)
        for name,outcome in (("deceptive","invalid"),("ambiguous","inconclusive")):
            a=self.send("/imports",{"fixture":name})
            self.assertEqual(a["report"]["outcome"],outcome)
            self.send("/runs",dict(model="reference",acquisition_id=a["id"]),422)
        self.assertEqual(self.c.get(self.base+"/runs").json(),[])
        self.send("/runs",dict(model="equal-scan",acquisition_id=a["id"]),422)

    def test_cross_lab_all_paths_and_indirect_identifiers(self):
        r=self.submit()
        a=r["acquisition_id"]
        rid=r["id"]
        self.c.cookies.clear()
        self.c.get("/")
        other=self.c.get("/api/projects").json()
        self.assertNotIn(self.p,str(other))
        for suffix in ("/imports","/runs","/runs/"+rid,"/blind"):
            self.assertEqual(self.c.get(self.base+suffix).status_code,404)
        for route,body in [("/imports",{"fixture":"clean"}),("/preview",{"fixture":"clean"}),
                  ("/runs",dict(model="reference",acquisition_id=a)),("/runs/"+rid+"/export",{}),
                  ("/runs/"+rid+"/reviews",dict(decision="approve",note="test",digest=r["digest"])),
                  ("/runs/"+rid+"/cancel",{}),("/blind/commit",dict(run_id=rid,digest=r["digest"])),
                  ("/blind/reveal",{})]:
            self.send(route,body,404)
        self.base="/api/projects/"+other[0]["id"]
        self.send("/runs",dict(model="reference",acquisition_id=a),404)
        self.assertEqual(self.c.get(self.base+"/runs/"+rid).status_code,404)
        self.send("/runs/"+rid+"/export",{},404)
        self.assertEqual(self.c.get("/assets/scan.csv").status_code,404)

    def test_scope_and_digest_review(self):
        r=self.submit()
        second=self.c.post("/api/projects",json={"name":"Different"}).json()["id"]
        ticket=self.ticket()
        self.assertEqual(self.c.get("/?ticket="+ticket).status_code,200)
        self.assertEqual(self.c.get("/?ticket="+ticket).status_code,403)
        self.assertNotIn(second,self.c.get("/api/projects").text)
        self.assertEqual(self.c.get("/api/projects/"+second+"/imports").status_code,404)
        self.send("/runs",dict(model="harmonic"),403)
        self.send("/preview",{"fixture":"clean"},403)
        route="/runs/"+r["id"]+"/reviews"
        self.send(route,dict(digest="0"*64,decision="approve",note="old"),409)
        ok=self.send(route,dict(digest=r["digest"],decision="approve",note="test digest"))
        self.assertTrue(ok["reviews"][0]["distinct_session"])
        self.assertTrue(ok["reviews"][0]["simulated"])
        f=self.db.objects(self.l,self.p)/r["objects"]["result.json"]
        f.chmod(0o600)
        f.write_bytes(f.read_bytes()+b" ")
        self.send(route,dict(digest=r["digest"],decision="approve",note="reused"),409)
        self.send("/runs/"+r["id"]+"/export",{},409)

    def test_export_signed_replay_and_changed_byte(self):
        r=self.submit()
        resp=self.c.post(self.base+"/runs/"+r["id"]+"/export",json={})
        self.assertEqual(resp.status_code,200)
        dst=self.path/"extracted"
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            self.assertFalse(any(x.endswith(".key") or "private.json" in x for x in z.namelist()))
            z.extractall(dst)
        self.assertTrue((dst/"report.pdf").read_bytes().startswith(b"%PDF"))
        result=verify(dst)
        self.assertEqual(result["verification"],"PASS")
        with self.assertRaises(Integrity): verify(dst,"0"*64)
        scan=dst/"scan.csv"
        data=bytearray(scan.read_bytes())
        data[50]^=1
        scan.write_bytes(data)
        with self.assertRaises(Integrity): verify(dst,result["key_sha256"])

    def test_hidden_until_forecast_and_exploratory(self):
        r=self.submit()
        req=dict(run_id=r["id"],digest=r["digest"])
        prev=self.c.get(self.base+"/blind").json()
        self.assertIsNone(prev["observation"])
        self.send("/blind/reveal",{},422)
        state=self.send("/blind/commit",req)
        self.assertIsNone(state["observation"])
        self.send("/blind/commit",req,422)
        reveal=self.send("/blind/reveal")
        self.assertEqual(reveal["phase"],"revealed")
        self.assertEqual(state["receipts"],reveal["receipts"][:2])
        self.assertIsNotNone(reveal["observation"])
        self.assertTrue(self.submit()["exploratory"])
        z=self.c.post(self.base+"/runs/"+r["id"]+"/export",json={})
        out=self.path/"opened"
        with zipfile.ZipFile(io.BytesIO(z.content)) as f: f.extractall(out)
        self.assertFalse((out/"private.json").exists())
        self.assertTrue((out/"revealed.json").exists())
        self.assertEqual(verify(out)["verification"],"PASS")
        (blind_path(self.db,self.l,self.p)/"revealed.json").unlink()
        self.assertEqual(self.c.get(self.base+"/blind").status_code,409)

    def test_changed_metadata_requires_new_review(self):
        r=self.submit()
        self.send("/runs/"+r["id"]+"/reviews",dict(digest=r["digest"],decision="approve",note="demo"))
        raw,meta=fixture("clean")
        md=json.loads(meta)
        md["error_abs"]=.00045
        a=import_scan(self.db,self.l,self.p,raw,encode(md))
        item=await_result(self.c,self.base,self.send("/runs",dict(model="reference",acquisition_id=a["id"])))
        self.assertNotEqual(item["digest"],r["digest"])
        self.assertEqual(item["reviews"],[])
        self.send("/runs/"+item["id"]+"/reviews",dict(digest=r["digest"],decision="approve",note="old"),409)

    def test_voltage_abstention_no_approval(self):
        r=self.submit("voltage-003")
        self.assertEqual(r["result"]["outcome"],"inconclusive")
        self.send("/runs/"+r["id"]+"/reviews",dict(digest=r["digest"],decision="approve",note="wrong"),422)
        self.send("/runs/"+r["id"]+"/reviews",dict(digest=r["digest"],decision="reject",note="both signs"))

    def test_concurrent_runs_cancel_and_timeout(self):
        jobs=self.app.state.jobs
        jobs.max_pending=1
        def blocked(folder): return subprocess.Popen([sys.executable,"-c","import time;time.sleep(5)"])
        with patch.object(jobs,"_launch",side_effect=blocked):
            with ThreadPoolExecutor(4) as pool:
                submitted=list(pool.map(lambda n:jobs.submit(self.l,self.p,"flat",None),range(4)))
            self.assertEqual(len({r["id"] for r in submitted}),1)
            self.send("/runs",dict(model="harmonic"),422)
            self.assertEqual(self.send("/runs/"+submitted[0]["id"]+"/cancel")["status"],"cancelled")
            for _ in range(100):
                if not jobs.active: break
                time.sleep(.02)
            jobs.timeout=.1
            timeout=await_result(self.c,self.base,self.send("/runs",dict(model="flat")))
            self.assertEqual(timeout["status"],"failed")
            self.assertIn("Time limit",timeout["error"])
        with patch.object(jobs,"_launch",side_effect=OSError("SECRET")):
            failure=await_result(self.c,self.base,self.send("/runs",dict(model="controls")))
            self.assertEqual(failure["status"],"failed")
            self.assertNotIn("SECRET",failure["error"])

    def test_quota_transaction_immutability(self):
        with patch("lab.core.QUOTA",8):
            self.send("/imports",{"fixture":"clean"},409)
        self.assertFalse(self.db.items(self.l,self.p,"Acquisition"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.db.execute("UPDATE events SET id='x'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.db.execute("DELETE FROM events")

class Maintenance(unittest.TestCase):
    def test_stopped_backup_restore_migration_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,dest,backup=[Path(tmp)/s for s in ("old","new","backup")]
            db=Catalog(src)
            with db.tx():
                token=db.bootstrap()
                lab=db.lookup(token)["lab"]
                pid=db.projects(lab)[0]["id"]
            a=import_scan(db,lab,pid,*fixture("clean"))
            hold=trial(db,lab,pid)
            db.db.close()
            with exclusive(src), self.assertRaises(Integrity): snapshot(src,backup)
            count=snapshot(src,backup)
            self.assertEqual(restore(backup,dest),count)
            new=Catalog(dest)
            self.assertIsNone(new.lookup(token))
            self.assertEqual(trial(new,lab,pid),hold)
            self.assertEqual(new.get(lab,pid,"Acquisition",a["id"]),a)
            new.db.execute("PRAGMA user_version=99")
            new.db.close()
            with self.assertRaises(Integrity): Catalog(dest)
            rollback=Path(tmp)/"rollback"
            self.assertEqual(restore(backup,rollback),count)
            with self.assertRaises(Integrity): restore(backup,src)
            (backup/"catalog.db").write_bytes(b"wrong")
            with self.assertRaises(Integrity): restore(backup,Path(tmp)/"corrupt")
    def test_restart_reconciles_abandoned_jobs(self):
        with tempfile.TemporaryDirectory() as d:
            db=Catalog(Path(d))
            with db.tx(): db.put("L","P","Run","R",dict(status="running"))
            jobs=Jobs(db)
            self.assertEqual(db.get("L","P","Run","R")["status"],"failed")
            jobs.shutdown()
            db.db.close()
