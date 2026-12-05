"""Single-outage screening and explanations for proven infeasible scenarios."""
from collections import Counter, defaultdict
from dataclasses import replace

from .data import Network
from .model import build_model, solve
from .scenarios import apply_scenario


def diagnose_infeasibility(network: Network, closed: frozenset, solver: str, time_limit: float) -> dict:
    """Report provable obstructions and check if removing flow rules restores service."""
    successors = defaultdict(set)
    for arc in network.arcs:
        if arc.key not in closed:
            successors[arc.origin, arc.product].add(arc.destination)
    reachable = set()
    pending = [(p.site, p.product) for p in network.production if p.limit > 0]
    while pending:
        key = pending.pop()
        if key in reachable:
            continue
        reachable.add(key)
        pending.extend((site, key[1]) for site in successors[key])
    unreachable = [{"customer": customer, "product": product, "demand": units}
                   for (customer, product), units in network.demand.items()
                   if units > 0 and (customer, product) not in reachable]

    required = Counter()
    capacity = Counter()
    for (_, product), quantity in network.demand.items():
        required[product] += quantity
    for producer in network.production:
        capacity[producer.product] += producer.limit
    gaps = [{"product": product, "production_limit": capacity[product], "demand": quantity}
            for product, quantity in required.items() if capacity[product] < quantity]
    blocked_rules = [r.name for r in network.rules
                     if r.rhs > 0 and r.sense in {">=", "="}
                     and not any(a.key not in closed and r.matches(a) for a in network.arcs)]
    # Isolate whether full service is possible under the edited network and production limits.
    if not network.rules:
        demand_status = "infeasible"
    else:
        relaxed = build_model(replace(network, rules=()), closed)
        check = solve(replace(relaxed, costs=relaxed.costs * 0), solver, time_limit)
        demand_status = check["status"]
    return {"demand_only_status": demand_status, "unreachable_demand": unreachable,
            "aggregate_production_shortfalls": gaps, "rules_without_open_lanes": blocked_rules}


def screen_outages(network: Network, solver: str, time_limit: float) -> dict:
    """Close exactly one transport option or production option per independent LP."""
    model = build_model(network)
    baseline = solve(model, solver, time_limit)
    if baseline["status"] != "optimal":
        raise ValueError(f"Outage screening requires an optimal baseline, got {baseline['status']}")
    options = [{"type": "close_lane", "origin": a.origin, "destination": a.destination,
                "product": a.product, "mode": a.mode} for a in network.arcs]
    options.extend({"type": "set_production_limit", "site": p.site, "product": p.product, "limit": 0}
                   for p in network.production)
    flow_units = {(f["origin"], f["destination"], f["product"], f["mode"]): f["units"]
                  for f in baseline["flows"]}
    production_units = {(p["site"], p["product"]): p["units"] for p in baseline["production"]}
    units = [flow_units.get(a.key, 0.0) for a in network.arcs]
    units.extend(production_units.get((p.site, p.product), 0.0) for p in network.production)
    records = []
    for column, change in enumerate(options):
        bounds = model.variable_upper.copy()
        bounds[column] = 0.0
        outcome = solve(replace(model, variable_upper=bounds), solver, time_limit)
        status = outcome["status"]
        delta = None
        if status == "optimal":
            delta = outcome["costs"]["total"] - baseline["costs"]["total"]
        record = {"change": change, "baseline_units": units[column], "status": status,
                  "total_cost_delta": delta}
        if status == "infeasible":
            modified, closed = apply_scenario(network, {"name": "outage", "changes": [change]})
            record["infeasibility"] = diagnose_infeasibility(modified, closed, solver, time_limit)
        records.append(record)
    return {"scope": "Each outage is tested alone against the same baseline.",
            "solver": solver, "baseline_cost": baseline["costs"]["total"],
            "counts": {operation: dict(Counter(r["status"] for r in records if r["change"]["type"] == operation))
                       for operation in ("close_lane", "set_production_limit")},
            "outages": records}
