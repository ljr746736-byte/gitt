"""Evidence-based pricing risk rules for PricePilot V0.3.

Rules flag observable exposures; they do not claim causal effects or predict
that a risk will occur. Missing inputs remain unknown and are not treated as zero.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any


def _number(data: dict, key: str, *, minimum: float | None = None,
            maximum: float | None = None) -> float | None:
    value = data.get(key)
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} 必须是数字")
    if minimum is not None and result < minimum:
        raise ValueError(f"{key} 不能小于 {minimum}")
    if maximum is not None and result > maximum:
        raise ValueError(f"{key} 不能大于 {maximum}")
    return result


def assess_pricing_risks(payload: dict) -> dict:
    """Return transparent rule-based risk flags from merchant-supplied evidence."""
    risks: list[dict[str, Any]] = []
    coverage: dict[str, str] = {}

    def add(kind: str, title: str, severity: str, evidence: str,
            impact: str, action: str, confidence: str = "medium"):
        risks.append({
            "risk_type": kind, "title": title, "severity": severity,
            "evidence": evidence, "possible_business_impact": impact,
            "recommended_action": action, "evidence_level": confidence,
            "source": "merchant_input",
        })

    competitor_drop = _number(payload, "competitor_price_change_pct", minimum=-100, maximum=500)
    if competitor_drop is None:
        coverage["competition"] = "unknown"
    elif competitor_drop <= -15:
        add("competition_price_drop", "竞品价格明显下降", "high",
            f"商家记录竞品价格变化 {competitor_drop:.1f}%",
            "若属于可比同款，可能压缩本商品的相对价格竞争力。",
            "先核验款号、规格、优惠条件和采集时间，再评估价格或差异化策略。")
        coverage["competition"] = "flagged"
    elif competitor_drop <= -5:
        add("competition_price_drop", "竞品价格有所下降", "medium",
            f"商家记录竞品价格变化 {competitor_drop:.1f}%",
            "可能改变消费者的比价参考。",
            "更新同款报价并观察客流、试穿和成交转化。")
        coverage["competition"] = "flagged"
    else:
        coverage["competition"] = "no_threshold_flag"

    quote_age = _number(payload, "oldest_quote_age_days", minimum=0)
    if quote_age is None:
        coverage["quote_freshness"] = "unknown"
    elif quote_age > 30:
        add("stale_market_quotes", "市场报价可能过期", "high",
            f"最旧报价距今 {quote_age:.0f} 天",
            "使用过期价格可能导致市场定位判断失真。",
            "重新查询并记录观察日期；旧报价仅保留为历史参考。")
        coverage["quote_freshness"] = "flagged"
    elif quote_age > 7:
        add("stale_market_quotes", "市场报价需要更新", "medium",
            f"最旧报价距今 {quote_age:.0f} 天",
            "促销和库存变化可能使当前可比价格不同。",
            "更新主要竞品报价，特别是同款和官方渠道。")
        coverage["quote_freshness"] = "flagged"
    else:
        coverage["quote_freshness"] = "recent_by_input"

    unverified_share = _number(payload, "unverified_quote_share_pct", minimum=0, maximum=100)
    if unverified_share is None:
        coverage["quote_match_quality"] = "unknown"
    elif unverified_share >= 50:
        add("weak_quote_match", "市场报价可比性不足", "high",
            f"{unverified_share:.0f}% 报价尚未核实或匹配",
            "相似款或不明规格混入同款价格带，会误导定价。",
            "先核对品牌、款号、面料、规格及价格条件；未核实报价单独展示。")
        coverage["quote_match_quality"] = "flagged"
    elif unverified_share > 20:
        add("weak_quote_match", "部分报价尚未核实", "medium",
            f"{unverified_share:.0f}% 报价尚未核实或匹配",
            "市场参考区间的稳定性有限。",
            "优先核验影响中位数和价格区间的报价。")
        coverage["quote_match_quality"] = "flagged"
    else:
        coverage["quote_match_quality"] = "acceptable_by_input"

    cost_change = _number(payload, "unit_cost_change_pct", minimum=-100, maximum=500)
    if cost_change is None:
        coverage["cost_change"] = "unknown"
    elif cost_change >= 10:
        add("cost_increase", "单位成本明显上升", "high",
            f"单位成本较基准上升 {cost_change:.1f}%",
            "若售价不变，单位贡献利润将受到挤压。",
            "更新采购价、运费和费用率，重新计算价格底线及利润空间。")
        coverage["cost_change"] = "flagged"
    elif cost_change >= 3:
        add("cost_increase", "单位成本有所上升", "medium",
            f"单位成本较基准上升 {cost_change:.1f}%",
            "持续上涨可能降低商品贡献利润。",
            "核对供应商报价并评估采购、售价或产品规格调整。")
        coverage["cost_change"] = "flagged"
    else:
        coverage["cost_change"] = "no_threshold_flag"

    season_days = _number(payload, "days_to_season_end", minimum=0)
    inventory = _number(payload, "inventory_units", minimum=0)
    if season_days is None or inventory is None:
        coverage["season_inventory"] = "unknown"
    elif season_days <= 14 and inventory > 0:
        add("season_inventory", "季节窗口临近结束且仍有库存", "high",
            f"距预计季节结束 {season_days:.0f} 天，当前库存 {inventory:.0f} 件",
            "商品过季后可能面临更长库存占用或折价风险。",
            "结合近期开售速度、补货周期和可接受折扣制定分阶段库存计划。")
        coverage["season_inventory"] = "flagged"
    elif season_days <= 30 and inventory > 0:
        add("season_inventory", "需要关注季节性库存", "medium",
            f"距预计季节结束 {season_days:.0f} 天，当前库存 {inventory:.0f} 件",
            "销售窗口缩短可能影响库存周转。",
            "每周复核售罄速度，避免仅凭日历日期直接降价。")
        coverage["season_inventory"] = "flagged"
    else:
        coverage["season_inventory"] = "no_threshold_flag"

    sample_size = _number(payload, "demand_sample_size", minimum=0)
    randomized = payload.get("randomized_price_test") is True
    if sample_size is None:
        coverage["demand_evidence"] = "unknown"
    elif sample_size < 20:
        add("thin_demand_evidence", "需求证据样本较少", "medium",
            f"当前提供的需求样本量为 {sample_size:.0f}",
            "小样本下的购买意愿或弹性估计可能不稳定。",
            "继续积累样本，并同时记录价格、客流、库存、促销和试穿数据。",
            "low")
        coverage["demand_evidence"] = "flagged"
    else:
        coverage["demand_evidence"] = "sample_size_recorded"

    if sample_size is not None and not randomized:
        add("observational_price_data", "价格与销量关系尚不能作因果解释", "medium",
            "未声明随机分配价格；观察数据可能受到客流、促销、季节和库存等因素影响。",
            "直接把销量变化归因于价格，可能产生错误调价结论。",
            "记录混杂因素；条件允许时采用分时段或分门店的合规价格实验，并检查执行一致性。",
            "medium")

    if not risks:
        overall = "no_flag_from_supplied_inputs"
    elif any(r["severity"] == "high" for r in risks):
        overall = "high"
    elif any(r["severity"] == "medium" for r in risks):
        overall = "medium"
    else:
        overall = "low"

    return {
        "overall_risk": overall,
        "risk_count": len(risks),
        "risks": risks,
        "input_coverage": coverage,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "method": "transparent_rule_based_screening",
        "limitations": [
            "风险标记来自商家输入，不是自动核验的市场事实。",
            "未输入的因素显示为未知，不视为没有风险。",
            "风险提示不构成价格变动的因果证据，也不自动触发调价。",
            "实际决策仍需结合可核验报价、商品属性、销售数据和经营目标。",
        ],
        "human_approval_required": True,
        "auto_execute": False,
    }
