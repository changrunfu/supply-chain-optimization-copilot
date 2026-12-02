"""Command-line data inspection, baseline solving, and scenario comparison."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

from .data import import_archive, load_network, read_table
from .model import build_model, solve
from .scenarios import apply_scenario, compare


def compare_reference(root: Path, report: dict) -> dict:
    path = root / "output" / "OptimizationOutputNetworkSummary.txt"
    if not path.exists():
        return {"available": False}
    rows = read_table(path, "\t")
    if len(rows) != 1:
        raise ValueError("Expected exactly one reference summary row")
    fields = {"total": "TotalCost", "production": "TotalProductionCost",
              "transportation": "TotalTransportationCost", "warehousing": "TotalOutboundWarehousingCost",
              "fixed": "TotalFixedOperatingCost"}
    target = {key: float(rows[0][field]) for key, field in fields.items()}
    if any(not math.isfinite(v) for v in target.values()):
        raise ValueError("Reference costs must be finite")
    if report["status"] != "optimal":
        return {"available": True, "matches": False, "reason": "Reconstruction is not optimal"}
    differences = {key: report["costs"][key] - value for key, value in target.items()}
    matches = all(math.isclose(report["costs"][key], value, rel_tol=1e-6, abs_tol=0.1)
                  for key, value in target.items())
    return {"available": True, "matches": matches, "reference_costs": target,
            "cost_deltas": differences,
            "total_delta_pct": 100 * differences["total"] / target["total"] if target["total"] else None,
            "note": "A close objective is not proof that the original business rules were fully recovered."}


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import-zip", help="Import only known input/reference data files")
    importer.add_argument("archive", type=Path)
    importer.add_argument("--destination", type=Path, default=Path("data/private/anonymous"))
    for command in ("inspect", "solve", "scenario"):
        command_parser = commands.add_parser(command)
        command_parser.add_argument("--data", type=Path, default=Path("data/demo"))
        if command != "inspect":
            command_parser.add_argument("--solver", choices=("highs", "gurobi"), default="highs")
            command_parser.add_argument("--time-limit", type=float, default=60.0)
            command_parser.add_argument("--output", type=Path, default=Path(f"reports/{command}.json"))
        if command == "scenario":
            command_parser.add_argument("scenario_file", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "import-zip":
            destination = import_archive(args.archive, args.destination)
            print(json.dumps(load_network(destination).summary(), indent=2))
            return
        network = load_network(args.data)
        if args.command == "inspect":
            print(json.dumps(network.summary(), indent=2))
            return
        baseline = solve(build_model(network), args.solver, args.time_limit)
        if args.command == "solve":
            payload = {"network": network.summary(), "baseline": baseline,
                       "reference_comparison": compare_reference(args.data, baseline)}
            console = {"status": baseline["status"], "costs": baseline["costs"],
                       "reference_comparison": payload["reference_comparison"]}
        else:
            scenario = json.loads(args.scenario_file.read_text(encoding="utf-8"))
            modified, closed = apply_scenario(network, scenario)
            changed = solve(build_model(modified, closed), args.solver, args.time_limit)
            payload = {"scenario": scenario, "baseline": baseline, "scenario_result": changed,
                       "comparison": compare(baseline, changed)}
            console = {"scenario": scenario["name"], "status": changed["status"],
                       "comparison": payload["comparison"]}
        write_json(args.output, payload)
        print(json.dumps(console, indent=2, allow_nan=False))
        print(f"Full report: {args.output}")
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        parser.exit(2, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
