"""演示采用合成数据；货币以整数分存储。"""
from decimal import Decimal
from pathlib import Path

import extruct
import httpx

FIXTURE = Path(__file__).parent / "fixtures" / "market.html"
AS_OF = "2026-12-04T12:00:00+08:00"


def market_evidence(mode="fixture"):
    """本地 HTTP 替身模拟来源的响应，任何模式都不会请求外部商品网站。"""
    def serve(request):
        if mode == "timeout":
            raise httpx.ReadTimeout("fixture timeout", request=request)
        if mode == "429":
            return httpx.Response(429)
        return httpx.Response(200, content=FIXTURE.read_bytes(),
                              headers={"Content-Type": "text/html; charset=utf-8"})

    try:
        with httpx.Client(transport=httpx.MockTransport(serve), timeout=3) as client:
            response = client.get("https://example.invalid/market")
            response.raise_for_status()
            observations = extruct.extract(response.text, syntaxes=["json-ld"])["json-ld"]
    except httpx.TimeoutException:
        return {"source_status": "timeout", "rows": []}
    except httpx.HTTPStatusError as error:
        return {"source_status": str(error.response.status_code), "rows": []}

    rows = {}
    for obj in observations:
        for item in obj.get("@graph", [obj]):
            offer = item.get("offers", {})
            if (item.get("@type"), item.get("name"), item.get("size"),
                offer.get("priceCurrency")) != ("Product", "椰子脆片", "50g", "CNY"):
                continue
            key = (item["sku"], offer["url"])
            rows[key] = {"sku": item["sku"], "listed_cents": int(Decimal(offer["price"]) * 100),
                         "url": offer["url"], "as_of": AS_OF, "simulated": True}
    return {"source_status": "fixture", "rows": list(rows.values())}


def calculate(case, observations, cost=1200, stock=30):
    """候选价、运费口径、护栏是演示配置。反馈样例只判断是否值得提出一步试调。"""
    if cost < 0 or stock < 0:
        raise ValueError("成本和库存必须非负")
    candidates = [p for p in (1900, 2900) if p > cost]
    margins = {str(p): p - cost for p in candidates}
    base = {"cost_cents": cost, "stock": stock, "candidate_cents": candidates,
            "unit_contribution_cents": margins, "source_status": observations["source_status"],
            "comparable_offers": len(observations["rows"]), "simulated": True,
            "proposed_cents": None, "elasticity": None}
    if not stock or not candidates:
        return {**base, "basis": "blocked", "next": "check_constraints"}
    if case == "cold":
        return {**base, "basis": "no_history", "next": "trial",
                "trial_range_cents": [min(candidates), max(candidates)]}
    fixtures = {"sparse": (8, 0, 8, 0, 7), "review": (100, 8, 100, 5, 7),
                "cooldown": (100, 8, 100, 5, 1)}
    visits_a, units_a, visits_b, units_b, age_days = fixtures[case]
    current = 1900
    if current not in candidates:
        return {**base, "basis": "blocked", "next": "check_constraints"}
    totals = [units_a * (1900 - cost), units_b * (2900 - cost)]
    feedback = {**base, "visits": [visits_a, visits_b], "units": [units_a, units_b],
                "total_contribution_cents": totals, "days_since_change": age_days,
                "current_cents": current}
    if min(visits_a, visits_b) < 100 or age_days < 3 or stock < 5:
        return {**feedback, "basis": "hold", "next": "observe"}
    if totals[1] * visits_a <= totals[0] * visits_b:
        return {**feedback, "basis": "hold", "next": "observe"}
    return {**feedback, "basis": "trial_signal", "next": "small_step",
            "proposed_cents": min(current + 200, max(candidates))}
