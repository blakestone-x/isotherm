"""Loopback-only HTTP boundary for synthetic data."""
import base64, binascii, os, re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from . import __version__
from .core import Catalog, Integrity, ROOT, now, uid, sha
from .service import Jobs, checked, fixture, import_scan, require_result, trial

class Body(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,str_strip_whitespace=True)
class Project(Body):
    name:str=Field(min_length=1,max_length=80)
class Upload(Body):
    fixture:Literal["clean","deceptive","ambiguous","asymmetric-a","asymmetric-b"]|None=None
    csv_b64:str|None=None
    metadata_b64:str|None=None
    def decode(self):
        if self.fixture and self.csv_b64 is None and self.metadata_b64 is None: return fixture(self.fixture)
        if self.fixture is None and self.csv_b64 and self.metadata_b64:
            try:
                return tuple(base64.b64decode(x,validate=True) for x in (self.csv_b64,self.metadata_b64))
            except (ValueError,binascii.Error): pass
        raise ValueError("Choose a fixture or attach both CSV and JSON in base64.")
class Run(Body):
    model:Literal["reference","intake","voltage-002","voltage-003","equal-scan","harmonic","flat","conflict","cycles","controls"]
    acquisition_id:str|None=None
class Digest(Body):
    digest:str=Field(pattern="^[0-9a-f]{64}$")
class Review(Digest):
    decision:Literal["approve","reject"]
    note:str=Field(min_length=1,max_length=2000)
class Prediction(Digest):
    run_id:str=Field(pattern="^[0-9a-f]{64}$")

class AcqView(BaseModel):
    model_config=ConfigDict(extra="allow")
    id:str|None
    name:str
    sha256:str
    report:dict

class RunView(BaseModel):
    model_config=ConfigDict(extra="allow")
    id:str
    status:Literal["queued","running","failed","cancelled","completed"]
    model:str
    progress:int
    digest:str|None
    result:dict|None
    reviews:list[dict]
    exploratory:bool

def limit(mode):
    if mode!="local" or os.getenv("ISOTHERM_MODE","local")!="local":
        raise RuntimeError("Shared deployment disabled. No verified OIDC and tenancy configuration.")

def create_app(path:Path,mode="local",port=8765):
    limit(mode)
    db=Catalog(path)
    jobs=Jobs(db)
    @asynccontextmanager
    async def lifespan(app):
        yield
        jobs.shutdown()
        db.db.close()
    app=FastAPI(title="Isotherm | synthetic workbench",version=__version__,lifespan=lifespan,
                docs_url=None,redoc_url=None,openapi_url="/openapi.json")
    app.state.db,app.state.jobs=db,jobs
    url="/api/projects/{pid}"
    allowed={f"127.0.0.1:{port}",f"localhost:{port}"}
    cookie=f"isotherm_{port}"

    @app.exception_handler(ValueError)
    async def bad(request,exc):
        return JSONResponse({"detail":str(exc)[:300]},409 if isinstance(exc,Integrity) else 422)
    @app.exception_handler(LookupError)
    async def missing(request,exc):
        return JSONResponse({"detail":"Record unavailable in this project."},404)
    @app.exception_handler(RequestValidationError)
    async def invalid(request,exc):
        fields=", ".join(".".join(map(str,e["loc"]))[:70] for e in exc.errors()[:4])
        return JSONResponse({"detail":"Check required fields and types in "+fields},422)

    @app.middleware("http")
    async def boundary(request:Request,call_next):
        h=request.headers
        host=h.get("host","")
        if (host not in allowed or h.get("origin",f"http://{host}")!=f"http://{host}"
            or request.client is None or request.client.host not in ("127.0.0.1","::1","testclient")
            or any(k in h for k in ("forwarded","x-forwarded-host","x-forwarded-for"))):
            return JSONResponse({"detail":"Use the local workbench address."},403)
        if request.method=="POST":
            size=h.get("content-length","")
            if ("transfer-encoding" in h or not size.isdecimal() or len(size)>10
                or int(size)>129*1024**2):
                return JSONResponse({"detail":"Missing length or upload too large."},413)
            if int(size) and h.get("content-type","").split(";")[0]!="application/json":
                return JSONResponse({"detail":"Use JSON."},415)
        if request.url.path.startswith("/api/"):
            with db.lock:
                session=db.lookup(request.cookies.get(cookie,""))
            if not session or h.get("x-workbench")!="1":
                return JSONResponse({"detail":"Local session unavailable. Reopen the workbench."},401)
            request.state.auth=session
        response=await call_next(request)
        response.headers.update({"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
          "X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY",
          "Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"})
        return response

    @app.get("/",include_in_schema=False)
    def index(request:Request,ticket:str|None=None):
        response=FileResponse(ROOT/"web/index.html")
        with db.tx():
            if ticket:
                auth=db.lookup(ticket,True)
                if not auth: raise HTTPException(403,"Expired or already used ticket")
                token=db.session(auth["lab"],auth["project"],auth["role"],auth["subject"])
                response=RedirectResponse("/",303)
            elif db.lookup(request.cookies.get(cookie,"")): return response
            else: token=db.bootstrap()
        response.set_cookie(cookie,token,max_age=28800,httponly=True,samesite="strict")
        return response

    @app.get("/assets/{filename}",include_in_schema=False)
    def asset(filename:str):
        if not re.fullmatch(r"[\w.-]+\.(?:js|css|svg|ico)",filename): raise LookupError
        path=ROOT/"web"/filename
        if not path.is_file() or path.is_symlink(): raise LookupError
        return FileResponse(path)

    def scope(request,pid,action="read"):
        auth=request.state.auth
        l=auth["lab"]
        with db.lock:
            if auth["project"] not in ("",pid) or not db.get(l,pid,"Project",pid): raise LookupError
        rights={"reviewer":{"read","review","export"},"analyst":{"read","run","commit"},
                "operator":{"read","import"}}
        if auth["role"]!="owner" and action not in rights.get(auth["role"],set()):
            raise HTTPException(403,"Action outside the assigned role.")
        return l

    @app.get("/api/projects")
    def projects(request:Request)->list[dict]:
        auth=request.state.auth
        with db.lock: return db.projects(auth["lab"],auth["project"])
    @app.post("/api/projects")
    def create(request:Request,body:Project)->dict:
        a=request.state.auth
        if a["role"]!="owner" or a["project"]: raise HTTPException(403,"Lab owner only")
        with db.tx(): return db.project(a["lab"],body.name)

    @app.post(url+"/preview")
    def preview(request:Request,pid:str,body:Upload)->AcqView:
        return import_scan(db,scope(request,pid,"import"),pid,*body.decode(),preview=True)
    @app.post(url+"/imports")
    def save(request:Request,pid:str,body:Upload)->AcqView:
        return import_scan(db,scope(request,pid,"import"),pid,*body.decode())
    @app.get(url+"/imports")
    def acquisitions(request:Request,pid:str)->list[AcqView]:
        with db.lock: return db.items(scope(request,pid),pid,"Acquisition")
    @app.post(url+"/runs")
    def analyze(request:Request,pid:str,body:Run)->RunView:
        return jobs.submit(scope(request,pid,"run"),pid,body.model,body.acquisition_id,request.state.auth["subject"])
    @app.get(url+"/runs")
    def runs(request:Request,pid:str)->list[RunView]:
        l=scope(request,pid)
        with db.lock: return [checked(db,l,pid,row,False) for row in db.items(l,pid,"Run")]
    @app.get(url+"/runs/{rid}")
    def run(request:Request,pid:str,rid:str)->RunView:
        l=scope(request,pid)
        with db.lock: return checked(db,l,pid,db.get(l,pid,"Run",rid))
    @app.post(url+"/runs/{rid}/cancel")
    def cancel(request:Request,pid:str,rid:str)->RunView:
        return jobs.cancel(scope(request,pid,"run"),pid,rid)

    @app.post(url+"/runs/{rid}/reviews")
    def review(request:Request,pid:str,rid:str,body:Review)->RunView:
        l=scope(request,pid,"review")
        auth=request.state.auth
        with db.tx():
            item=require_result(db,l,pid,rid,body.digest)
            if item["result"]["evidence_class"]!="synthetic": raise HTTPException(403,"Measured signoff disabled")
            if item["result"]["outcome"]!="model-supported" and body.decision=="approve":
                raise ValueError("Unsupported observations cannot be approved")
            reviewer="Local "+auth["role"]+" / "+auth["subject"][:8]
            db.put(l,pid,"Review",uid(),dict(**body.model_dump(),created=now(),reviewer=reviewer,run_id=rid,
                simulated=True,distinct_session=auth["subject"]!=item["analyst"]))
            return require_result(db,l,pid,rid,body.digest)

    @app.post(url+"/runs/{rid}/export",response_class=Response)
    def export(request:Request,pid:str,rid:str):
        from .evidence import bundle
        l=scope(request,pid,"export")
        data=bundle(db,l,pid,rid)
        return Response(data,media_type="application/zip",headers={
            "Content-Disposition":f'attachment; filename="evidence-{rid[:12]}.zip"'})
    @app.get(url+"/blind")
    def status(request:Request,pid:str)->dict:
        return trial(db,scope(request,pid),pid)
    @app.post(url+"/blind/commit")
    def commit(request:Request,pid:str,body:Prediction)->dict:
        return trial(db,scope(request,pid,"commit"),pid,"commit",body.run_id,body.digest)
    @app.post(url+"/blind/reveal")
    def reveal(request:Request,pid:str)->dict:
        return trial(db,scope(request,pid,"reveal"),pid,"reveal")
    return app
