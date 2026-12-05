"""Exercise the API boundary and real local solving with controlled LLM responses."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from supply_chain_copilot.cli import main
from supply_chain_copilot.data import load_network
from supply_chain_copilot.llm import DeepSeekClient, explain_result, cost_summary, load_settings, parse_request


def reply(content, finish="stop"):
    return StringIO(json.dumps({"choices": [{"finish_reason": finish, "message": {"content": content}}],
                                "usage": {"total_tokens": 12}}))


class LLMTests(unittest.TestCase):
    def setUp(self):
        self.network = load_network(ROOT / "tests/fixtures/minimal_network")
        self.client = DeepSeekClient("test-secret")
        self.ready = {"status": "ready", "interpretation": "Increase C1 P1 demand by 10 percent.", "scenario": {"name": "Increase demand", "changes": [
            {"type": "adjust_demand", "customer": "C1", "product": "P1", "multiplier": 1.1}
        ]}}

    def test_environment_precedence_and_secret_repr(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text('DEEPSEEK_API_KEY="file-key"\nDEEPSEEK_MODEL=deepseek-flash\n')
            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "environment-key"}, clear=True):
                client = DeepSeekClient.from_settings(path)
                self.assertEqual(client.api_key, "environment-key")
                self.assertEqual(load_settings(path)["DEEPSEEK_MODEL"], "deepseek-flash")
                self.assertNotIn("environment-key", repr(client))

    def test_contract_and_catalog_are_sent_and_entities_are_validated(self):
        bad = json.loads(json.dumps(self.ready))
        bad["scenario"]["changes"][0]["customer"] = "invented"
        with patch("supply_chain_copilot.llm.urlopen", return_value=reply(json.dumps(bad))) as call:
            with self.assertRaisesRegex(ValueError, "Unknown customer"):
                parse_request(self.client, self.network, "Increase demand")
            request = call.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.deepseek.com/chat/completions")
            payload = json.loads(request.data)
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            context = json.loads(payload["messages"][1]["content"])
            self.assertIn(["C1", "P1", 100], context["catalog"]["demand"])
            self.assertIn("set_production_limit", context["contract"])

    def test_clarified_request_carries_original_text_and_requires_a_restatement(self):
        turns = [("How much should C1 P1 demand increase?", "10 percent")]
        with patch.object(self.client, "chat", return_value=json.dumps(self.ready)) as chat:
            plan = parse_request(self.client, self.network, "Increase C1 P1 demand", clarifications=turns)
        context = json.loads(chat.call_args.args[1])
        self.assertEqual(context["request"], "Increase C1 P1 demand")
        self.assertEqual(context["clarifications"], [{"question": turns[0][0], "answer": turns[0][1]}])
        self.assertEqual(plan["interpretation"], self.ready["interpretation"])
        with patch.object(self.client, "chat", return_value=json.dumps({**self.ready, "interpretation": " "})):
            with self.assertRaisesRegex(ValueError, "restate"):
                parse_request(self.client, self.network, "Increase C1 P1 demand", clarifications=turns)

    def test_ui_plan_requests_english_for_a_chinese_question(self):
        request = "把 C1 的 P1 需求提高 10%"
        with patch.object(self.client, "chat", return_value=json.dumps(self.ready)) as chat:
            plan = parse_request(self.client, self.network, request, english_output=True)
        self.assertIn("clarification.question in English only", chat.call_args.args[0])
        self.assertEqual(json.loads(chat.call_args.args[1])["request"], request)
        self.assertEqual(plan["interpretation"], self.ready["interpretation"])

    def test_percentage_capacity_request_can_prompt_for_absolute_units(self):
        question = "What is the new absolute production limit in units for P1 at F1?"
        response = {"status": "clarification", "question": question}
        with patch.object(self.client, "chat", return_value=json.dumps(response)) as chat:
            result = parse_request(self.client, self.network, "Cut P1 production capacity at F1 by 20%",
                                   english_output=True)
        self.assertEqual(result, response)
        self.assertIn("ask for an absolute limit", chat.call_args.args[0])

    def test_empty_truncated_and_http_responses(self):
        for content, finish in (("", "stop"), ("{}", "length")):
            with self.subTest(content=content, finish=finish):
                with patch("supply_chain_copilot.llm.urlopen", return_value=reply(content, finish)):
                    with self.assertRaises(RuntimeError):
                        self.client.chat("Return json", "request")
        error = HTTPError("https://api.deepseek.com", 401, "test-secret", {}, None)
        with patch("supply_chain_copilot.llm.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "HTTP 401") as caught:
                self.client.chat("system", "request")
            self.assertNotIn("test-secret", str(caught.exception))

    def test_ask_runs_real_solver_and_saves_explanation(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "ask.json"
            argv = ["run.py", "ask", "Increase C1 P1 demand by 10 percent",
                    "--data", str(ROOT / "tests/fixtures/minimal_network"), "--output", str(output)]
            responses = [reply(json.dumps(self.ready)), reply("成本增加 37。")]
            console = StringIO()
            with patch.object(sys, "argv", argv), redirect_stdout(console):
                with patch("supply_chain_copilot.cli.DeepSeekClient.from_settings", return_value=self.client):
                    with patch("supply_chain_copilot.llm.urlopen", side_effect=responses):
                        main()
            payload = json.loads(output.read_text())
            self.assertEqual(payload["scenario_result"]["status"], "optimal")
            self.assertAlmostEqual(payload["comparison"]["cost_delta"]["total"], 37)
            self.assertEqual(payload["llm"]["explanation"], "成本增加 37。")
            self.assertEqual(len(payload["llm"]["usage"]), 2)
            self.assertNotIn("test-secret", output.read_text() + console.getvalue())

    def test_clarification_skips_solver_and_explanation(self):
        clarification = {"status": "clarification", "question": "需求增加多少？"}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "ask.json"
            argv = ["run.py", "ask", "Increase demand", "--data", str(ROOT / "tests/fixtures/minimal_network"),
                    "--output", str(output)]
            with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                with patch("supply_chain_copilot.cli.DeepSeekClient.from_settings", return_value=self.client):
                    with patch("supply_chain_copilot.llm.urlopen", return_value=reply(json.dumps(clarification))):
                        with patch("supply_chain_copilot.cli.solve") as solver:
                            main()
                            solver.assert_not_called()
            self.assertEqual(json.loads(output.read_text())["plan"], clarification)

    def test_explanation_failure_preserves_computed_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "ask.json"
            argv = ["run.py", "ask", "Increase C1 P1 demand by 10 percent",
                    "--data", str(ROOT / "tests/fixtures/minimal_network"), "--output", str(output)]
            with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                with patch("supply_chain_copilot.cli.DeepSeekClient.from_settings", return_value=self.client):
                    with patch("supply_chain_copilot.llm.urlopen",
                               side_effect=[reply(json.dumps(self.ready)), TimeoutError()]):
                        main()
            payload = json.loads(output.read_text())
            self.assertAlmostEqual(payload["comparison"]["cost_delta"]["total"], 37)
            self.assertIn("explanation_error", payload["llm"])

    def test_percentage_scale_regression(self):
        # A 100x error reproduced from a live API response.
        payload = {
            "scenario": {"name": "Close lane", "changes": []},
            "baseline": {"status": "optimal", "costs": {"total": 54922796.89347548},
                         "max_constraint_violation": 0, "flows": [], "production": []},
            "scenario_result": {"status": "optimal", "costs": {"total": 54929401.319614865},
                                "max_constraint_violation": 0, "flows": [], "production": []},
            "comparison": {"cost_comparison_available": True,
                           "cost_delta": {"total": 6604.426139384508},
                           "total_cost_delta_pct": 0.01202492682991728},
        }
        for narrative in ("Cost increases by **1.20%**.", "Cost increases by 1.20 percent."):
            with self.subTest(narrative=narrative):
                with patch.object(self.client, "chat", return_value=narrative):
                    with self.assertRaisesRegex(ValueError, "disagrees"):
                        explain_result(self.client, payload)
        with patch.object(self.client, "chat", return_value="Cost increases by 0.0120%."):
            self.assertIn("0.0120%", explain_result(self.client, payload))
        self.assertIn("+0.012025%", cost_summary(payload))
