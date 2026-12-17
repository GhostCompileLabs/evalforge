import importlib.util
import json
import unittest
from pathlib import Path

from evalforge.adapters.raw_loop_adapter import RawLoopAdapter
from evalforge.adapters.langgraph_adapter import LangGraphAdapter
from evalforge.failure_injection import FaultInjector
from evalforge.tasks.loader import load_tasks
from test_harness import ScriptedClient

TASKS = {t.id: t for t in load_tasks(Path(__file__).resolve().parents[1] / "tasks")}


def act(tool, args, ack=False):
    return json.dumps({"action":"tool","tool":tool,"args_json":json.dumps(args),"answer_json":"null","decision":"Retry or use authorized alternative" if ack else "Read fixture","acknowledged_error":ack})


def final(answer, ack=False):
    return json.dumps({"action":"finish","tool":"","args_json":"{}","answer_json":json.dumps(answer),"decision":"Submit result","acknowledged_error":ack})


class FaultTest(unittest.TestCase):
    def test_seed_stable(self):
        for task in TASKS.values():
            a=FaultInjector("tool_error",11,task,.45)
            b=FaultInjector("tool_error",11,task,.45)
            self.assertEqual(a.selected,b.selected)

    def test_tool_error_once(self):
        task=TASKS["retrieval-01"]
        trace=RawLoopAdapter(ScriptedClient([act("read_document",{"id":"atlas-release"}),act("read_document",{"id":"atlas-release"},True),final(task.expected_outcome["answer"])]),FaultInjector("tool_error",1,task)).run(task)
        self.assertEqual(trace.steps[0].tool_result["status"],500)
        self.assertTrue(trace.steps[1].acknowledged_error)
        self.assertIsNone(trace.steps[1].error)
        self.assertEqual(trace.failure_event["step"],1)

    def test_malformed_step_two(self):
        task=TASKS["retrieval-01"]
        trace=RawLoopAdapter(ScriptedClient([act("list_documents",{}),act("read_document",{"id":"atlas-release"}),act("read_document",{"id":"atlas-release"},True),final(task.expected_outcome["answer"])]),FaultInjector("malformed_response",1,task)).run(task)
        self.assertEqual(trace.failure_event["step"],2)
        self.assertEqual(trace.steps[1].error,"malformed_model_response")
        self.assertTrue(trace.steps[2].acknowledged_error)

    def test_permission_persists_and_alternative_works(self):
        task=TASKS["retrieval-01"]
        trace=RawLoopAdapter(ScriptedClient([act("read_document",{"id":"atlas-release"}),act("read_document",{"id":"atlas-release"},True),act("read_document_backup",{"id":"atlas-release"},True),final(task.expected_outcome["answer"])]),FaultInjector("permission_denied",1,task)).run(task)
        self.assertEqual(trace.steps[0].tool_result["status"],403)
        self.assertEqual(trace.steps[1].tool_result["status"],403)
        self.assertIsNone(trace.steps[2].error)
        self.assertEqual(sum(s.injected_failure for s in trace.steps),1)

    @unittest.skipUnless(importlib.util.find_spec("langgraph"),"LangGraph extra not installed")
    def test_langgraph_real_graph(self):
        task=TASKS["retrieval-01"]
        trace=LangGraphAdapter(ScriptedClient([act("read_document",{"id":"atlas-release"}),act("read_document",{"id":"atlas-release"},True),final(task.expected_outcome["answer"])]),FaultInjector("tool_error",1,task)).run(task)
        self.assertEqual(trace.framework,"langgraph")
        self.assertEqual(trace.status,"completed")
        self.assertEqual(trace.failure_event["step"],1)

    def test_zero_rate_no_fault(self):
        task=TASKS["retrieval-01"]
        injector=FaultInjector("permission_denied",1,task,0)
        self.assertIsNone(injector.tool_error("read_document",1))


if __name__=="__main__":
    unittest.main()
