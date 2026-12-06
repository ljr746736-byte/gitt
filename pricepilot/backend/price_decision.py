"""Compare one SKU's candidate prices using store evidence and the HCMP choice model."""
import math
import re
from decimal import Decimal, ROUND_CEILING
from statistics import median
from collections import defaultdict

from backend.hcmp.model import ConsumerSegment, ProductAlternative, choice_probabilities
from backend import trial_periods, price_poll, field_evidence, retail_evidence, shop_competition, store_dialogue

REQUEST = re.compile(r"最优.{0,4}(?:价|定)|综合.{0,14}(?:定价|建议|比较|试卖)|各档.{0,5}(?:结果|后果|销量|收益)|"
                     r"定价.{0,5}(?:后果|依据|结果)|怎么定价|应该定多少|建议(?:售价|卖多少)|(?:怎么|如何)(?:给.{0,8})?定价|(?:这几档|哪个价|哪一档|哪档|哪一价位).{0,8}(?:合适|好|试卖|赚钱)|比较各档售价|建议.{0,3}定多少|各(?:个|种)价格.{0,8}(?:结果|影响)|(?:该|应该)卖多少")
FOLLOW_UP = re.compile(r"(?:那|所以|能说说)?(?:凭什么|为什么(?:选(?:这个|这档)?价)?|怎么算(?:出)?来(?:的)?|依据(?:是什么)?|各档(?:呢|会怎样)|有多大把握)[？?！!。 ]*")
MODEL_REVISION = "sunhuizhangai-oss/price-pilot@94b5668 (HCMP), @99feee1 (trial periods)"
CORE = ("unit_cost", "other_variable_cost", "fee_rate_pct")
EXCLUDED_NOTE = re.compile(r"售罄|断货|缺货|断码|模拟|假设")
FULL_STOCK = re.compile(r"(?:未曾|未|没有|无|未发生|全程无)(?:断货|缺货|售罄|断码)")


def comparable_trial(row):
    note = FULL_STOCK.sub("", row.get("note", ""))
    return (row["method"] == "trial" and row.get("comparable") is True
            and not row.get("is_simulated") and not row.get("stockout") and not EXCLUDED_NOTE.search(note))


def observations(evidence):
    recorded = list(evidence.get("observations", []))
    chat = evidence.get("chat_trial") or {}
    # A chat recap can describe the same experiment as a saved form. Never add both denominators.
    form_prices = {r["price"] for r in recorded if r["method"] == "trial"}
    if not (chat.get("issue") or chat.get("buyers_only") or chat.get("simulated")):
        for price, visitors, net in chat.get("rows", []):
            if price not in form_prices and visitors > 0 and 0 <= net <= visitors:
                recorded.append(dict(method="trial", price=price, n=visitors, yes=net,
                                     comparable=bool(chat.get("comparable")), note="聊天提供的净售件数"))
    return recorded


def inputs_for_ai(evidence, poll=None):
    """Only same-product numeric aggregates enter the model context, never raw customer records."""
    totals = defaultdict(lambda: [0, 0])
    period_lines = []
    for group in trial_periods.grouped_periods(evidence):
        for level in group["levels"]:
            linestr = f"{group['store']} {group['label']}，{level['price']:g} 元，{level['n']} 个完整时段，平均实卖 {level['meanUnits']:g} 件"
            period_lines.append(linestr)
    for row in observations(evidence):
        key = (row["method"], row["price"], (comparable_trial(row) if row["method"] == "trial" else row.get("comparable") is True))
        totals[key][0] += row["yes"]
        totals[key][1] += row["n"]
    lines = [f"{field_evidence.METHODS[method]} {price:g}元 {yes}/{n}，{'可比' if comparable else '条件待核'}"
             for (method, price, comparable), (yes, n) in sorted(totals.items())]
    for row in (poll or {}).get("groups", []):
        if row["n"]:
            lines.append(f"匿名询价 {row['price']:g}元 {row['yes']}/{row['n']} 人口头愿买")
    retail = retail_evidence.summarize(evidence)
    if retail["reference"] is not None:
        valid = [q for q in retail["quotes"] if not q["reason"]]
        example = next(q for q in valid if q["total"] == retail["reference"])
        lines.append(f"已核对同款普通含运报价 {len(valid)} 条，参考 {retail['reference']:g} 元（{example['source']}，{example.get('observed_at') or '日期待核'}）。")
    if retail["verified"]:
        lines.append(f"已核对实收 {retail['verified']} 笔，共 {retail['receipts']:.2f} 元；缺客流不能推算转化率")
    levels = defaultdict(list)
    for quote in evidence.get("quotes", []):
        levels[(quote["match"], quote["price_type"])].append(quote["price"])
    for (match, kind), values in sorted(levels.items()):
        lines.append(f"店主选用{'同款' if match=='exact' else '相似款'} {kind} {len(values)} 条，中位 {median(values):g} 元。")
    case = evidence.get("competition_assumptions")
    if case:
        lines.append(f"店主竞争假设：对手价 {case.get('competitor')}，参照价 {case.get('reference')}，客群数 {len(case.get('groups', []))}")
    if evidence.get("team_import", {}).get("is_simulated"):
        lines.insert(0, "团队导入资料标记为模拟。")
    return lines + period_lines


def visitor_estimates(rows, evidence):
    """Populate observed conversion or two-point logit interpolation for each price."""
    samples = defaultdict(lambda: [0, 0])
    for obs in observations(evidence):
        if comparable_trial(obs):
            samples[obs["price"]][0] += obs["yes"]
            samples[obs["price"]][1] += obs["n"]
    for row in rows:
        price = row["price"]
        if price in samples:
            paid, visitors = samples[price]
            row.update(visitors=visitors, paid=paid, per100=round(100*paid/visitors, 2),
                       per100_contribution=round(100*paid*row["unit"]/visitors, 2))
    # Interpolate only inside two measured prices, using log-odds in the original HCMP
    # choice model. With no measured competitor, outside means "did not buy here".
    # A stockout, upward slope, missing denominator or sparse pair cannot calibrate it.
    interpolated = []
    anchors = sorted(p for p,(yes,n) in samples.items() if n >= 100 and 5 <= yes <= n-5)
    for row in rows:
        if not row["eligible"]:
            continue
        price = row["price"]
        if price in samples:
            continue
        left = max((p for p in anchors if p < price), default=None)
        right = min((p for p in anchors if p > price), default=None)
        if left is None or right is None:
            continue
        y1,n1 = samples[left]
        y2,n2 = samples[right]
        a,b = math.log(y1/(n1-y1)), math.log(y2/(n2-y2))
        beta = (a-b)/(right-left)
        if beta <= 0:
            continue
        segment = ConsumerSegment("observed_store",100,beta,intercept=a+beta*left,evidence_label="trial_interpolation")
        prob = choice_probabilities(segment,[ProductAlternative("own", price)])["alternatives"][0]["choice_probability"]
        row.update(per100=round(100*prob,2), per100_contribution=round(100*prob*row["unit"],2),
                   anchors=(left,right))
        interpolated.append(price)
    return samples, interpolated


def visitor_comparison(viable, interpolated, stock, goal, details):
    method = "calibrated_hcmp" if interpolated else "observed"
    metric = "per100" if goal == "销量" else "per100_contribution"
    top = max(r[metric] for r in viable)
    winners = [r for r in viable if r[metric] == top]
    sparse = any(r["visitors"] < 100 or r["paid"] < 5 for r in viable if "paid" in r)
    chosen = winners[0]["price"] if len(winners) == 1 and not sparse else None
    why = f"按可比试卖、每人一件折算，每百位顾客的{goal}最高。"
    if interpolated:
        why = f"用同渠道试卖的购买比例和 HCMP 估算中间档，按每百位顾客的{goal}比较。"
    if chosen is None:
        why = "试卖样本较少，先补齐同渠道试卖记录。" if sparse else "本次试卖的候选档并列。"
    for r in viable:
        if "anchors" in r:
            low, high = r["anchors"]
            details.append(f"{r['price']:g} 元：按 {low:g} 和 {high:g} 元两档试卖内插，每百人预计售 {r['per100']:g} 件，贡献 {r['per100_contribution']:.2f} 元；这档还要实卖验证。")
            continue
        lo, hi = price_poll.wilson(r["paid"],r["visitors"])
        details.append(f"{r['price']:g} 元：接触 {r['visitors']} 人，付款 {r['paid']} 人；每百人售 {r['per100']:g} 件，贡献 {r['per100_contribution']:.2f} 元。该档购买比例的 95% Wilson 区间约为 {lo:g}%–{hi:g}%。")
    if stock is not None:
        # Historical comparisons remain per visitor. For a future batch cap sales at on-hand stock.
        for r in viable:
            r["remaining"] = round(max(0.0, stock-r["per100"]),2)
            r["stock_units_per100"] = min(stock, r["per100"])
            r["stock_contribution_per100"] = (r["per100_contribution"] if stock >= r["per100"] else round(stock*r["unit"],2))
            details.append(f"若再来 100 位顾客且只剩 {stock:g} 件，{r['price']:g} 元档预计最多售 {r['stock_units_per100']:g} 件，贡献约 {r['stock_contribution_per100']:.2f} 元。")
        if not sparse:
            metric = "stock_units_per100" if goal == "销量" else "stock_contribution_per100"
            stock_top = max(r[metric] for r in viable)
            best = [r for r in viable if r[metric] == stock_top]
            chosen = best[0]["price"] if len(best)==1 else None
            why = f"按下一批 100 位顾客和可售库存 {stock:g} 件测算，" + (f"这档{goal}最高。" if chosen is not None else "多档结果并列。")
    return method, chosen, why


def compare(product, evidence, poll=None):
    """Trial outcomes use net paid units per 100 exposed visitors, scenario units use stated period."""
    raw = product.get("candidate_prices") or []
    case = evidence.get("competition_assumptions")
    tested = [row["price"] for row in observations(evidence)]
    asked = [r["price"] for r in (poll or {}).get("groups",[]) if r["n"]]
    periods = trial_periods.grouped_periods(evidence)
    historical = [level["price"] for group in periods for level in group["levels"]]
    market_levels = sorted({q["total"] for q in retail_evidence.summarize(evidence)["quotes"] if not q["reason"]})
    selected = [q["price"] for q in evidence.get("quotes",[]) if q.get("match") == "exact"
                and not q.get("conditions") and q.get("price_type") in ("页面标价","普通标价","普通售价","public")]
    prices = raw or (case or {}).get("prices") or sorted(set(tested + asked + historical + market_levels + selected))
    if any(product.get(k) is None for k in CORE) or not prices:
        return None
    prices = sorted({float(price) for price in prices})
    if product.get("coupon", {}).get("amount", 0) > min(prices):
        return None
    goal = "销量" if product.get("goal") == "orders" else "总贡献"
    simulated = evidence.get("team_import", {}).get("is_simulated", False)
    rows = []
    for price in prices:
        unit = float(store_dialogue.contribution(product, price))
        rows.append(dict(price=price, unit=unit, eligible=unit > 0 and unit >= (product.get("min_unit_contribution") or 0)))
    viable = [r for r in rows if r["eligible"]]
    stock = product.get("quantity")
    if stock is None and evidence.get("team_import", {}).get("on_hand") == 0:
        stock = 0
        product = {**product, "quantity": stock}
    allow_trials = not (simulated or product.get("coupon", {}).get("amount"))
    period_results = trial_periods.compare_periods(periods, rows, stock, goal) if allow_trials else []
    samples, interpolated = visitor_estimates(rows, evidence) if allow_trials else ({}, [])
    details = []
    chosen = None
    if stock == 0:
        method = "no_stock"
        why = "已确认当前可售库存为零，本轮各档可售 0 件、总贡献 0 元。补货后再比价。"
        for row in rows:
            row.update(units=0, contribution=0, remaining=0, eligible=False)
    elif len(viable) >= 2 and all("per100" in r for r in viable) and not simulated:
        method, chosen, why = visitor_comparison(viable, interpolated, stock, goal, details)
    elif period_results and any(any(r.get("units") is not None for r in g["rows"]) for g in period_results):
        method = "trial_periods"
        prices_by_group = {g["trial_price"] for g in period_results}
        chosen = next(iter(prices_by_group)) if len(prices_by_group) == 1 else None
        rows = period_results[0]["rows"]
        why = ("在有实卖依据且满足底线的候选价中，这档按可比时段算的" + goal + "最高。"
               if chosen is not None else "各门店或时段的资料未支持同一个试卖价。")
        for group in period_results:
            details.append(group["label"] + "，按一个完整供货时段比较。")
            for r in group["rows"]:
                if "units" in r:
                    details.append(f"{r['price']:g} 元：{r['basis']}，约售 {r['units']:g} 件，贡献 {r['contribution']:.2f} 元。参考 {r['periods']} 个时段（{r['dates'][0]} 至 {r['dates'][1]}）。")
                else:
                    details.append(f"{r['price']:g} 元：{r['basis']}，销量待试。")
        details.append("不同门店、时段分别计算。价格、天气或客流可能一起变化，观察结果需用下一轮试卖验证。")
    elif case and len(prices) >= 2 and len(prices) <= 8 and not product.get("coupon", {}).get("amount"):
        method = "hcmp"
        # Merchant-entered scenario is explicit. A different online SKU or coupon must not silently replace the peer.
        settings = {**case, "prices": prices}
        if product.get("quantity") is not None:
            settings["stock"] = product["quantity"]
        result = shop_competition.evaluate(product, settings)
        rows = result["outcomes"]
        chosen = result["trial_price"]
        why = f"按店主填写的客群、对手价和库存情景，这一档预计{goal}最高。" if chosen is not None else "当前情景下没有唯一可选档。"
        for r in rows:
            remaining = "" if r["remaining"] is None else f"，期末余 {r['remaining']:g} 件"
            details.append(f"{r['price']:g} 元：预计售 {r['units']:g} 件，单件贡献 {r['unit']:.2f} 元，总贡献 {r['contribution']:.2f} 元{remaining}。")
        details.append(f"HCMP 分群选择模型。参照价 {case['reference']} 元，对手 {case['competitor']} 元。每组顾客可买本店、买对手或不买。件数受可售库存限制，客群偏好仍待实测。")
    else:
        method = "cost_only"
        if not viable:
            why = "候选价都没有正贡献，或低于你设的单件底线。"
        elif len(viable) == 1 and len(rows) >= 2:
            chosen = viable[0]["price"]
            why = "在给出的售价中，只有这一档有正贡献且达到已知底线。"
        elif viable and market_levels and not samples and not simulated:
            reference = retail_evidence.summarize(evidence)["reference"]
            distance = min(abs(r["price"] - reference) for r in viable)
            closest = [r for r in viable if abs(abs(r["price"] - reference)-distance) < 1e-8]
            if len(closest) == 1:
                chosen = closest[0]["price"]
                why = f"这档过了单件贡献底线，且最接近已核对的同款普通含运价参考 {reference:g} 元。销量和总贡献待试卖验证。"
            else:
                why = "两档与同款普通含运报价参考等距，可先在相同条件下各试一批。"
        elif len(rows) == 1:
            why = f"目前只看到 {rows[0]['price']:g} 元这一档，每件可留 {rows[0]['unit']:.2f} 元。再给一档可接受的售价做对照。"
        else:
            why = "要判断哪档总共赚得多，还差各档同条件下的客流和实付件数。"
        if len(viable) >= 2:
            low, high = viable[0], viable[-1]
            ratio = Decimal(str(high["unit"])) / Decimal(str(low["unit"]))
            if ratio > 1:
                why += f" 若 {high['price']:g} 元卖 10 件，{low['price']:g} 元至少要卖 {(ratio*10).to_integral_value(rounding=ROUND_CEILING)} 件才追平。"
    for row in rows:
        if method in ("cost_only", "no_stock") or not row["eligible"]:
            limitation = "，当前无货" if method == "no_stock" else ("" if row["eligible"] else "，未过贡献底线")
            details.append(f"{row['price']:g} 元：单件贡献 {row['unit']:.2f} 元{limitation}。")
    details.extend(inputs_for_ai(evidence, poll))
    details.append("单件贡献按商家结算收入扣进货、逐件费用及渠道费。总贡献用于支付房租等固定支出。")
    lead = f"建议先试 {chosen:g} 元。" if chosen is not None else "暂时不能选出唯一试卖价。"
    short = lead + why
    if chosen is not None and product.get("quantity") is not None and method in ("observed","calibrated_hcmp"):
        win = next(r for r in viable if r["price"] == chosen)
        short += f" 预计售 {win['stock_units_per100']:g} 件，留下 {win['stock_contribution_per100']:.2f} 元，建议小批复测。"
    elif chosen is not None and method in ("observed", "hcmp"):
        win = next(r for r in rows if r["price"] == chosen)
        short += (f" 本次试卖每百位顾客售 {win['per100']:g} 件，留下 {win['per100_contribution']:.2f} 元。"
                  if method == "observed" else f" 本情景预计售 {win['units']:g} 件，留下 {win['contribution']:.2f} 元。")
    elif chosen is not None and method == "calibrated_hcmp":
        win = next(r for r in viable if r["price"] == chosen)
        short += f" 该档每百人约售 {win['per100']:g} 件，贡献 {win['per100_contribution']:.2f} 元，先小批复测。"
    if chosen is not None and method == "calibrated_hcmp" and chosen in interpolated and goal == "总贡献":
        observed = [r for r in viable if "paid" in r]
        if observed:
            baseline = max(observed, key=lambda r:r.get("stock_contribution_per100",r["per100_contribution"]))
            target = Decimal(str(baseline.get("stock_contribution_per100",baseline["per100_contribution"])))
            minimum = (target / Decimal(str(win["unit"]))).to_integral_value(rounding=ROUND_CEILING)
            short += f" 同样来 100 人，实卖不足 {minimum} 件就达不到 {baseline['price']:g} 元档的贡献。"
    if chosen is not None and method == "trial_periods" and len(period_results) == 1:
        win = next(r for r in rows if r["price"] == chosen)
        short += f" {win['exposure']}每时段约 {win['units']:g} 件，贡献约 {win['contribution']:.2f} 元。"
    if method == "cost_only" and len(viable) >= 2:
        baseline = viable[-1]
        target = Decimal(str(baseline["unit"])) * 10
        for r in viable:
            required = (target / Decimal(str(r["unit"]))).to_integral_value(rounding=ROUND_CEILING)
            r.update(required_units=int(required), baseline_price=baseline["price"])
            details.append(f"以 {baseline['price']:g} 元卖 10 件为例，{r['price']:g} 元须卖 {required} 件才能追平。")
        if stock is not None and stock < viable[0]["required_units"] and stock >= 10:
            short += f" 当前库存 {stock:g} 件，最低价即便卖光也追不平。"
    if method in ("observed", "calibrated_hcmp") and period_results and chosen is not None:
        disagree = [g for g in period_results if g["trial_price"] is not None and g["trial_price"] != chosen]
        if disagree:
            short += " 按营业时段复核得到不同结果，先做小批对照。"
            for g in disagree:
                details.append(f"按{g['label']}每时段的实卖表现，该组倾向 {g['trial_price']:g} 元；每时段客流可能不同。")
    if simulated:
        short = "模拟商品试算。" + short
    if method in ("observed", "calibrated_hcmp"):
        details.append("按每人一件折算。每档购买比例区间只描述该档抽样波动，价格之间的差异还可能来自时段和客群。")
    if method == "cost_only" and (market_levels or evidence.get("quotes")):
        details.append("同款可比价用于选择测试价位，会员、相似款和附条件报价单列。")
    if method == "hcmp":
        details.append("各组在参照价的选择人数校准偏好，以店主填写的加价幅度校准价格敏感度。假设改变时应重新试算。")
    if method in ("observed", "calibrated_hcmp") and chosen is not None:
        if "复测" not in short:
            short += " 建议在相近客流下小批复测。"
    scopes = {"hcmp":"店主假设的一轮客流", "observed":"每 100 位可比顾客",
              "calibrated_hcmp":"每 100 位可比顾客", "trial_periods":"每个可比营业时段",
              "cost_only":"每件，销量待验证", "no_stock":"当前库存"}
    return dict(type="price_decision", scope=scopes[method], model_revision=MODEL_REVISION, groups=period_results if method=="trial_periods" else [], title="各档定价结果", method=method, objective=goal, rows=rows,
                trial_price=chosen, text=short, calculation="\n".join(details))
