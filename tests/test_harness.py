import argparse
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from evalforge.adapters.providers import ConfigurationError, HTTPModelClient, ModelReply, ProviderError
from evalforge.adapters.raw_loop_adapter import RawLoopAdapter
from evalforge.cli import run
from evalforge.tasks.loader import load_tasks, parse_task
from evalforge.tasks.tools import TaskTools, ToolError, evaluate_source

TASKS = Path(__file__).resolve().parents[1] / "tasks"


def action(tool, args):
    return json.dumps({"action": "tool", "tool": tool, "args": args, "decision": "Call tool"})


def finish(answer):
    return json.dumps({"action": "finish", "answer": answer, "decision": "Submit verified result"})


class ScriptedClient:
    alias = "claude"
    model_id = "offline-fixture"
    provenance = "test_fixture"

    def __init__(self, replies):
        self.replies = iter(replies)

    def complete(self, system, messages):
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return ModelReply(value, 0, 0)


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.tasks = {t.id: t for t in load_tasks(TASKS)}

    def test_load_40(self):
        self.assertEqual(len(self.tasks), 40)
        self.assertEqual(Counter(t.category for t in self.tasks.values()),
                         {"retrieval": 10, "multi_step_tool_use": 10, "code_edit_test": 10, "structured_extraction": 10})

    def test_validation(self):
        with self.assertRaises(ValueError):
            parse_task({"id": "missing"})
        raw = json.loads((TASKS / "retrieval-01.json").read_text())
        raw["max_steps"] = True
        with self.assertRaises(ValueError):
            parse_task(raw)

    def test_retrieval_trace(self):
        task = self.tasks["retrieval-01"]
        client = ScriptedClient([action("read_document", {"id": "atlas-release"}), finish(task.expected_outcome["answer"])])
        trace = RawLoopAdapter(client).run(task)
        self.assertEqual(trace.status, "completed")
        self.assertEqual(trace.provenance, "test_fixture")
        self.assertEqual(len(trace.steps), 2)
        self.assertIn("Atlas", trace.steps[0].tool_result)
        self.assertEqual(trace.final_answer, task.expected_outcome["answer"])

    def test_code_edit_and_tests(self):
        task = self.tasks["code-01"]
        client = ScriptedClient([action("read_code", {}), action("write_code", {"source": "def solve(a,b):\n    return a+b"}),
                                 action("run_tests", {}), finish("tests_passed")])
        trace = RawLoopAdapter(client).run(task)
        self.assertTrue(trace.final_state["tests_passed"])
        self.assertTrue(trace.final_state["edited"])

    def test_code_no_arbitrary_execution(self):
        with self.assertRaises(ToolError):
            evaluate_source("def solve(a,b):\n    return __import__('os').system('pwd')", [1, 2])

    def test_calendar_isolation(self):
        task = self.tasks["schedule-01"]
        tools = TaskTools(task)
        booking = tools.call("book", {"people": ["Ben", "Ada"], "slot": "2026-04-02T10:00"})
        self.assertEqual(booking, task.expected_outcome["state"]["booking"])
        self.assertIsNone(TaskTools(task).snapshot()["booking"])
        with self.assertRaises(ToolError):
            tools.call("book", {"people": ["Ben", "Ada"], "slot": "2026-04-02T09:00"})

    def test_malformed_record_and_recovery(self):
        task = self.tasks["retrieval-01"]
        trace = RawLoopAdapter(ScriptedClient(["{oops", action("list_documents", {}), finish("done")])).run(task)
        self.assertEqual(trace.steps[0].error, "malformed_model_response")
        self.assertEqual(trace.status, "completed")

    def test_step_limit(self):
        task = self.tasks["retrieval-01"]
        trace = RawLoopAdapter(ScriptedClient([action("list_documents", {})] * task.max_steps)).run(task)
        self.assertEqual(trace.status, "step_limit")
        self.assertEqual(len(trace.steps), task.max_steps)

    def test_provider_error_not_success(self):
        task = self.tasks["retrieval-01"]
        trace = RawLoopAdapter(ScriptedClient([ProviderError("test transport failure")])).run(task)
        self.assertEqual(trace.status, "provider_error")

    def test_missing_secret(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ConfigurationError):
                HTTPModelClient("claude")
            with self.assertRaises(ConfigurationError):
                HTTPModelClient("gpt")

    def test_provider_error_classification(self):
        import io
        from urllib.error import HTTPError
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fixture-only"}, clear=True):
            client = HTTPModelClient("gpt")
            err = HTTPError(client.url, 429, "Too Many Requests", {}, io.BytesIO(
                b'{"error":{"code":"insufficient_quota","message":"private provider detail"}}'))
            with patch("evalforge.adapters.providers.urlopen", side_effect=err):
                with self.assertRaisesRegex(ProviderError, r"gpt HTTP 429 \(insufficient_quota\)"):
                    client.complete("system", [{"role":"user", "content":"test"}])

    def test_provider_wire_format(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-only", "OPENAI_API_KEY": "test-only"}, clear=True):
            claude = HTTPModelClient("claude")
            with patch.object(claude, "_post", return_value={"content": [{"type": "text", "text": "{}"}], "usage": {"input_tokens": 11, "output_tokens": 3}}) as post:
                reply = claude.complete("system", [{"role": "user", "content": "task"}])
                self.assertEqual((reply.input_tokens, reply.output_tokens), (11, 3))
                self.assertIn("anthropic-version", post.call_args.args[1])
                self.assertIn("messages", post.call_args.args[0])
            gpt = HTTPModelClient("gpt")
            with patch.object(gpt, "_post", return_value={"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 9, "completion_tokens": 2}}) as post:
                reply = gpt.complete("system", [{"role": "user", "content": "task"}])
                self.assertEqual((reply.input_tokens, reply.output_tokens), (9, 2))
                self.assertEqual(post.call_args.args[0]["messages"][0]["role"], "system")

    def test_cli_three_traces(self):
        # Exercise the same runner with an explicit offline fixture client.
        # This tests trace production, not agent capability.
        with tempfile.TemporaryDirectory() as target:
            args = argparse.Namespace(frameworks=["raw"], models=["claude"], tasks=TASKS,
                                      tasks_limit=3, results=target)
            client = ScriptedClient([finish(None)] * 3)
            self.assertEqual(run(args, client_factory=lambda alias: client), 0)
            traces = list(Path(target).rglob("*.json"))
            self.assertEqual(len(traces), 3)
            for file in traces:
                trace = json.loads(file.read_text())
                self.assertEqual(trace["provenance"], "test_fixture")
                self.assertEqual(trace["model_id"], "offline-fixture")


if __name__ == "__main__":
    unittest.main()
