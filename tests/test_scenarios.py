"""Business-rule, sourcing and joint-outage regressions for the scenario interface."""
from dataclasses import replace
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from supply_chain_copilot.data import Production, load_network
from supply_chain_copilot.feasibility import diagnose_infeasibility, screen_outages
from supply_chain_copilot.model import build_model, solve
from supply_chain_copilot.scenarios import apply_scenario


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.network = load_network(ROOT / "tests/fixtures/minimal_network")

    def run_changes(self, changes):
        network, closed = apply_scenario(self.network, {"name": "test", "changes": changes})
        return network, closed, solve(build_model(network, closed))

    def test_six_changes_at_once_and_isolation(self):
        changes = json.loads((ROOT / "tests/fixtures/minimal_network/combined_scenario.json").read_text())["changes"]
        network, closed, result = self.run_changes(changes)
        self.assertEqual(result["status"], "optimal")
        self.assertEqual(network.production[0].limit, 185)
        self.assertAlmostEqual(network.production[0].cost, 2.3)
        self.assertEqual(network.rules[0].rhs, 30)
        self.assertEqual(network.demand["C1", "P1"], 105)
        self.assertEqual(network.arcs[0], self.network.arcs[0])
        self.assertTrue(closed)
        self.assertAlmostEqual(result["costs"]["production"], 185 * 2.3 + 120 * 3)
        self.assertEqual(self.network.demand["C1", "P1"], 100)
        self.assertEqual(self.network.rules[0].rhs, 20)
        self.assertEqual(self.network.production[0].limit, float("inf"))

    def test_demand_value_then_delta(self):
        change = {"type": "adjust_demand", "customer": "C1", "product": "P1"}
        n, _, _ = self.run_changes([{**change, "value": 21}, {**change, "delta": -6}])
        self.assertEqual(n.demand["C1", "P1"], 15)

    def test_production_cap_and_eligibility(self):
        cap = {"type": "set_production_limit", "site": "F1", "product": "P1", "limit": 179}
        n, closed, result = self.run_changes([cap])
        self.assertEqual(result["status"], "infeasible")
        details = diagnose_infeasibility(n, closed, "highs", 10)
        self.assertEqual(details["demand_only_status"], "infeasible")
        self.assertEqual(details["aggregate_production_shortfalls"][0]["demand"], 180)
        self.network = replace(self.network, production=self.network.production + (Production("W", "P1", 6),))
        _, _, result = self.run_changes([cap])
        self.assertEqual(result["status"], "optimal")
        self.assertIn({"site": "W", "product": "P1", "units": 1.0}, result["production"])
        cap["limit"] = 0
        n, closed, result = self.run_changes([cap])
        self.assertEqual(result["status"], "infeasible")  # contractual F1 minimum still applies
        self.assertEqual(diagnose_infeasibility(n, closed, "highs", 10)["demand_only_status"], "optimal")
        _, _, result = self.run_changes([cap, {"type": "set_rule_rhs", "rule": "minimum_F1_W", "rhs": 0}])
        self.assertEqual(result["status"], "optimal")

    def test_independent_and_combined_closures(self):
        catalog = screen_outages(self.network, "highs", 10)
        closures = [{"type": "close_lane", "origin": origin, "destination": "C1", "product": "P1",
                     "mode": "M1"} for origin in ("W", "F1")]
        for change in closures:
            record = next(r for r in catalog["outages"] if r["change"] == change)
            self.assertEqual(record["status"], "optimal")
        network, closed, result = self.run_changes(closures)
        self.assertEqual(result["status"], "infeasible")
        details = diagnose_infeasibility(network, closed, "highs", 10)
        self.assertIn({"customer": "C1", "product": "P1", "demand": 100}, details["unreachable_demand"])

    def test_outage_screen_reuses_exact_zero_but_reoptimizes_small_positive_quantity(self):
        from supply_chain_copilot import feasibility

        real_solve = feasibility.solve

        def solve_with_small_quantity(*args, **kwargs):
            result = real_solve(*args, **kwargs)
            if kwargs.get("include_quantities"):
                quantities = result["variable_quantities"]
                quantities[quantities.index(0.0)] = 1e-8
            return result

        with patch.object(feasibility, "solve", side_effect=solve_with_small_quantity):
            catalog = screen_outages(self.network, "highs", 10)
        records = catalog["outages"]
        self.assertTrue(any(row["evaluation"] == "baseline_solution" for row in records))
        small = next(row for row in records if row["baseline_units"] == 1e-8)
        self.assertEqual(small["evaluation"], "reoptimized")

    def test_constraint_what_if_keeps_existing_lane_closure(self):
        from supply_chain_copilot.scenario_run import run_flow_rule_test, solve_scenario

        network = load_network(ROOT / "data/original_supply_chain_data")
        scenario = {"name": "Close M2", "changes": [
            {"type": "close_lane", "origin": "F61", "destination": "CZ3", "product": "P7", "mode": "M2"},
        ]}
        reference = solve_scenario(network, scenario)["scenario_result"]
        trial = run_flow_rule_test(network, reference, "AGGFLOWCON_1208", 18147960.0,
                                   starting_scenario=scenario)
        self.assertEqual(trial["baseline"]["costs"], reference["costs"])
        self.assertIsNone(trial["flow_rule_test"]["estimated_cost_delta"])
        self.assertAlmostEqual(trial["flow_rule_test"]["actual_cost_delta"], -31.703444, places=5)
        route = [row for row in trial["scenario_result"]["flows"]
                 if (row["origin"], row["destination"], row["product"]) == ("F61", "CZ3", "P7")]
        self.assertEqual({row["mode"]: row["units"] for row in route}, {"M1": 377842})
        self.assertEqual(len(scenario["changes"]), 1)

    def test_reject_invalid_new_edits(self):
        demand = {"type": "adjust_demand", "customer": "C1", "product": "P1"}
        bad = [{**demand, "delta": -101}, {**demand, "delta": 1, "value": 2},
               {"type": "set_rule_rhs", "rule": "missing", "rhs": 0},
               {"type": "set_production_limit", "site": "W", "product": "P1", "limit": 0},
               {"type": "set_production_limit", "site": "F1", "product": "P1", "limit": -1},
               {"type": "production_cost_multiplier", "site": "F1", "product": "P1", "multiplier": True}]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.run_changes([change])
