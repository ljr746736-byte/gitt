"""Compare this release with the archived PriceDesk pricing.js supplied as argv[1]."""
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
from decimal import Decimal

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.store_dialogue import contribution
from backend.merchant_decisions import evaluate

def main(source):
    assert hashlib.sha256(source.read_bytes()).hexdigest() == "318e74e39dfddf94f87d9aa0ffefcb8b116c32476ca5f5ed58a8b55fee6a5133"
    rng = random.Random(174)
    inputs = []
    for _ in range(256):
        buy = rng.randint(1,2000)/100
        pack = rng.randint(0,300)/100
        ship = rng.randint(0,600)/100
        a = rng.randint(100,4000)/100
        b = round(a + rng.randint(1,4000)/100, 2)
        inputs.append(dict(name="服装",buy=buy,pack=pack,ship=ship,fee=rng.choice([0,2.5,5,8,11.8,13]),
                           a=a,b=b,baseQty=rng.randint(1,30)))
    runner = """const {compare}=require(process.argv[1]);
    const rows=JSON.parse(require('fs').readFileSync(0,'utf8'));
    console.log(JSON.stringify(rows.map(row=>compare(row,false))));"""
    refs = json.loads(subprocess.check_output(["node","-e",runner,str(source)],input=json.dumps(inputs).encode()))
    for case, ref in zip(inputs,refs,strict=True):
        costs = dict(unit_cost=case["buy"], fee_rate_pct=case["fee"],
                     other_variable_cost=float(Decimal(str(case["pack"]))+Decimal(str(case["ship"]))))
        cents = [int(contribution(costs,case[k])*100) for k in ("a","b")]
        assert cents == ref["amounts"], case
        question = dict(type="volume_threshold",old=case["b"],new=case["a"],units=case["baseQty"])
        assert evaluate(question,costs,None).get("required_units") == ref["needed"], case
    print("PASS 256 sets of inputs: 512 margins and 256 volume thresholds")

if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
