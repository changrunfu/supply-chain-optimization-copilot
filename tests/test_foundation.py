"""Economic invariants and failure cases for the optimization foundation."""
import csv
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from supply_chain_copilot.cli import compare_reference
from supply_chain_copilot.data import LEGACY_SUMMARY, REFERENCE_FIELDS, REFERENCE_SUMMARY, import_archive, load_network
from supply_chain_copilot.model import build_model, solve
from supply_chain_copilot.scenarios import apply_scenario, compare


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        self.network = load_network(ROOT / "tests/fixtures/minimal_network")
        self.baseline = solve(build_model(self.network))

    def scenario(self, changes):
        network, closed = apply_scenario(self.network, {"name": "test", "changes": changes})
        return solve(build_model(network, closed))

    def test_hand_calculated_baseline(self):
        self.assertEqual(self.baseline["status"], "optimal")
        self.assertEqual(self.baseline["model_type"], "LP")
        for field, expected in {"production": 720, "transportation": 495,
                                "warehousing": 60, "fixed": 150, "total": 1425}.items():
            self.assertAlmostEqual(self.baseline["costs"][field], expected)
        self.assertLess(self.baseline["max_constraint_violation"], 1e-6)
        self.assertTrue(compare_reference(ROOT / "tests/fixtures/minimal_network", self.baseline)["matches"])

    def test_marginal_demand_cost_and_baseline_isolation(self):
        changed = self.scenario([{"type": "demand_multiplier", "customer": "C1",
                                  "product": "P1", "multiplier": 1.1}])
        self.assertAlmostEqual(changed["costs"]["total"], 1462)
        self.assertEqual(self.network.demand["C1", "P1"], 100)
        self.assertAlmostEqual(self.baseline["duals"]["balance:C1:P1"], 3.7)

    def test_lane_closure_reroutes_instead_of_dropping_demand(self):
        changed = self.scenario([{"type": "close_lane", "origin": "W",
                                  "destination": "C1", "product": "P1"}])
        self.assertAlmostEqual(changed["costs"]["total"], 1555)
        served = sum(f["units"] for f in changed["flows"]
                     if f["destination"] == "C1" and f["product"] == "P1")
        self.assertAlmostEqual(served, 100)
        self.assertAlmostEqual(compare(self.baseline, changed)["cost_delta"]["total"], 130)

    def test_freight_shock_changes_routing_and_preserves_minimum_flow(self):
        changed = self.scenario([{"type": "freight_multiplier", "origin": "F1",
                                  "destination": "W", "multiplier": 4}])
        self.assertAlmostEqual(changed["costs"]["total"], 1669)
        flow = sum(f["units"] for f in changed["flows"]
                   if f["origin"] == "F1" and f["destination"] == "W")
        self.assertAlmostEqual(flow, 20)

    def test_unreachable_demand_is_infeasible(self):
        changed = self.scenario([{"type": "close_lane", "origin": s,
                                  "destination": "C1", "product": "P1"} for s in ("W", "F1")])
        self.assertEqual(changed["status"], "infeasible")
        self.assertIsNone(changed["costs"])
        self.assertFalse(compare(self.baseline, changed)["cost_comparison_available"])

    def test_closure_does_not_silently_remove_contractual_minimum(self):
        changed = self.scenario([{"type": "close_lane", "origin": "F1", "destination": "W"}])
        self.assertEqual(changed["status"], "infeasible")

    def test_invalid_edits_are_rejected(self):
        cases = [
            {"type": "demand_multiplier", "customer": "missing", "product": "P1", "multiplier": 1.1},
            {"type": "demand_multiplier", "customer": "C1", "product": "P1", "multiplier": -1},
            {"type": "demand_multiplier", "customer": "C1", "product": "P1", "multiplier": True},
            {"type": "demand_multiplier", "customer": "C1", "product": "P1", "multiplier": float("nan")},
            {"type": "close_lane", "origin": "W", "destination": "C1", "product": None},
            {"type": "close_lane", "origin": "W", "destination": "C1", "unexpected": 1},
            {"type": "capacity_shock", "site": "F1", "multiplier": 0.5},
        ]
        for change in cases:
            with self.subTest(change=change), self.assertRaises(ValueError):
                apply_scenario(self.network, {"name": "bad", "changes": [change]})

    def test_reference_mismatch_is_reported(self):
        modified = {**self.baseline, "costs": {**self.baseline["costs"], "transportation": 500, "total": 1430}}
        self.assertFalse(compare_reference(ROOT / "tests/fixtures/minimal_network", modified)["matches"])

    @unittest.skipUnless(importlib.util.find_spec("gurobipy"), "Optional Gurobi dependency is not installed")
    def test_gurobi_agrees_with_hand_calculation(self):
        result = solve(build_model(self.network), solver="gurobi")
        self.assertEqual(result["status"], "optimal")
        self.assertAlmostEqual(result["costs"]["total"], 1425)


class InputIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / "network"
        shutil.copytree(ROOT / "tests/fixtures/minimal_network", self.data)

    def test_archive_import_normalizes_legacy_reference_totals(self):
        archive = self.data.parent / "source.zip"
        target = self.data.parent / "imported"
        expected = json.loads((self.data / REFERENCE_SUMMARY).read_text())["costs"]
        heading = "\t".join(REFERENCE_FIELDS.values())
        values = "\t".join(str(expected[key]) for key in REFERENCE_FIELDS)
        with zipfile.ZipFile(archive, "w") as zipped:
            for path in (self.data / "input").glob("*.csv"):
                zipped.write(path, f"original/input/{path.name}")
            zipped.writestr(f"original/{LEGACY_SUMMARY}", f"{heading}\n{values}\n")
            zipped.writestr("original/output/OtherExport.txt", "results")
        import_archive(archive, target)
        self.assertFalse((target / "output").exists())
        self.assertEqual(json.loads((target / REFERENCE_SUMMARY).read_text())["costs"], expected)
        self.assertEqual(solve(build_model(load_network(target)))["status"], "optimal")

    def test_missing_cost_is_rejected(self):
        path = self.data / "input/Transportation_COSTS.csv"
        lines = path.read_text().splitlines(True)
        path.write_text("".join(lines[:-1]))
        with self.assertRaisesRegex(ValueError, "keys do not match"):
            load_network(self.data)

    def test_duplicate_demand_is_rejected(self):
        path = self.data / "input/Demand.csv"
        lines = path.read_text().splitlines(True)
        path.write_text("".join(lines + [lines[1]]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_network(self.data)

    def test_nonzero_lead_time_is_not_silently_ignored(self):
        path = self.data / "input/Production.csv"
        path.write_text(path.read_text().replace("F1,P1,0", "F1,P1,7"))
        with self.assertRaisesRegex(ValueError, "time-expanded"):
            load_network(self.data)

    def test_signed_cost_coefficients_are_preserved(self):
        path = self.data / "input/Inventory_COSTS.csv"
        path.write_text(path.read_text().replace(",0.2", ",-0.2"))
        network = load_network(self.data)
        result = solve(build_model(network))
        self.assertEqual(result["status"], "optimal")
        self.assertAlmostEqual(result["costs"]["warehousing"], -60)
        self.assertAlmostEqual(result["costs"]["total"], 1305)


if __name__ == "__main__":
    unittest.main()
