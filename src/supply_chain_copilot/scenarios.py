"""Validated scenario edits, applied in order to a copy of the baseline."""
from dataclasses import replace
import math

from .data import Network


# Each entry gives required identifiers, optional selectors, and alternative numeric fields.
_OPERATIONS = {
    "adjust_demand": (("customer", "product"), (), ("value", "delta", "multiplier")),
    "demand_multiplier": (("customer", "product"), (), ("multiplier",)),
    "freight_multiplier": (("origin", "destination"), ("product", "mode"), ("multiplier",)),
    "close_lane": (("origin", "destination"), ("product", "mode"), ()),
    "set_rule_rhs": (("rule",), (), ("rhs",)),
    "production_cost_multiplier": (("site", "product"), (), ("multiplier",)),
    "set_production_limit": (("site", "product"), (), ("limit",)),
}


def validate_change(change: dict) -> str:
    if not isinstance(change, dict):
        raise ValueError("Each change must be an object")
    operation = change.get("type")
    if not isinstance(operation, str) or operation not in _OPERATIONS:
        raise ValueError(f"Unsupported change type: {operation}")
    required, optional, numbers = _OPERATIONS[operation]
    provided = set(change)
    if not set(required) <= provided or provided - {"type", *required, *optional, *numbers}:
        raise ValueError(f"Missing or unsupported fields for {operation}")
    for field in (*required, *optional):
        if field in change and (not isinstance(change[field], str) or not change[field].strip()):
            raise ValueError(f"{field} must be a nonempty string")
    if numbers:
        selected = provided.intersection(numbers)
        if len(selected) != 1:
            raise ValueError(f"Specify exactly one of {numbers} for {operation}")
        field = selected.pop()
        value = change[field]
        try:
            valid = type(value) in (int, float) and math.isfinite(value)
        except OverflowError:
            valid = False
        if not valid or (field != "delta" and value < 0):
            raise ValueError(f"Invalid numeric value for {field}")
    return operation


def scaled_cost(cost: float, multiplier: float) -> float:
    result = cost * multiplier
    if not math.isfinite(result):
        raise ValueError("Scenario cost overflow")
    return result


def apply_scenario(network: Network, scenario: dict) -> tuple[Network, frozenset[tuple]]:
    if not isinstance(scenario, dict) or set(scenario) != {"name", "changes"}:
        raise ValueError("Scenario requires exactly name and changes")
    if not isinstance(scenario["name"], str) or not scenario["name"].strip():
        raise ValueError("Scenario name must be a nonempty string")
    if not isinstance(scenario["changes"], list) or not scenario["changes"]:
        raise ValueError("Scenario changes must be a nonempty list")
    demand = dict(network.demand)
    arcs = list(network.arcs)
    producers = {(p.site, p.product): p for p in network.production}
    rules = {r.name: r for r in network.rules}
    closed = set()
    for change in scenario["changes"]:
        operation = validate_change(change)
        if operation in {"adjust_demand", "demand_multiplier"}:
            key = change["customer"], change["product"]
            if key not in demand:
                raise ValueError(f"Unknown customer-product demand record: {key}")
            if "delta" in change:
                quantity = demand[key] + change["delta"]
            elif "value" in change:
                quantity = float(change["value"])
            else:
                quantity = demand[key] * change["multiplier"]
            if not math.isfinite(quantity) or quantity < 0:
                raise ValueError("Resulting demand must be finite and nonnegative")
            demand[key] = quantity
        elif operation == "set_rule_rhs":
            name = change["rule"]
            if name not in rules:
                raise ValueError(f"Unknown flow rule: {name}")
            rules[name] = replace(rules[name], rhs=float(change["rhs"]))
        elif operation in {"production_cost_multiplier", "set_production_limit"}:
            key = change["site"], change["product"]
            if key not in producers:
                raise ValueError(f"Ineligible production site/product: {key}")
            producer = producers[key]
            if operation == "set_production_limit":
                producers[key] = replace(producer, limit=float(change["limit"]))
            else:
                cost = scaled_cost(producer.cost, change["multiplier"])
                producers[key] = replace(producer, cost=cost)
        else:
            matched = [j for j, a in enumerate(arcs)
                       if a.origin == change["origin"] and a.destination == change["destination"]
                       and ("product" not in change or a.product == change["product"])
                       and ("mode" not in change or a.mode == change["mode"])]
            if not matched:
                raise ValueError("No transportation options match the requested lane")
            for j in matched:
                arc = arcs[j]
                if operation == "close_lane":
                    closed.add(arc.key)
                else:
                    arcs[j] = replace(arc, transport_cost=scaled_cost(arc.transport_cost, change["multiplier"]))
    modified = replace(network, demand=demand, arcs=tuple(arcs),
                       production=tuple(producers.values()), rules=tuple(rules.values()))
    return modified, frozenset(closed)


def compare(baseline: dict, scenario: dict) -> dict:
    if baseline["status"] != "optimal" or scenario["status"] != "optimal":
        return {"cost_comparison_available": False,
                "reason": "Both runs must be optimal before comparing optimal costs"}
    deltas = {key: scenario["costs"][key] - value for key, value in baseline["costs"].items()}
    old = baseline["costs"]["total"]
    return {"cost_comparison_available": True, "cost_delta": deltas,
            "total_cost_delta_pct": 100 * deltas["total"] / old if old else None}
