"""PricePilot deterministic pricing and lightweight Bayesian demand engine.

This module uses only the Python standard library. It is an MVP reference
implementation, not a production causal-inference or RL system.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import Decimal, ROUND_HALF_UP
from math import exp, isfinite, lgamma, log, sqrt
from typing import Optional, Sequence


@dataclass(frozen=True)
class CostStructure:
    unit_cogs: float
    other_variable_cost_per_unit: float = 0.0
    percentage_fee_rate: float = 0.0
    fixed_period_cost: float = 0.0
    unsold_unit_loss: float = 0.0

    def __post_init__(self) -> None:
        values = (self.unit_cogs, self.other_variable_cost_per_unit,
                  self.percentage_fee_rate, self.fixed_period_cost,
                  self.unsold_unit_loss)
        if not all(isfinite(v) for v in values):
            raise ValueError("All cost inputs must be finite numbers.")
        if self.unit_cogs < 0 or self.other_variable_cost_per_unit < 0:
            raise ValueError("Unit costs cannot be negative.")
        if not 0 <= self.percentage_fee_rate < 1:
            raise ValueError("percentage_fee_rate must be in [0, 1).")
        if self.fixed_period_cost < 0 or self.unsold_unit_loss < 0:
            raise ValueError("Fixed cost and unsold loss cannot be negative.")


@dataclass(frozen=True)
class PriceConstraints:
    user_min_price: Optional[float] = None
    max_price: Optional[float] = None
    current_price: Optional[float] = None
    max_change_pct: Optional[float] = None
    min_unit_contribution: Optional[float] = None
    min_gross_margin: Optional[float] = None

    def __post_init__(self) -> None:
        for name in ("user_min_price", "max_price", "current_price"):
            value = getattr(self, name)
            if value is not None and (not isfinite(value) or value <= 0):
                raise ValueError(f"{name} must be a finite positive number.")
        if self.min_unit_contribution is not None and (
            not isfinite(self.min_unit_contribution) or self.min_unit_contribution < 0
        ):
            raise ValueError("min_unit_contribution must be finite and non-negative.")
        if self.max_change_pct is not None and (
            not isfinite(self.max_change_pct) or not 0 <= self.max_change_pct < 1
        ):
            raise ValueError("max_change_pct must be in [0, 1).")
        if self.min_gross_margin is not None and (
            not isfinite(self.min_gross_margin) or not 0 <= self.min_gross_margin < 1
        ):
            raise ValueError("min_gross_margin must be in [0, 1).")
        if self.user_min_price is not None and self.max_price is not None:
            if self.user_min_price > self.max_price:
                raise ValueError("user_min_price cannot exceed max_price.")


@dataclass(frozen=True)
class DemandScenario:
    name: str
    reference_price: float
    reference_units: float
    elasticity: float
    probability: Optional[float] = None
    evidence_label: str = "user_assumption"
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Scenario name is required.")
        if not isfinite(self.reference_price) or self.reference_price <= 0:
            raise ValueError("reference_price must be positive.")
        if not isfinite(self.reference_units) or self.reference_units < 0:
            raise ValueError("reference_units must be non-negative.")
        if not isfinite(self.elasticity):
            raise ValueError("elasticity must be finite.")
        if self.elasticity > 0:
            raise ValueError("Version 1 assumes non-increasing demand: elasticity <= 0.")
        if self.probability is not None and (
            not isfinite(self.probability) or self.probability < 0 or self.probability > 1
        ):
            raise ValueError("Scenario probability must be between 0 and 1.")


@dataclass(frozen=True)
class WTPDemandScenario:
    name: str
    market_size: float
    median_wtp: float
    log_scale: float
    probability: Optional[float] = None
    evidence_label: str = "user_assumption"
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Scenario name is required.")
        if not all(isfinite(v) for v in (self.market_size, self.median_wtp, self.log_scale)):
            raise ValueError("WTP scenario inputs must be finite.")
        if self.market_size < 0 or self.median_wtp <= 0 or self.log_scale <= 0:
            raise ValueError("market_size must be non-negative; median_wtp and log_scale must be positive.")
        if self.probability is not None and (
            not isfinite(self.probability) or self.probability < 0 or self.probability > 1
        ):
            raise ValueError("Scenario probability must be between 0 and 1.")


@dataclass(frozen=True)
class PriceObservation:
    price: float
    units_sold: int
    exposure: float = 1.0
    inventory_units: Optional[int] = None
    stockout: bool = False
    randomized_price_assignment: bool = False

    def __post_init__(self) -> None:
        if not isfinite(self.price) or self.price <= 0:
            raise ValueError("Observation price must be positive.")
        if self.units_sold < 0:
            raise ValueError("units_sold cannot be negative.")
        if not isfinite(self.exposure) or self.exposure <= 0:
            raise ValueError("exposure must be positive.")
        if self.inventory_units is not None:
            if self.inventory_units < 0:
                raise ValueError("inventory_units cannot be negative.")
            if self.units_sold > self.inventory_units:
                raise ValueError("units_sold cannot exceed inventory_units.")
        if self.stockout:
            if self.inventory_units is None:
                raise ValueError("A stockout observation requires inventory_units.")
            if self.units_sold != self.inventory_units:
                raise ValueError("For a stockout, units_sold must equal inventory_units.")


def unit_economics(price: float, costs: CostStructure,
                   expected_sales: float = 1.0,
                   expected_unsold: float = 0.0) -> dict:
    """Calculate unit and period economics. Fixed costs are period-level."""
    if not isfinite(price) or price <= 0:
        raise ValueError("price must be positive.")
    if (not isfinite(expected_sales) or not isfinite(expected_unsold)
            or expected_sales < 0 or expected_unsold < 0):
        raise ValueError("Expected sales and unsold units must be finite and non-negative.")
    fee_per_sold_unit = price * costs.percentage_fee_rate
    gross_profit_per_unit = price - costs.unit_cogs
    contribution_per_unit = (
        price - fee_per_sold_unit - costs.unit_cogs
        - costs.other_variable_cost_per_unit
    )
    revenue = price * expected_sales
    fees = fee_per_sold_unit * expected_sales
    cogs_sold = costs.unit_cogs * expected_sales
    other_variable_costs = costs.other_variable_cost_per_unit * expected_sales
    unsold_loss = costs.unsold_unit_loss * expected_unsold
    contribution_profit = (
        contribution_per_unit * expected_sales
        - unsold_loss - costs.fixed_period_cost
    )
    return {
        "price": round(price, 4),
        "unit_cogs": costs.unit_cogs,
        "other_variable_cost_per_unit": costs.other_variable_cost_per_unit,
        "percentage_fee_rate": costs.percentage_fee_rate,
        "fee_per_sold_unit": round(fee_per_sold_unit, 4),
        "gross_profit_per_unit": round(gross_profit_per_unit, 4),
        "unit_contribution": round(contribution_per_unit, 4),
        "gross_margin_pct": round(gross_profit_per_unit / price, 6),
        "contribution_margin_pct": round(contribution_per_unit / price, 6),
        "expected_sales": round(expected_sales, 4),
        "expected_unsold": round(expected_unsold, 4),
        "gross_revenue": round(revenue, 4),
        "platform_and_payment_fees": round(fees, 4),
        "cogs_on_sold_units": round(cogs_sold, 4),
        "other_variable_costs": round(other_variable_costs, 4),
        "unsold_loss": round(unsold_loss, 4),
        "fixed_period_cost": costs.fixed_period_cost,
        "expected_contribution_profit": round(contribution_profit, 4),
    }


def derive_price_floor(costs: CostStructure,
                       constraints: PriceConstraints) -> float:
    floors = [constraints.user_min_price or 0.0]
    if constraints.min_unit_contribution is not None:
        floors.append((costs.unit_cogs + costs.other_variable_cost_per_unit
                       + constraints.min_unit_contribution)
                      / (1 - costs.percentage_fee_rate))
    if constraints.min_gross_margin is not None:
        floors.append(costs.unit_cogs / (1 - constraints.min_gross_margin))
    if constraints.current_price is not None and constraints.max_change_pct is not None:
        floors.append(constraints.current_price * (1 - constraints.max_change_pct))
    floor_price = max(floors)
    if constraints.max_price is not None and floor_price > constraints.max_price:
        raise ValueError("No feasible price: derived price floor exceeds max_price.")
    return round(floor_price, 4)


def derive_price_ceiling(constraints: PriceConstraints) -> Optional[float]:
    ceilings = []
    if constraints.max_price is not None:
        ceilings.append(constraints.max_price)
    if constraints.current_price is not None and constraints.max_change_pct is not None:
        ceilings.append(constraints.current_price * (1 + constraints.max_change_pct))
    return min(ceilings) if ceilings else None


def break_even_units(price: float, costs: CostStructure) -> Optional[float]:
    contribution = unit_economics(price, costs)["unit_contribution"]
    if contribution <= 0:
        return None
    return costs.fixed_period_cost / contribution


def break_even_price_for_target_units(target_units: float,
                                      costs: CostStructure) -> float:
    if not isfinite(target_units) or target_units <= 0:
        raise ValueError("target_units must be positive.")
    return ((costs.unit_cogs + costs.other_variable_cost_per_unit
             + costs.fixed_period_cost / target_units)
            / (1 - costs.percentage_fee_rate))


def constant_elasticity_demand(price: float, reference_price: float,
                               reference_units: float, elasticity: float) -> float:
    """Power demand curve anchored at (reference_price, reference_units)."""
    if (not isfinite(price) or not isfinite(reference_price)
            or price <= 0 or reference_price <= 0):
        raise ValueError("Prices must be finite and positive.")
    if reference_units < 0 or elasticity > 0 or not isfinite(elasticity):
        raise ValueError("reference_units must be non-negative and elasticity <= 0.")
    if reference_units == 0:
        return 0.0
    return reference_units * (price / reference_price) ** elasticity


def logistic_wtp_demand(price: float, market_size: float,
                        median_wtp: float, log_scale: float) -> float:
    """Expected demand from a logistic distribution of log(WTP)."""
    if (not all(isfinite(v) for v in (price, market_size, median_wtp, log_scale))
            or price <= 0 or median_wtp <= 0 or market_size < 0 or log_scale <= 0):
        raise ValueError("Invalid WTP demand inputs.")
    z = log(price / median_wtp) / log_scale
    if z >= 700:
        share = 0.0
    elif z <= -700:
        share = 1.0
    else:
        share = 1.0 / (1.0 + exp(z))
    return market_size * share


def _poisson_log_tail_ge(k: int, lam: float) -> float:
    """Log P(Poisson(lam) >= k), computed by summing the upper tail."""
    if k <= 0:
        return 0.0
    if lam <= 0:
        return float("-inf")
    log_p = -lam + k * log(lam) - lgamma(k + 1)
    p = exp(log_p) if log_p > -745 else 0.0
    if p == 0.0:
        return float("-inf")
    total = p
    n = k
    max_n = min(max(k + 100, int(lam + 12 * sqrt(lam) + 50)), k + 200000)
    while n < max_n:
        n += 1
        p *= lam / n
        total += p
        if p < total * 1e-15 and n > lam:
            break
    return min(0.0, log(total)) if total > 0 else float("-inf")


def poisson_tail_ge(k: int, lam: float) -> float:
    log_tail = _poisson_log_tail_ge(k, lam)
    return 0.0 if log_tail == float("-inf") else min(1.0, exp(log_tail))


def expected_poisson_sales(mean_demand: float,
                           inventory_units: Optional[int] = None) -> dict:
    """Expected sales, unsold units and stockout probability under Poisson demand."""
    if not isfinite(mean_demand) or mean_demand < 0:
        raise ValueError("mean_demand must be finite and non-negative.")
    if inventory_units is None:
        return {"expected_sales": mean_demand, "expected_unsold": 0.0,
                "stockout_probability": 0.0}
    if inventory_units < 0:
        raise ValueError("inventory_units cannot be negative.")
    if inventory_units == 0:
        return {"expected_sales": 0.0, "expected_unsold": 0.0,
                "stockout_probability": 1.0}
    p = exp(-mean_demand)
    partial_sales = 0.0
    for k in range(inventory_units):
        if k > 0:
            p *= mean_demand / k
        partial_sales += k * p
    stockout = poisson_tail_ge(inventory_units, mean_demand)
    sold = min(float(inventory_units), max(0.0, partial_sales + inventory_units * stockout))
    return {"expected_sales": sold,
            "expected_unsold": max(0.0, inventory_units - sold),
            "stockout_probability": stockout}


def generate_price_grid(min_price: float, max_price: float,
                        step: float = 1.0) -> list[float]:
    if not all(isfinite(x) for x in (min_price, max_price, step)):
        raise ValueError("Price grid inputs must be finite.")
    if min_price <= 0 or max_price < min_price or step <= 0:
        raise ValueError("Invalid price grid bounds or step.")
    lo, hi, inc = Decimal(str(min_price)), Decimal(str(max_price)), Decimal(str(step))
    values = []
    x = lo
    while x <= hi:
        values.append(float(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))
        x += inc
    if not values or values[-1] < float(hi):
        values.append(float(hi.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))
    return sorted(set(values))


def evaluate_price(price: float, costs: CostStructure,
                   scenario: DemandScenario | WTPDemandScenario,
                   inventory_units: Optional[int] = None) -> dict:
    if isinstance(scenario, DemandScenario):
        mean_demand = constant_elasticity_demand(
            price, scenario.reference_price, scenario.reference_units, scenario.elasticity)
        demand_model = "constant_elasticity"
    elif isinstance(scenario, WTPDemandScenario):
        mean_demand = logistic_wtp_demand(
            price, scenario.market_size, scenario.median_wtp, scenario.log_scale)
        demand_model = "logistic_wtp_distribution"
    else:
        raise TypeError("Unsupported demand scenario type.")
    stock = expected_poisson_sales(mean_demand, inventory_units)
    econ = unit_economics(price, costs, stock["expected_sales"], stock["expected_unsold"])
    return {
        "scenario": scenario.name,
        "evidence_label": scenario.evidence_label,
        "demand_model": demand_model,
        "price": price,
        "expected_demand": round(mean_demand, 4),
        "expected_sales": round(stock["expected_sales"], 4),
        "expected_unsold": round(stock["expected_unsold"], 4),
        "stockout_probability": round(stock["stockout_probability"], 6),
        **econ,
    }


def optimize_prices(costs: CostStructure,
                    scenarios: Sequence[DemandScenario | WTPDemandScenario],
                    price_candidates: Sequence[float],
                    constraints: Optional[PriceConstraints] = None,
                    selection_rule: str = "base_case",
                    base_scenario: str = "base",
                    objective: str = "contribution_profit",
                    inventory_units: Optional[int] = None) -> dict:
    """Select the best feasible candidate under an explicit scenario policy."""
    if not scenarios or not price_candidates:
        raise ValueError("Scenarios and candidate prices are required.")
    constraints = constraints or PriceConstraints()
    if selection_rule not in {"base_case", "expected_value", "maximin"}:
        raise ValueError("Unsupported selection_rule.")
    if objective not in {"contribution_profit", "revenue", "units_sold"}:
        raise ValueError("Unsupported objective.")
    if selection_rule == "base_case" and not any(s.name == base_scenario for s in scenarios):
        raise ValueError(f"Base scenario '{base_scenario}' not found.")
    if selection_rule == "expected_value":
        probs = [s.probability for s in scenarios]
        if any(p is None for p in probs) or abs(sum(probs) - 1.0) > 1e-6:
            raise ValueError("Expected-value selection requires probabilities summing to 1.")

    floor_price = derive_price_floor(costs, constraints)
    ceiling = derive_price_ceiling(constraints)
    if ceiling is not None and ceiling < floor_price:
        raise ValueError("No feasible price after applying price-change constraints.")
    prices = sorted({round(float(p), 2) for p in price_candidates
                     if isfinite(float(p)) and float(p) > 0 and float(p) >= floor_price - 1e-9
                     and (ceiling is None or float(p) <= ceiling + 1e-9)
                     and (constraints.max_price is None or float(p) <= constraints.max_price + 1e-9)})
    if not prices:
        raise ValueError("No candidate prices satisfy the constraints.")

    rows = []
    for price in prices:
        details = [evaluate_price(price, costs, s, inventory_units) for s in scenarios]
        if objective == "contribution_profit":
            values = [r["expected_contribution_profit"] for r in details]
        elif objective == "revenue":
            values = [r["gross_revenue"] for r in details]
        else:
            values = [r["expected_sales"] for r in details]
        if selection_rule == "base_case":
            idx = next(i for i, s in enumerate(scenarios) if s.name == base_scenario)
            score = values[idx]
        elif selection_rule == "expected_value":
            score = sum(float(s.probability) * v for s, v in zip(scenarios, values))
        else:
            score = min(values)
        rows.append({"price": price, "score": score, "scenario_results": details,
                     "scenario_objective_values": values})

    best_score = max(r["score"] for r in rows)
    tied = [r for r in rows if abs(r["score"] - best_score) <= 1e-9]
    current = constraints.current_price
    best = min(tied, key=lambda r: (abs(r["price"] - current) if current is not None else 0,
                                    r["price"]))
    return {
        "recommended_price_under_assumptions": best["price"],
        "selection_rule": selection_rule,
        "objective": objective,
        "objective_value": round(best["score"], 4),
        "price_floor": round(floor_price, 4),
        "price_ceiling": None if ceiling is None else round(ceiling, 4),
        "inventory_units": inventory_units,
        "scenarios": [asdict(s) for s in scenarios],
        "recommendation_detail": best["scenario_results"],
        "candidate_results": rows,
        "interpretation": "Best candidate among the supplied prices under stated assumptions; not proof of a globally optimal market price.",
    }


def _logsumexp(values: Sequence[float]) -> float:
    m = max(values)
    if m == float("-inf"):
        return m
    return m + log(sum(exp(v - m) for v in values))


def _weighted_quantile(values_weights: Sequence[tuple[float, float]], q: float) -> float:
    if not 0 <= q <= 1:
        raise ValueError("q must be between 0 and 1.")
    pairs = sorted(values_weights, key=lambda x: x[0])
    total = sum(w for _, w in pairs)
    if total <= 0:
        raise ValueError("Weights must have positive total.")
    threshold = q * total
    cumulative = 0.0
    for value, weight in pairs:
        cumulative += weight
        if cumulative >= threshold:
            return value
    return pairs[-1][0]


def _poisson_log_pmf(y: int, lam: float) -> float:
    if lam < 0:
        return float("-inf")
    if lam == 0:
        return 0.0 if y == 0 else float("-inf")
    return y * log(lam) - lam - lgamma(y + 1)


def bayesian_update_demand_grid(
    observations: Sequence[PriceObservation],
    reference_price: float,
    q_ref_grid: Sequence[float],
    elasticity_grid: Sequence[float],
    prior_weights: Optional[Sequence[Sequence[float]]] = None,
    credible_level: float = 0.90,
) -> dict:
    """Discrete Bayesian grid update; stockouts use a right-censored likelihood.

    This is a transparent MVP learner. It does not solve price endogeneity.
    """
    if not observations:
        raise ValueError("At least one observation is required.")
    if reference_price <= 0 or not isfinite(reference_price):
        raise ValueError("reference_price must be positive.")
    if not q_ref_grid or any(q <= 0 or not isfinite(q) for q in q_ref_grid):
        raise ValueError("q_ref_grid must contain positive finite values.")
    if not elasticity_grid or any(e > 0 or not isfinite(e) for e in elasticity_grid):
        raise ValueError("elasticity_grid must contain finite values <= 0.")
    if not 0 < credible_level < 1:
        raise ValueError("credible_level must be between 0 and 1.")
    nq, ne = len(q_ref_grid), len(elasticity_grid)
    if prior_weights is not None:
        if len(prior_weights) != nq or any(len(row) != ne for row in prior_weights):
            raise ValueError("prior_weights shape must match q_ref_grid x elasticity_grid.")
        if any(w < 0 or not isfinite(w) for row in prior_weights for w in row):
            raise ValueError("Prior weights must be finite.")

    log_weights, states = [], []
    for i, q_ref in enumerate(q_ref_grid):
        for j, elasticity in enumerate(elasticity_grid):
            prior = prior_weights[i][j] if prior_weights is not None else 1.0
            ll = log(prior) if prior > 0 else float("-inf")
            for obs in observations:
                lam = q_ref * obs.exposure * (obs.price / reference_price) ** elasticity
                ll += (_poisson_log_tail_ge(obs.units_sold, lam) if obs.stockout
                       else _poisson_log_pmf(obs.units_sold, lam))
            log_weights.append(ll)
            states.append((q_ref, elasticity))

    normalizer = _logsumexp(log_weights)
    if normalizer == float("-inf"):
        raise ValueError("All parameter-grid states have zero likelihood; widen or revise the grid.")
    weights = [exp(w - normalizer) for w in log_weights]
    q_weights = [(state[0], weight) for state, weight in zip(states, weights)]
    e_weights = [(state[1], weight) for state, weight in zip(states, weights)]
    alpha = (1 - credible_level) / 2
    all_randomized = all(o.randomized_price_assignment for o in observations)
    return {
        "model": "poisson_constant_elasticity_discrete_grid",
        "reference_price": reference_price,
        "n_observations": len(observations),
        "n_stockout_censored": sum(o.stockout for o in observations),
        "posterior_mean_reference_units": sum(q * w for q, w in q_weights),
        "posterior_mean_elasticity": sum(e * w for e, w in e_weights),
        "reference_units_interval": [
            _weighted_quantile(q_weights, alpha),
            _weighted_quantile(q_weights, 1 - alpha),
        ],
        "elasticity_interval": [
            _weighted_quantile(e_weights, alpha),
            _weighted_quantile(e_weights, 1 - alpha),
        ],
        "posterior_grid": [
            {"reference_units": q, "elasticity": e, "probability": w}
            for (q, e), w in zip(states, weights)
        ],
        "evidence_type": ("randomized_price_assignment_reported" if all_randomized
                          else "observational_association_only"),
        "causal_warning": (
            "Randomized assignment was reported for every observation; verify the randomization unit, compliance, and absence of concurrent interventions."
            if all_randomized else
            "This posterior describes an observational price-demand relationship. Bayesian updating does not remove price endogeneity or unobserved confounding."
        ),
        "demand_distribution_assumption": "Poisson counts with constant-elasticity mean; assess overdispersion and model fit before production use.",
    }


def predict_from_posterior(posterior: dict, price: float,
                           exposure: float = 1.0,
                           inventory_units: Optional[int] = None) -> dict:
    if price <= 0 or exposure <= 0:
        raise ValueError("price and exposure must be positive.")
    demand_values = []
    expected_demand = expected_sales = expected_unsold = stockout_probability = 0.0
    for state in posterior["posterior_grid"]:
        lam = (state["reference_units"] * exposure
               * (price / posterior["reference_price"]) ** state["elasticity"])
        weight = state["probability"]
        demand_values.append((lam, weight))
        expected_demand += lam * weight
        stock = expected_poisson_sales(lam, inventory_units)
        expected_sales += stock["expected_sales"] * weight
        expected_unsold += stock["expected_unsold"] * weight
        stockout_probability += stock["stockout_probability"] * weight
    return {
        "price": price,
        "expected_demand": round(expected_demand, 4),
        "demand_interval": [
            round(_weighted_quantile(demand_values, 0.05), 4),
            round(_weighted_quantile(demand_values, 0.95), 4),
        ],
        "expected_sales": round(expected_sales, 4),
        "expected_unsold": round(expected_unsold, 4),
        "stockout_probability": round(stockout_probability, 6),
        "interpretation": "Posterior predictive estimate under the Poisson constant-elasticity model; not automatically a causal forecast.",
    }


def dynamic_price_action(current_price: float, proposed_price: float,
                         costs: CostStructure,
                         constraints: Optional[PriceConstraints] = None,
                         tolerance: float = 0.01) -> dict:
    """Classify a constrained proposal as raise/lower/hold; never executes it."""
    if (not isfinite(current_price) or not isfinite(proposed_price)
            or current_price <= 0 or proposed_price <= 0):
        raise ValueError("Current and proposed prices must be finite and positive.")
    if not isfinite(tolerance) or tolerance < 0:
        raise ValueError("tolerance must be finite and non-negative.")
    constraints = constraints or PriceConstraints(current_price=current_price)
    if constraints.current_price is not None and abs(constraints.current_price - current_price) > 1e-9:
        raise ValueError("constraints.current_price must match current_price.")
    if constraints.current_price is None:
        constraints = PriceConstraints(
            user_min_price=constraints.user_min_price,
            max_price=constraints.max_price,
            current_price=current_price,
            max_change_pct=constraints.max_change_pct,
            min_unit_contribution=constraints.min_unit_contribution,
            min_gross_margin=constraints.min_gross_margin,
        )
    floor_price = derive_price_floor(costs, constraints)
    ceiling = derive_price_ceiling(constraints)
    if proposed_price < floor_price - 1e-9:
        raise ValueError("Proposed price is below the permitted price floor.")
    if ceiling is not None and proposed_price > ceiling + 1e-9:
        raise ValueError("Proposed price exceeds the permitted price ceiling.")
    delta = proposed_price - current_price
    if abs(delta) <= tolerance:
        action = "hold"
    elif delta > 0:
        action = "raise"
    else:
        action = "lower"
    return {
        "action": action,
        "current_price": round(current_price, 2),
        "proposed_price": round(proposed_price, 2),
        "absolute_change": round(delta, 2),
        "relative_change_pct": round(delta / current_price, 6),
        "requires_human_approval": True,
        "auto_execute": False,
        "message": "This is a recommendation only. The merchant must approve any real price change.",
    }
