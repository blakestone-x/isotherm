"""Private, deterministic two-page decision note from a verified finding."""
from io import BytesIO
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit

INK="#102e36"
TEAL="#016b64"
LINE="#cadaD9"
MUTED="#48616b"
WARM="#97430a"

def report(row):
    out=BytesIO()
    c=Canvas(out,pagesize=(612,792),invariant=1)
    c.setTitle("Isotherm | Synthetic transport evidence")
    c.setAuthor("Isotherm offline workbench")
    def text(x,y,s,size=10,col=INK,font="Helvetica"):
        c.setFillColor(HexColor(col))
        c.setFont(font,size)
        c.drawString(x,792-y,str(s))
    def line(x,y,u,v,col=LINE,width=.7):
        c.setStrokeColor(HexColor(col))
        c.setLineWidth(width)
        c.line(x,792-y,u,792-v)
    def label(x,y,s,color=TEAL):
        text(x,y,s.upper(),8.5,color,"Helvetica-Bold")
    def para(y,s,size=10.5,col=INK):
        s=str(s).replace("−","-").replace("ρ","rho").replace("→","to").replace("θ","theta")
        for t in simpleSplit(s,"Helvetica",size,519):
            text(44,y,t,size,col)
            y+=size*1.34
        return y
    def top(n,title):
        line(44,30,568,30,TEAL,3)
        text(44,54,"Isotherm",16,INK,"Helvetica-Bold")
        label(149,53,"Cryogenic transport   /   private record")
        label(466,53,"Synthetic only",WARM)
        text(44,99,title,24,INK,"Helvetica-Bold")
        line(44,746,568,746)
        text(44,765,"No laboratory validation   /   Local review only   /   "+row["id"][:16],9,MUTED)
        text(537,765,str(n)+" / 2",9,MUTED)
    d=row["result"]
    ref=row["model"]=="reference" and d.get("power") is not None
    interval=d.get("interval_pct")
    title="Thermal scan replay" if row["model"]=="reference" else "Research check   /   "+row["model"]
    if row["model"]=="intake": title="Intake stopped"
    top(1,title)
    label(44,124,("Exploratory" if row["exploratory"] else "Primary")+"   /   "+d["outcome"],TEAL if d["outcome"]=="model-supported" else WARM)
    text(275,124,"Recorded "+row["created"][:19].replace("T"," ")+" UTC",9,MUTED)
    para(153,d["reason"],11.5)
    if ref:
        ledger=d["ledger"]
        for x,name,s in [(44,"Relative power",f'{d["gain_pct"]:+.4f}%'),
                         (217,"Electrical output",f'{d["power_aw"]:.4f} aW'),
                         (404,"Elastic reference",f'{ledger["benchmark_aw"]:.4f} aW')]:
            label(x,212,name)
            text(x,239,s,19,INK,"Helvetica-Bold")
        line(44,259,568,259)
        label(44,280,"Window around crossing    /    normalized conductance in e²/h")
        # Fixed scientific axes. Actual offsets, no categorical spacing.
        for i in range(5):
            yy=439-i*33
            line(81,yy,561,yy)
            text(44,yy+3,f"{i/4:.2f}",8,MUTED)
        for i in range(-6,7,2):
            x=81+(i+6)*40
            line(x,307,x,439)
            text(x-5,453,str(i),8,MUTED)
        for col,color in [(1,TEAL),(2,"#504aa4")]:
            pts=[(81+(r[0]+6)*40,439-132*r[col]) for r in d["plot"] if -6<=r[0]<=6]
            if col==2: c.setDash([3,3])
            for a,b in zip(pts,pts[1:]): line(*a,*b,color,1.7)
            c.setDash()
        text(44,477,"Solid t   /   C,B to H,A",9,TEAL)
        text(170,477,"Dashed r   /   H,A to C,B",9,"#504aa4")
        text(345,477,"Offset (µeV)    /    Equal traces overlap",9,MUTED)
        label(44,512,"What could change this decision")
        pair=d["sensitivity_pct"]
        stress=(f"Listed nonlinear refits give {pair[0]:+.3f}% to {pair[1]:+.3f}%." if pair else "Some refits failed.")
        y=para(531,stress+" These sensitivities have no statistical confidence level or guaranteed coverage.",10)
        sensitivity=d.get("leakage_sensitivity")
        if sensitivity:
            scales=[f'{s["multiplier"]:g}x' for s in sensitivity["cases"]]
            high=max(sensitivity["cases"],key=lambda s:s["multiplier"])
            result=f'Across {", ".join(scales)} assumed losses, the direction is {sensitivity["direction"]}.'
            if high.get("accepted") and high.get("sensitivity_pct"):
                lo,hi=high["sensitivity_pct"]
                result+=f' At {high["multiplier"]:g}x the central gain is {high["gain_pct"]:+.3f}% and the refits span {lo:+.3f}% to {hi:+.3f}%.'
            y=para(y+3,result,10,WARM if sensitivity["direction"]=="inconclusive" else INK)
        if d.get("width_demo"):
            w=d["width_demo"]
            para(y+3,f'Using the observed width as intrinsic gives {w["naive_gain_pct"]:+.3f}%. The fitted step gives {w["fitted_gain_pct"]:+.3f}%.',9.5,MUTED)
    else:
        label(44,225,"Conditional gain range" if interval else "Evidence boundary")
        if interval:
            text(44,262,f"{interval[0]:+.4f}% to {interval[1]:+.4f}%",22,INK,"Helvetica-Bold")
            para(290,"The routing bound sums all same-side paths at every energy. A per-port reflection reading cannot replace it. No guaranteed experimental interval is claimed.")
        else:
            para(250,d["scope"],12)
        label(44,362,"Affected observations")
        para(384,d.get("affected","All input rows. See the recorded candidate states."),10)
        label(44,460,"Interpretation")
        if row["model"]=="intake":
            info=d["preflight"]
            para(482,f'{info["rows"]} input samples. Preflight stopped at {info["code"]}. No thermal fit or electrical output was computed. Inspect result.json for the affected samples and metadata. Record any correction as a new acquisition.')
        else: para(482,"A separate observation model tests the stated assumptions. This screen cannot correct a finite-drive trace, choose between indistinguishable spectra or validate device performance. Inspect result.json for the full calculation and rejected alternatives.")
    line(44,622,568,622)
    label(44,645,"Next measurement")
    para(667,d["next_test"],11)
    text(44,725,"Review status    /    "+(row["reviews"][-1]["decision"]+"  (local simulation)" if row["reviews"] else "Pending independent review"),10,MUTED)
    c.showPage()

    top(2,"Calculation and traceability")
    label(44,132,"01   /   Inference scope")
    y=151
    for a in d["assumptions"][:5]:
        y=para(y,a,9.5)+3
    if ref:
        label(44,291,"02   /   Solved currents and numerical checks")
        delta=d["numerical"]["grid_max_delta"]
        notes=[
            ("Power and hot electronic heat",f'{d["power"]:.9f} and {d["heat"]:.9f} in units of kB² Tc²/h'),
            ("Bias and load current",f'{ledger["bias_uv"]:.5f} µV    /    {ledger["current_pa"]:.5f} pA'),
            ("Cold-bath losses at A and B"," and ".join(f"{v:.4f} aW" for v in ledger["leak_aw"])),
            ("Largest balance residual",f'{d["residual"]:.3e}    /    Jacobian condition {d["condition"]:.2f}'),
            ("Gauss vs. Simpson check",f'{delta:.3e} max. difference    /    {len(d["candidates"])} initial states'),
            ("Highest local influence","CSV lines "+", ".join(str(int(t[0])) for t in d["influence"]["top_by_derivative"][:5]))]
        for n,(a,b) in enumerate(notes):
            y=315+21*n
            text(44,y,a,9.5,MUTED)
            text(226,y,b,9.5)
            line(44,y+7,568,y+7)
        para(450,"Local convergence cannot establish global uniqueness. The power comparison matches external channel count. Two internal modes and two cold links are additional resources. No efficiency claim is made.",9.5)
    else:
        label(44,329,"02   /   Model separation")
        para(351,"Only the named synthetic check was evaluated. No scan-derived thermal prediction was made. The result records the exact inputs and source hashes. The scientific status is independent of the approval log.",10)
    label(44,510,"03   /   SHA-256 identity")
    for i,(caption,value) in enumerate([("Result and run policy",row["digest"]),
                         ("Numerical source tree",row["spec"]["code"]["source_sha256"]),
                         ("Original scan" if "scan.csv" in row["spec"]["inputs"] else "Diagnostic specification",
                          row["spec"]["inputs"].get("scan.csv",row["id"]))]):
        text(44,532+34*i,caption,9,MUTED)
        text(44,545+34*i,value,9,INK,"Courier")
    label(44,649,"04   /   Reproduce from the matching trusted release")
    text(44,669,"python -m lab verify /path/to/evidence.zip",10,INK,"Courier")
    para(690,"Check the signing key against a separately retained fingerprint. Inspect the raw files, result.json and reviews.json. Matching digests alone cannot authenticate the experiment or the operator.",9.5,MUTED)
    c.showPage()
    c.save()
    return out.getvalue()
