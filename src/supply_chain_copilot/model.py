"""Solver-independent continuous network model and explicit solver adapters."""
from __future__ import annotations

from dataclasses import dataclass
import math
from time import perf_counter

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, csr_matrix

from .data import Network


@dataclass(frozen=True)
class LinearModel:
    network: Network
    costs: np.ndarray
    matrix: csr_matrix
    lower: np.ndarray
    upper: np.ndarray
    variable_upper: np.ndarray
    labels: tuple[str, ...]


def build_model(network: Network, closed: frozenset[tuple] = frozenset()) -> LinearModel:
    arc_count = len(network.arcs)
    costs = np.array([a.transport_cost + a.handling_cost for a in network.arcs]
                     + [p.cost for p in network.production], dtype=float)
    variable_upper = np.array([0.0 if a.key in closed else np.inf for a in network.arcs]
                              + [p.limit for p in network.production])
    keys = set(network.demand)
    for a in network.arcs:
        keys.update(((a.origin, a.product), (a.destination, a.product)))
    for p in network.production:
        keys.add((p.site, p.product))
    keys = sorted(keys)
    index = {key: i for i, key in enumerate(keys)}
    row, column, value = [], [], []

    def add(i: int, j: int, coefficient: float) -> None:
        row.append(i)
        column.append(j)
        value.append(coefficient)

    for j, a in enumerate(network.arcs):
        add(index[a.origin, a.product], j, -1)
        add(index[a.destination, a.product], j, 1)
    for j, p in enumerate(network.production, arc_count):
        add(index[p.site, p.product], j, 1)
    lower = [network.demand.get(key, 0.0) for key in keys]
    upper = lower.copy()
    labels = [f"balance:{site}:{product}" for site, product in keys]
    for rule in network.rules:
        i = len(lower)
        for j, a in enumerate(network.arcs):
            if rule.matches(a):
                add(i, j, 1)
        lower.append(rule.rhs if rule.sense in {">=", "="} else -np.inf)
        upper.append(rule.rhs if rule.sense in {"<=", "="} else np.inf)
        labels.append(f"flow:{rule.name}")
    matrix = coo_matrix((value, (row, column)), shape=(len(lower), len(costs))).tocsr()
    return LinearModel(network, costs, matrix, np.array(lower), np.array(upper),
                       variable_upper, tuple(labels))


def _highs(model: LinearModel, time_limit: float) -> tuple[str, str, np.ndarray | None, dict, dict]:
    from scipy.sparse import vstack

    eq = np.isfinite(model.lower) & (model.lower == model.upper)
    lo = np.isfinite(model.lower) & ~eq
    hi = np.isfinite(model.upper) & ~eq
    inequalities = vstack((model.matrix[hi], -model.matrix[lo]), format="csr")
    rhs = np.concatenate((model.upper[hi], -model.lower[lo]))
    result = linprog(model.costs, A_eq=model.matrix[eq], b_eq=model.lower[eq],
                     A_ub=inequalities if inequalities.shape[0] else None,
                     b_ub=rhs if len(rhs) else None,
                     bounds=list(zip(np.zeros(len(model.costs)), model.variable_upper)),
                     method="highs", options={"time_limit": time_limit})
    status = {0: "optimal", 1: "limit", 2: "infeasible", 3: "unbounded"}.get(result.status, "error")
    duals = {}
    if result.success:
        for i, marginal in zip(np.flatnonzero(eq), result.eqlin.marginals):
            duals[model.labels[i]] = float(marginal)
        hi_count = int(hi.sum())
        for i, marginal in zip(np.flatnonzero(hi), result.ineqlin.marginals[:hi_count]):
            duals[model.labels[i]] = float(marginal)
        for i, marginal in zip(np.flatnonzero(lo), result.ineqlin.marginals[hi_count:]):
            duals[model.labels[i]] = -float(marginal)
    return status, result.message, result.x, duals, {}


def _gurobi(model: LinearModel, time_limit: float) -> tuple[str, str, np.ndarray | None, dict, dict]:
    try:
        import gurobipy as gp
    except ImportError as exc:
        raise RuntimeError("Gurobi is not installed. Install the optional [gurobi] dependency.") from exc
    try:
        with gp.Env(empty=True) as env:
            env.setParam("OutputFlag", 0)
            env.start()
            with gp.Model("supply_chain_baseline", env=env) as problem:
                problem.Params.TimeLimit = time_limit
                problem.Params.DualReductions = 0  # Distinguish infeasible from unbounded.
                x = problem.addMVar(len(model.costs), lb=0, ub=model.variable_upper,
                                   obj=model.costs, name="decision")
                constraints = []
                for i, label in enumerate(model.labels):
                    coefficients = model.matrix.getrow(i)
                    expression = gp.quicksum(float(v) * x[int(j)].item()
                                             for j, v in zip(coefficients.indices, coefficients.data))
                    if model.lower[i] == model.upper[i]:
                        constraint = problem.addConstr(expression == float(model.lower[i]), name=label)
                    elif math.isfinite(model.upper[i]):
                        constraint = problem.addConstr(expression <= float(model.upper[i]), name=label)
                    else:
                        constraint = problem.addConstr(expression >= float(model.lower[i]), name=label)
                    constraints.append(constraint)
                problem.optimize()
                status = {gp.GRB.OPTIMAL: "optimal", gp.GRB.INFEASIBLE: "infeasible",
                          gp.GRB.UNBOUNDED: "unbounded", gp.GRB.TIME_LIMIT: "limit"}.get(problem.Status, "error")
                solution = np.array(x.X) if problem.SolCount else None
                duals = {label: float(c.Pi) for label, c in zip(model.labels, constraints)} if status == "optimal" else {}
                ranges = {}
                if status == "optimal":
                    for rule, constraint in zip(reversed(model.network.rules), reversed(constraints)):
                        try:
                            lower, upper = constraint.SARHSLow, constraint.SARHSUp
                        except gp.GurobiError as exc:
                            if exc.errno != gp.GRB.Error.DATA_NOT_AVAILABLE:
                                raise
                            break
                        except AttributeError:
                            # The algorithm returned an optimum without a basic solution.
                            break
                        ranges[rule.name] = {
                            "lower": float(lower) if math.isfinite(lower) and lower > -gp.GRB.INFINITY else None,
                            "upper": float(upper) if math.isfinite(upper) and upper < gp.GRB.INFINITY else None,
                        }
                return status, f"Gurobi status {problem.Status}", solution, duals, ranges
    except gp.GurobiError as exc:
        raise RuntimeError(f"Gurobi error: {exc}") from exc


def solve(model: LinearModel, solver: str = "highs", time_limit: float = 60.0, *,
          include_quantities: bool = False) -> dict:
    if not math.isfinite(time_limit) or time_limit <= 0:
        raise ValueError("Time limit must be finite and positive")
    backends = {"highs": _highs, "gurobi": _gurobi}
    if solver not in backends:
        raise ValueError(f"Unknown solver: {solver}")
    start = perf_counter()
    status, message, solution, duals, ranges = backends[solver](model, time_limit)
    report = {
        "status": status, "message": message, "solver": solver, "model_type": "LP",
        "variables": len(model.costs), "constraints": len(model.labels),
        "solve_seconds": perf_counter() - start, "costs": None,
        "flows": [], "production": [], "max_constraint_violation": None,
        "duals": duals, "flow_rule_sensitivity": [],
    }
    if solution is None:
        return report
    if not np.isfinite(solution).all():
        raise RuntimeError("Solver returned a non-finite solution")
    activity = model.matrix @ solution
    violation = max(0.0, float(np.max(model.lower - activity)),
                    float(np.max(activity - model.upper)), float(np.max(-solution)),
                    float(np.max(solution - model.variable_upper)))
    report["max_constraint_violation"] = violation
    if violation > 1e-4:
        raise RuntimeError(f"Solution failed independent feasibility check: {violation}")
    if include_quantities:
        report["variable_quantities"] = solution.tolist()
    network = model.network
    if status == "optimal":
        rule_start = len(model.labels) - len(network.rules)
        for row, rule in enumerate(network.rules, rule_start):
            flow = float(activity[row])
            slack = flow - rule.rhs if rule.sense == ">=" else rule.rhs - flow
            report["flow_rule_sensitivity"].append({
                "rule": rule.name, "origin": rule.origin, "destination": rule.destination,
                "product": rule.product, "mode": rule.mode, "sense": rule.sense, "rhs": rule.rhs,
                "actual_flow": flow, "slack": abs(slack) if rule.sense == "=" else slack,
                "binding": abs(slack) <= 1e-6, "shadow_price": duals.get(model.labels[row]),
                "rhs_range": ranges.get(rule.name),
            })
    arc_count = len(network.arcs)
    transport = sum(float(solution[j]) * a.transport_cost for j, a in enumerate(network.arcs))
    handling = sum(float(solution[j]) * a.handling_cost for j, a in enumerate(network.arcs))
    production = sum(float(solution[arc_count + j]) * p.cost for j, p in enumerate(network.production))
    report["costs"] = {
        "production": production, "transportation": transport, "warehousing": handling,
        "fixed": network.fixed_cost, "total": production + transport + handling + network.fixed_cost,
    }
    for j, a in enumerate(network.arcs):
        if solution[j] > 1e-7:
            report["flows"].append({"origin": a.origin, "destination": a.destination,
                                    "product": a.product, "mode": a.mode, "units": float(solution[j])})
    for j, p in enumerate(network.production, arc_count):
        if solution[j] > 1e-7:
            report["production"].append({"site": p.site, "product": p.product, "units": float(solution[j])})
    return report
