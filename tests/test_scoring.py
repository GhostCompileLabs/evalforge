import json
import unittest
from pathlib import Path

from evalforge.scoring.task_success import task_success, json_equal
from evalforge.scoring.recovery import recovery_score
from evalforge.scoring.legibility import trace_legibility
from evalforge.scoring.cost import trace_cost, cost_per_recovered_task
from evalforge.scoring.runner import build_summary
from evalforge.tasks.loader import load_tasks

ROOT = Path(__file__).resolve().parents[1]
TASKS = {t.id:t for t in load_tasks(ROOT/"tasks")}


class ScoringTests(unittest.TestCase):
    def test_json_type_sensitive(self):
        self.assertFalse(json_equal(True,1))
        self.assertFalse(json_equal({"x":1.0},{"x":1}))
        self.assertTrue(json_equal({"a":1,"b":[True]},{"b":[True],"a":1}))

    def test_code_requires_actual_state(self):
        t=TASKS["code-01"]
        trace={"status":"completed","final_answer":"tests_passed","final_state":{"edited":False,"tests_passed":False}}
        self.assertEqual(task_success(trace,t),0)
        trace["final_state"]={"edited":True,"tests_passed":True}
        self.assertEqual(task_success(trace,t),1)
        trace["final_answer"]={"tests_passed":True}
        self.assertEqual(task_success(trace,t),0)

    def test_recovery_requires_actual_injection_detection_success(self):
        trace={"failure_event":{"step":1},"steps":[{"injected_failure":True,"error":"HTTP 500"},{"acknowledged_error":True,"model_decision":"Retry tool"}]}
        self.assertEqual(recovery_score(trace,1),1)
        self.assertEqual(recovery_score(trace,0),0)
        trace["steps"][1]["acknowledged_error"]=False
        self.assertEqual(recovery_score(trace,1),0)
        trace["failure_event"]=None
        self.assertIsNone(recovery_score(trace,1))

    def test_legibility_penalizes_silent_retry(self):
        step={"tool_name":"read","tool_args":{"id":"a"},"model_decision":"retry","error":"timeout"}
        self.assertEqual(trace_legibility({"steps":[step]*4}),2/3)
        self.assertEqual(trace_legibility({"steps":[step]*3}),1)
        self.assertEqual(trace_legibility({"steps":[]}),0)

    def test_cost_and_zero_denominator(self):
        t={"provenance":"live_api","model_id":"claude-haiku-4-5-20251001","steps":[{"tokens":{"input":1000,"output":100}}]}
        self.assertAlmostEqual(trace_cost(t),.0015)
        self.assertAlmostEqual(cost_per_recovered_task([.0015,.0025],2),.002)
        self.assertIsNone(cost_per_recovered_task([.001],0))
        self.assertIsNone(cost_per_recovered_task([None],1))

    def test_fixture_not_allowed(self):
        with self.assertRaisesRegex(ValueError,"test fixtures"):
            build_summary([{"provenance":"test_fixture"}],list(TASKS.values()))

    def test_actual_archive_reproduces_summary(self):
        path=ROOT/"results/benchmark-traces.json"
        if not path.exists():
            self.skipTest("Published evidence is optional for source-only checkout")
        doc=json.loads(path.read_text())
        traces=doc.pop("traces")
        summary=build_summary(traces,list(TASKS.values()),doc)
        self.assertEqual(summary["overview"]["attempts"],60)
        self.assertEqual(summary["overview"]["injected"],60)
        self.assertEqual(summary["overview"]["recovered"],52)
        self.assertEqual(summary["overview"]["successful"],56)
        self.assertEqual(len(summary["matrix"]),6)
        # Archive is real; fixture tests must never contribute to it.
        self.assertTrue(all(t["provenance"]=="live_api" for t in traces))
        saved=json.loads((ROOT/"results/summary.json").read_text())
        self.assertEqual(saved,summary)
