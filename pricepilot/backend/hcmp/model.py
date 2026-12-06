"""HCMP V1.0 mathematical core.

V1.0 scope:
- segment-level multinomial logit choice with an outside option;
- own products and competitor alternatives in one choice set;
- expected demand from segment market opportunities;
- independent deterministic inventory clipping (V1.0a approximation);
- portfolio objectives and Pareto frontier.

This is a transparent simulation/decision model, not an estimated market model.
All segment parameters and market sizes must carry evidence labels in production.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from math import exp, isfinite
from typing import Iterable, Sequence


@dataclass(frozen=True)
class ConsumerSegment:
    segment_id: str
    market_opportunities: float
    price_sensitivity: float
    attribute_weights: dict[str, float] = field(default_factory=dict)
    intercept: float = 0.0
    evidence_label: str = "simulated"

    def __post_init__(self) -> None:
        if not self.segment_id:
            raise ValueError("segment_id is required")
        if not isfinite(self.market_opportunities) or self.market_opportunities < 0:
            raise ValueError("market_opportunities must be finite and non-negative")
        if not isfinite(self.price_sensitivity) or self.price_sensitivity <= 0:
            raise ValueError("price_sensitivity must be finite and positive")
        if not isfinite(self.intercept):
            raise ValueError("intercept must be finite")
        if any(not isfinite(float(v)) for v in self.attribute_weights.values()):
            raise ValueError("attribute weights must be finite")


@dataclass(frozen=True)
class ProductAlternative:
    product_id: str
    price: float
    attributes: dict[str, float] = field(default_factory=dict)
    is_own: bool = True
    unit_variable_cost: float = 0.0
    fee_rate: float = 0.0
    inventory: int | None = None
    unsold_unit_cost: float = 0.0
    evidence_label: str = "simulated"

    def __post_init__(self) -> None:
        if not self.product_id:
            raise ValueError("product_id is required")
        if not isfinite(self.price) or self.price <= 0:
            raise ValueError("price must be finite and positive")
        if not isfinite(self.unit_variable_cost) or self.unit_variable_cost < 0:
            raise ValueError("unit_variable_cost must be finite and non-negative")
        if not isfinite(self.fee_rate) or not 0 <= self.fee_rate < 1:
            raise ValueError("fee_rate must be in [0, 1)")
        if self.inventory is not None and self.inventory < 0:
            raise ValueError("inventory cannot be negative")
        if not isfinite(self.unsold_unit_cost) or self.unsold_unit_cost < 0:
            raise ValueError("unsold_unit_cost must be finite and non-negative")
        if any(not isfinite(float(v)) for v in self.attributes.values()):
            raise ValueError("product attributes must be finite")


def _utility(segment: ConsumerSegment, alternative: ProductAlternative) -> float:
    value = segment.intercept - segment.price_sensitivity * alternative.price
    for name, weight in segment.attribute_weights.items():
        value += weight * float(alternative.attributes.get(name, 0.0))
    return value


def _softmax_with_outside(utilities: Sequence[float]) -> tuple[list[float], float]:
    """Stable MNL probabilities; outside option has normalized utility zero."""
    if not utilities:
        return [], 1.0
    maximum = max(0.0, max(utilities))
    weights = [exp(max(-745.0, u - maximum)) for u in utilities]
    outside = exp(-maximum)
    denominator = sum(weights) + outside
    return [w / denominator for w in weights], outside / denominator


def choice_probabilities(
    segment: ConsumerSegment,
    alternatives: Sequence[ProductAlternative],
) -> dict:
    utilities = [_utility(segment, a) for a in alternatives]
    probabilities, outside_probability = _softmax_with_outside(utilities)
    return {
        "segment_id": segment.segment_id,
        "alternatives": [
            {"product_id": a.product_id, "is_own": a.is_own,
             "utility": utilities[i], "choice_probability": probabilities[i]}
            for i, a in enumerate(alternatives)
        ],
        "outside_option_probability": outside_probability,
        "probability_sum": sum(probabilities) + outside_probability,
        "evidence_label": segment.evidence_label,
    }


def evaluate_portfolio(
    segments: Sequence[ConsumerSegment],
    alternatives: Sequence[ProductAlternative],
    fixed_period_cost: float = 0.0,
) -> dict:
    """Evaluate one price vector.

    Inventory V1.0a uses independent clipping per SKU. This does not model
    consumer substitution after a SKU stocks out; that is reserved for V1.0b.
    """
    if not segments or not alternatives:
        raise ValueError("segments and alternatives are required")
    if not isfinite(fixed_period_cost) or fixed_period_cost < 0:
        raise ValueError("fixed_period_cost must be finite and non-negative")
    ids = [a.product_id for a in alternatives]
    if len(ids) != len(set(ids)):
        raise ValueError("product_id values must be unique in the choice set")

    raw_demand = {a.product_id: 0.0 for a in alternatives}
    segment_rows = []
    for segment in segments:
        result = choice_probabilities(segment, alternatives)
        segment_rows.append(result)
        for item in result["alternatives"]:
            raw_demand[item["product_id"]] += (
                segment.market_opportunities * item["choice_probability"]
            )

    rows = []
    total_profit = 0.0
    total_sales = 0.0
    total_available_own = 0
    total_ending_inventory = 0.0
    total_sold_cogs = 0.0
    for alternative in alternatives:
        demand = raw_demand[alternative.product_id]
        if alternative.inventory is None:
            sales = demand
            available = None
            ending = 0.0
        else:
            available = alternative.inventory
            sales = min(demand, float(available))
            ending = max(0.0, available - sales)
            if alternative.is_own:
                total_available_own += available
        contribution_per_unit = (
            alternative.price * (1.0 - alternative.fee_rate)
            - alternative.unit_variable_cost
        )
        profit = contribution_per_unit * sales - alternative.unsold_unit_cost * ending
        total_profit += profit if alternative.is_own else 0.0
        total_sales += sales if alternative.is_own else 0.0
        total_ending_inventory += ending if alternative.is_own else 0.0
        total_sold_cogs += alternative.unit_variable_cost * sales if alternative.is_own else 0.0
        rows.append({
            "product_id": alternative.product_id,
            "is_own": alternative.is_own,
            "price": alternative.price,
            "raw_expected_demand": round(demand, 6),
            "expected_sales_independent_cap": round(sales, 6),
            "expected_ending_inventory": round(ending, 6),
            "unit_contribution": round(contribution_per_unit, 6),
            "contribution_profit_before_fixed": round(profit, 6),
            "inventory": available,
            "evidence_label": alternative.evidence_label,
        })

    total_profit -= fixed_period_cost
    sell_through = (
        total_sales / total_available_own if total_available_own > 0 else None
    )
    return {
        "model": "HCMP_segmented_MNL_V1.0a",
        "evidence_label": "simulated" if all(
            s.evidence_label == "simulated" for s in segments
        ) and all(a.evidence_label == "simulated" for a in alternatives) else "mixed_or_observed",
        "segment_choices": segment_rows,
        "products": rows,
        "objectives": {
            "contribution_profit": round(total_profit, 6),
            "expected_units_sold": round(total_sales, 6),
            "sell_through_rate": round(sell_through, 6) if sell_through is not None else None,
            "expected_ending_inventory": round(total_ending_inventory, 6),
        },
        "limitations": [
            "V1.0a independently caps each SKU at its inventory; it does not reassign consumers after stockout.",
            "Expected sales are deterministic expected-value approximations, not observed sales.",
            "Market opportunities and segment preference parameters require evidence; current demo parameters are simulated.",
            "Competitor alternatives influence choice probabilities but their sales/profits are not counted as this merchant's outcomes.",
            "Inventory sell-through is used as a V1 proxy; true inventory turnover requires average inventory cost and COGS data.",
        ],
        "fixed_period_cost": fixed_period_cost,
        "human_approval_required": True,
    }


def dominates(a: dict, b: dict, objectives: Sequence[str]) -> bool:
    """All objectives are maximized."""
    av = [a["objectives"][key] for key in objectives]
    bv = [b["objectives"][key] for key in objectives]
    if any(x is None for x in av + bv):
        raise ValueError("Pareto objectives cannot contain None")
    return all(x >= y for x, y in zip(av, bv)) and any(
        x > y for x, y in zip(av, bv)
    )


def pareto_frontier(
    evaluated: Sequence[dict],
    objectives: Sequence[str] = (
        "contribution_profit", "expected_units_sold", "negative_ending_inventory"
    ),
) -> list[dict]:
    if not evaluated:
        return []
    for row in evaluated:
        for key in objectives:
            if key not in row.get("objectives", {}) or row["objectives"][key] is None:
                raise ValueError(f"Missing Pareto objective: {key}")
    frontier = []
    for candidate in evaluated:
        if not any(
            other is not candidate and dominates(other, candidate, objectives)
            for other in evaluated
        ):
            frontier.append(candidate)
    return frontier


def enumerate_price_portfolios(
    segments: Sequence[ConsumerSegment],
    own_products: Sequence[ProductAlternative],
    competitor_products: Sequence[ProductAlternative],
    candidate_prices: dict[str, Sequence[float]],
    fixed_period_cost: float = 0.0,
    max_combinations: int = 10000,
) -> dict:
    """Enumerate feasible own-product price vectors and return Pareto portfolios."""
    if not own_products:
        raise ValueError("At least one own product is required")
    if any(not p.is_own for p in own_products):
        raise ValueError("own_products must all have is_own=True")
    if any(p.is_own for p in competitor_products):
        raise ValueError("competitor_products must all have is_own=False")
    grids = []
    for p in own_products:
        prices = candidate_prices.get(p.product_id)
        if not prices:
            raise ValueError(f"No candidate prices for {p.product_id}")
        valid = sorted({float(x) for x in prices if isfinite(float(x)) and float(x) > p.unit_variable_cost})
        if not valid:
            raise ValueError(f"No feasible candidate prices for {p.product_id}")
        grids.append(valid)
    combination_count = 1
    for grid in grids:
        combination_count *= len(grid)
    if combination_count > max_combinations:
        raise ValueError(f"Price grid has {combination_count} combinations; limit is {max_combinations}")

    evaluated = []
    for price_vector in product(*grids):
        priced_own = [
            ProductAlternative(
                product_id=p.product_id, price=price_vector[i],
                attributes=p.attributes, is_own=True,
                unit_variable_cost=p.unit_variable_cost, fee_rate=p.fee_rate,
                inventory=p.inventory, unsold_unit_cost=p.unsold_unit_cost,
                evidence_label=p.evidence_label,
            ) for i, p in enumerate(own_products)
        ]
        row = evaluate_portfolio(
            segments, priced_own + list(competitor_products), fixed_period_cost
        )
        row["price_vector"] = {
            p.product_id: price_vector[i] for i, p in enumerate(own_products)
        }
        evaluated.append(row)

    # Inventory must be present for all own products for sell-through to be defined.
    frontier = pareto_frontier(evaluated)
    return {
        "model": "HCMP_segmented_MNL_V1.0a",
        "n_price_vectors": len(evaluated),
        "evaluated_portfolios": evaluated,
        "pareto_portfolios": frontier,
        "objectives": ["contribution_profit", "expected_units_sold", "sell_through_rate"],
        "decision_rule": "No unique optimum is imposed; merchant chooses among Pareto portfolios.",
        "limitations": [
            "Independent inventory clipping (V1.0a); stockout substitution is not yet modeled.",
            "Sell-through is a proxy, not inventory turnover.",
            "No fitted consumer parameters are included; use simulated or explicitly sourced parameters.",
        ],
    }
