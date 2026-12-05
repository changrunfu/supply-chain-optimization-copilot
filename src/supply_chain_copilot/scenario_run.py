"""Run the same scenario analysis from the command line or the web app."""
from .data import Network
from .feasibility import diagnose_infeasibility
from .model import build_model, solve
from .scenarios import apply_scenario, compare


def solve_scenario(network: Network, scenario: dict, solver: str = "highs",
                   time_limit: float = 60.0, *, baseline: dict | None = None) -> dict:
    modified, closed = apply_scenario(network, scenario)
    if baseline is None:
        baseline = solve(build_model(network), solver, time_limit)
    changed = solve(build_model(modified, closed), solver, time_limit)
    report = {"scenario": scenario, "baseline": baseline, "scenario_result": changed,
              "comparison": compare(baseline, changed)}
    if changed["status"] == "infeasible":
        report["infeasibility"] = diagnose_infeasibility(modified, closed, solver, time_limit)
    return report


def estimate_flow_rule_delta(rule: dict, rhs: float) -> float | None:
    """Price a single RHS change within the current optimal basis."""
    bounds = rule["rhs_range"]
    price = rule["shadow_price"]
    if bounds is None or price is None:
        return None
    lower, upper = bounds["lower"], bounds["upper"]
    if (lower is not None and rhs < lower) or (upper is not None and rhs > upper):
        return None
    return price * (rhs - rule["rhs"])


def run_flow_rule_test(network: Network, reference: dict, rule_name: str, rhs: float, *,
                          starting_scenario: dict | None = None, time_limit: float = 60.0) -> dict:
    if reference["status"] != "optimal":
        raise ValueError("Testing a flow rule requires an optimal reference plan")
    rule = next((item for item in reference["flow_rule_sensitivity"] if item["rule"] == rule_name), None)
    if rule is None:
        raise ValueError(f"Unknown flow rule in the reference plan: {rule_name}")
    prior_changes = starting_scenario["changes"] if starting_scenario else []
    change = {"type": "set_rule_rhs", "rule": rule_name, "rhs": rhs}
    scenario = {"name": f"Test {rule_name}", "changes": [*prior_changes, change]}
    result = solve_scenario(network, scenario, reference["solver"], time_limit, baseline=reference)
    result["flow_rule_test"] = {
        "reference_plan": starting_scenario["name"] if starting_scenario else "Original baseline",
        "rule": rule, "proposed_rhs": rhs, "estimated_cost_delta": estimate_flow_rule_delta(rule, rhs),
        "actual_cost_delta": result["comparison"].get("cost_delta", {}).get("total"),
    }
    return result
