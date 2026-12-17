"""Regression tests. All inputs, including dummy evidence blobs, are synthetic."""
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import preflight as p

ROOT = Path(__file__).resolve().parent
S = ROOT/"fixtures"/"synthetic.csv"
M = S.with_suffix(".json")

class Contract(unittest.TestCase):
    def setUp(self):
        self.data=json.loads(M.read_text())

    def reject(self,reason,func,*args):
        with self.assertRaises(p.Rejected) as c:
            func(*args)
        self.assertEqual(reason,c.exception.code)

    def test_schema(self):
        self.assertEqual(p.schema(),json.loads((ROOT/"scan.schema.json").read_text()))

    def test_fixture(self):
        v=p.preflight(M,S)
        self.assertAlmostEqual(v["step_max_kBTcold"],.05)
        self.assertIn("SYNTHETIC",v["flags"])
        self.assertNotIn("replay",v)

    def test_engine(self):
        v=p.preflight(M,S,replay=True)
        self.assertAlmostEqual(v["replay"]["fine"]["gain"],.0406055968,places=8)
        self.assertIn("NO_SOLVED_POWER_INTERVAL",v["flags"])

    def test_bad_plateau(self):
        b=ROOT/"fixtures"/"corrupted.csv"
        rows=p.numbers(b.read_bytes(),1601)
        self.assertLess(max(abs(v[1]-u[1])/(v[0]-u[0]) for u,v in zip(rows,rows[1:])),.5)
        self.reject("thermal_slope",p.preflight,b.with_suffix(".json"),b)

    def test_cumulative_drift(self):
        # All adjacent intervals overlap but a trend violates the total allowable rise.
        rows=[(.01*i,.0004*i,.5) for i in range(6)]
        for a,b in zip(rows,rows[1:]):
            p.compatible([a,b],.0005)
        self.reject("thermal_slope",p.compatible,rows,.0005)

    def test_sharp_halfline(self):
        rows=[(i/100,1/(1+math.exp(-.02*i)),1/(1+math.exp(.02*i))) for i in range(-500,501)]
        p.compatible(rows,1e-13)

    def test_profile(self):
        errors=dict(cold_mK=8,calibration_mK=10,axis="gate_mV",offset_unit="mV",
                    representation="raw_current",conductance_unit="S",mask_count=1,
                    fixed_filter_under_load=False,thermal_kernel_only=1,modes_per_lead=True,
                    bias_kBTcold=1.2,error_type="standard_deviation")
        for key,val in errors.items():
            with self.subTest(key=key):
                self.reject("unsupported_profile",p.validate,{**self.data,key:val})

    def test_drive(self):
        d=dict(self.data,drive_uV_rms=.03)
        self.reject("drive",p.validate,d)
        d["drive_handling"]="corrected_to_zero"
        p.validate(d)

    def test_noise(self):
        for error in (0,-1,None,True,float("nan"),float("inf")):
            self.reject("error_abs",p.validate,dict(self.data,error_abs=error))

    def test_fields_and_duplicates(self):
        self.reject("fields",p.validate,dict(self.data,foo=2))
        del self.data["error_abs"]
        self.reject("fields",p.validate,self.data)
        self.reject("duplicate_field",p.unique,[("bias",1),("bias",2)])

    def test_bad_csv(self):
        h=b"offset_uev,t_norm,r_norm\n"
        for code,b in [("row",b"-61,0,0,0"),("row",b"-61,NaN,0"),
                       ("finite",b"1e999,0,0"),("coverage",b"-1,0,0"),
                       ("order",b"61,0,0"),("order",b"65,0,0")]:
            self.reject(code,p.numbers,h+b+b"\n61,1,1\n",2)
        self.reject("header",p.numbers,b"offset_uev,t_norm,t_norm\n",2)
        self.reject("row_count",p.numbers,h+b"-61,0,0\n61,1,1\n",3)

    def test_budget(self):
        self.reject("budget",p.compatible,[(0,.4,.5),(.1,.4,.5)],.0005)
        self.reject("range",p.compatible,[(0,1.3,.5),(.01,1,.5)],.0005)

    def test_measured_needs_bytes(self):
        with TemporaryDirectory() as tmp:
            m,r,e=[Path(tmp)/k for k in ("metadata","raw","evidence")]
            r.write_bytes(b"dummy raw")
            e.write_bytes(b"dummy calibration only")
            m.write_text(json.dumps(dict(self.data,source="measured",raw_sha256=p.digest(r.read_bytes()),
                                     evidence_sha256=p.digest(e.read_bytes()))))
            self.reject("provenance",p.preflight,m,S)
            self.assertIn("EVIDENCE_REVIEW_REQUIRED",p.preflight(m,S,r,e)["flags"])
            e.write_bytes(b"changed")
            self.reject("hash_mismatch",p.preflight,m,S,r,e)

    def test_cli_rejects_hash_mismatch(self):
        r=subprocess.run([sys.executable,str(ROOT/"preflight.py"),str(M),
                          str(ROOT/"fixtures"/"corrupted.csv")],text=True,capture_output=True)
        self.assertEqual(2,r.returncode)
        self.assertEqual("hash_mismatch",json.loads(r.stdout)["reason"])

if __name__=="__main__":
    unittest.main()
