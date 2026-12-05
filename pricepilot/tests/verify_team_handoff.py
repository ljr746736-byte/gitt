"""Replay the same synthetic garment against both teammates' checked-out engines."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"pricepilot"))
from native_host import Device

LI = """
const G=require(process.argv[1]), p=JSON.parse(require('fs').readFileSync(0,'utf8')).Product;
const cents=x=>x==null?null:Math.round(x*100);
const g={purchase:cents(p.purchase_per_piece_yuan),extra:cents(p.other_variable_cost_per_piece_yuan),
         statedTotal:cents(p.stated_unit_variable_cost_yuan),feeBps:cents(p.fee_rate_pct)};
console.log(G.scenario(g,18900).contribution/100);
"""
SUN = """
import json,sys,tempfile
from pathlib import Path
from backend.merchant_evidence import normalize_evidence,save_evidence
from backend.merchant_decision import optimize_imported_garment
payload=json.load(sys.stdin)
normalized=normalize_evidence(payload)
assert normalized["market_quotes"][0]["source_name"]=="测试店 A"
assert normalized["exact_market_reference"] is None
with tempfile.TemporaryDirectory() as d:
    db=Path(d)/"team.sqlite"
    saved=save_evidence(normalized,db)
    result=optimize_imported_garment(saved["import_id"],[189],db_path=db)
assert result["inventory"] is None
print(next(p["unit_contribution"] for p in result["evaluated_portfolios"][0]["products"] if p["is_own"]))
"""


def check(li,sun):
    fixture=json.loads((ROOT/"TEAM-EXAMPLE.json").read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        device=Device(tmp,"")
        try:
            for choice,rate,expected in (("itemized",2,97.22),("stated",2,95.22),("stated",3,93.33)):
                turn=device.handle("/api/agent/message",{"action":"contract","extra":{"confirmed":True,"cost_choice":choice,"payload":fixture}})
                sid=turn["session_id"]
                if rate==3:
                    turn=device.handle("/api/agent/message",{"session_id":sid,"message":"抽成从2%改成3%，再算一次"})
                assert f"{expected:.2f}" in turn["reply"]
                data=json.dumps(device.handle("/api/team/export",{"session_id":sid}),ensure_ascii=False)
                l=subprocess.run(["node","-e",LI,str(li/"web/garment.js")],input=data,capture_output=True,text=True,check=True)
                s=subprocess.run([sys.executable,"-c",SUN],cwd=sun,input=data,capture_output=True,text=True,check=True)
                assert float(l.stdout)==float(s.stdout)==expected
                print(f"{choice} · {rate}% · Windows / 李叔 / 孙老师 = {expected:.2f}")
        finally:
            device.guest.stop()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--li",type=Path,required=True)
    parser.add_argument("--sun",type=Path,required=True)
    args=parser.parse_args()
    check(args.li.resolve(),args.sun.resolve())
