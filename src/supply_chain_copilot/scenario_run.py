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
