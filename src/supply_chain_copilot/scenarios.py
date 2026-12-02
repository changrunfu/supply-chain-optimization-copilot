"""An explicit, validated parameter-edit contract for future LLM tool calls."""
from dataclasses import replace
import math

from .data import Network


def apply_scenario(network: Network, scenario: dict) -> tuple[Network, frozenset[tuple]]:
    if not isinstance(scenario, dict) or set(scenario) != {"name", "changes"}:
        raise ValueError("Scenario requires exactly name and changes")
    if not isinstance(scenario["name"], str) or not scenario["name"].strip():
        raise ValueError("Scenario name must be a nonempty string")
    if not isinstance(scenario["changes"], list) or not scenario["changes"]:
        raise ValueError("Scenario changes must be a nonempty list")
    demand = dict(network.demand)
    arcs = list(network.arcs)
    closed = set()
    for change in scenario["changes"]:
        if not isinstance(change, dict):
            raise ValueError("Each change must be an object")
        operation = change.get("type")
        if operation == "demand_multiplier":
            required = {"type", "customer", "product", "multiplier"}
            allowed = required
        elif operation in {"freight_multiplier", "close_lane"}:
            required = {"type", "origin", "destination"}
            if operation == "freight_multiplier":
                required |= {"multiplier"}
            allowed = required | {"product", "mode"}
        else:
            raise ValueError(f"Unsupported change type: {operation}")
        if not required <= change.keys() or not change.keys() <= allowed:
            raise ValueError(f"Missing or unsupported fields for {operation}")
        for field in (required | (change.keys() & {"product", "mode"})) - {"multiplier"}:
            if not isinstance(change[field], str) or not change[field].strip():
                raise ValueError(f"{field} must be a nonempty string")
        multiplier = change.get("multiplier")
        if "multiplier" in required:
            if (isinstance(multiplier, bool) or not isinstance(multiplier, (int, float))
                    or not math.isfinite(multiplier) or multiplier < 0):
                raise ValueError("multiplier must be a finite nonnegative number")
        if operation == "demand_multiplier":
            key = change["customer"], change["product"]
            if key not in demand:
                raise ValueError(f"Unknown customer-product demand record: {key}")
            demand[key] *= multiplier
            if not math.isfinite(demand[key]):
                raise ValueError("Scenario demand overflow")
        else:
            matched = [j for j, a in enumerate(arcs)
                       if a.origin == change["origin"] and a.destination == change["destination"]
                       and ("product" not in change or a.product == change["product"])
                       and ("mode" not in change or a.mode == change["mode"])]
            if not matched:
                raise ValueError("No transportation options match the requested lane")
            for j in matched:
                if operation == "close_lane":
                    closed.add(arcs[j].key)
                else:
                    cost = arcs[j].transport_cost * multiplier
                    if not math.isfinite(cost):
                        raise ValueError("Scenario freight cost overflow")
                    arcs[j] = replace(arcs[j], transport_cost=cost)
    return replace(network, demand=demand, arcs=tuple(arcs)), frozenset(closed)


def compare(baseline: dict, scenario: dict) -> dict:
    if baseline["status"] != "optimal" or scenario["status"] != "optimal":
        return {"cost_comparison_available": False,
                "reason": "Both runs must be optimal before comparing optimal costs"}
    deltas = {key: scenario["costs"][key] - value for key, value in baseline["costs"].items()}
    old = baseline["costs"]["total"]
    return {"cost_comparison_available": True, "cost_delta": deltas,
            "total_cost_delta_pct": 100 * deltas["total"] / old if old else None}
