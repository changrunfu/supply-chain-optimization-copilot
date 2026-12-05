"""Verify that the scenario view distinguishes a reroute from a supply failure."""
from base64 import b64decode
from importlib.util import find_spec
from pathlib import Path
import re
import unittest
from unittest.mock import patch

if find_spec("streamlit"):
    from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]
HAS_ORIGINAL = any((path / "input" / "Sites.csv").exists() for path in
                   (ROOT / "data/original_supply_chain_data", ROOT / "data/private/anonymous"))


def map_svg(node):
    return "".join(b64decode(data).decode() for data in re.findall(r'data-map-svg="([^"]+)"', node.proto.body))


@unittest.skipUnless(find_spec("streamlit") and HAS_ORIGINAL,
                     "Install UI dependencies and provide the original network")
class StreamlitScenarioTest(unittest.TestCase):
    def test_switching_from_a_reroute_to_an_infeasible_scenario(self):
        entry = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        app = AppTest.from_file(str(entry), default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.title[0].value, "Supply Chain Scenario Simulator")
        self.assertTrue(any("Original network · 92 sites · 11 products" in x.value for x in app.caption))
        self.assertTrue(any("Minimum cost 54,922,796.89" in x.value for x in app.caption))
        self.assertFalse(any(w.label in {"Dataset", "Example"} for w in app.selectbox))
        self.assertFalse(app.radio)
        self.assertFalse(app.sidebar.selectbox)
        self.assertEqual(next(w.options for w in app.selectbox if w.label == "Solver"), ["HiGHS", "Gurobi"])
        baseline = map_svg(app.get("html")[0])
        self.assertIn('viewBox="0 0 960 540"', baseline)
        self.assertIn("F61 → CZ3", baseline)
        self.assertTrue(any("Other Facility (35)" in node.proto.body for node in app.get("html")))
        self.assertEqual([tab.label for tab in app.tabs],
                         ["Baseline shipments", "Sites", "Demand", "Production", "Editable targets"])
        next(w for w in app.selectbox if w.label == "Product ID").select("P7").run()
        self.assertEqual(map_svg(app.get("html")[0]), baseline)
        shipments = next(item.value for item in app.dataframe if "Shipping mode" in item.value)
        self.assertEqual(set(shipments["Product"]), {"P7"})

        def run_closure(origin, customer, product):
            request = f"Close {origin} to {customer} for {product} on M2"
            scenario = {"name": request, "changes": [
                {"type": "close_lane", "origin": origin, "destination": customer,
                 "product": product, "mode": "M2"}
            ]}
            with patch("supply_chain_copilot.llm.DeepSeekClient.from_settings"):
                with patch("supply_chain_copilot.llm.parse_request",
                           return_value={"status": "ready", "interpretation": request, "scenario": scenario}):
                    app.text_area[0].set_value(request)
                    next(w for w in app.button if w.label == "Preview changes").click().run()
            self.assertFalse(app.metric)
            self.assertTrue(any(item.value == request for item in app.text))
            next(w for w in app.button if w.label == "Run scenario").click().run()
            self.assertFalse(app.exception)

        run_closure("F61", "CZ3", "P7")
        self.assertIn("All scenario demand can be met", app.success[0].value)
        self.assertEqual([item.value for item in app.metric],
                         ["54,922,796.89", "54,929,401.32", "+6,604.43"])
        map_pair = next(svg for node in app.get("html") if "Scenario shipping map" in (svg := map_svg(node)))
        self.assertEqual(map_pair.count('viewBox="0 0 960 540"'), 2)
        self.assertIn("Closed options: P7 · M2", map_pair)
        self.assertIn("#a45b08", map_pair)
        next(w for w in app.checkbox if w.label == "Show changed routes only").check().run()
        changed_map = next(svg for node in app.get("html") if "Scenario shipping map" in (svg := map_svg(node)))
        self.assertIn("F61 → CZ3", changed_map)
        self.assertLess(changed_map.count("shipment units"), map_pair.count("shipment units"))
        rows = next(item.value for item in app.dataframe if "Baseline (units)" in item.value)
        self.assertEqual({row["Mode"]: (row["Baseline (units)"], row["Scenario (units)"])
                          for row in rows.to_dict("records")},
                         {"M1": (0, 377842), "M2": (377842, 0)})

        run_closure("F78", "CZ33", "P1")
        self.assertIn("No plan satisfies all scenario demand", app.error[0].value)
        self.assertTrue(any("CZ33 for P1 (6,838,080 units required)" in item.value for item in app.text))
        self.assertFalse(app.metric)
        failed_map = next(svg for node in app.get("html") if "no optimal plan shipping map" in (svg := map_svg(node)))
        self.assertEqual(failed_map.count('viewBox="0 0 960 540"'), 2)
        self.assertIn("Closed options: P1 · M2", failed_map)

    def test_baseline_sensitivity_reoptimizes_without_highs_range(self):
        app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30).run()
        next(w for w in app.selectbox if w.label == "Flow rule to test").select("AGGFLOWCON_1208").run()
        app.number_input[0].set_value(18147960.0).run()
        self.assertTrue(any("range is unavailable" in item.value for item in app.info))
        next(w for w in app.button if w.label == "Run what-if").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(next(w.value for w in app.metric if w.label == "Re-optimized cost change"), "-31.70")

    def test_clarification_can_be_answered_before_running(self):
        app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30).run()
        request = "关闭 F61 到 CZ3 的 P7"
        question = "Which mode should I close?"
        scenario = {"name": "Close P7 on M2", "changes": [
            {"type": "close_lane", "origin": "F61", "destination": "CZ3", "product": "P7", "mode": "M2"}
        ]}
        with patch("supply_chain_copilot.llm.DeepSeekClient.from_settings"), \
                patch("supply_chain_copilot.llm.parse_request", side_effect=[
                    {"status": "clarification", "question": question},
                    {"status": "ready", "interpretation": "关闭 M2 通道", "scenario": scenario},
                ]) as parse:
            app.text_area[0].set_value(request).run()
            next(w for w in app.button if w.label == "Preview changes").click().run()
            self.assertFalse(any(w.label == "Run scenario" for w in app.button))
            self.assertTrue(any(item.value == question for item in app.info))
            app.text_input[0].set_value("只关闭 M2")
            next(w for w in app.button if w.label == "Update preview").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(parse.call_args.kwargs["english_output"])
        self.assertEqual(parse.call_args.kwargs["clarifications"], [(question, "只关闭 M2")])
        self.assertEqual(app.text[0].value, "Close F61 → CZ3 · P7 · M2")
        self.assertFalse(any("关闭" in item.value for item in app.text))
        self.assertTrue(any(w.label == "Run scenario" for w in app.button))
        self.assertFalse(app.metric)
        app.text_area[0].set_value("Change another route").run()
        self.assertFalse(any(w.label == "Run scenario" for w in app.button))
