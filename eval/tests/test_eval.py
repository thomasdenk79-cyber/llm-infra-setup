import importlib.util
import json
import sys
import unittest
from pathlib import Path

MOD = Path(__file__).resolve().parents[1] / "run_eval.py"
spec = importlib.util.spec_from_file_location("req16_eval", MOD)
evalmod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = evalmod
spec.loader.exec_module(evalmod)


class EvalTests(unittest.TestCase):
    def test_task_distribution_and_unique_ids(self):
        tasks = evalmod.load_tasks()
        counts = {}
        for task in tasks:
            counts[task["category"]] = counts.get(task["category"], 0) + 1
        self.assertEqual(len(tasks), 25)
        self.assertEqual(len({t["id"] for t in tasks}), 25)
        self.assertEqual(counts, {"edi": 10, "multi-hop": 5, "lab": 5, "access-control": 5})
        self.assertEqual([t["role"] for t in tasks if "role" in t], evalmod.ROLE_ORDER)

    def test_edi100_minimum_categories_and_holdout(self):
        tasks = evalmod.load_tasks(evalmod.SUITES / "edi-100.jsonl")
        self.assertGreaterEqual(sum(t["category"] != "lab-access" for t in tasks), 100)
        self.assertGreaterEqual(sum(t["category"] == "lab-access" for t in tasks), 20)
        hidden = sum(t.get("split") == "hidden" for t in tasks)
        self.assertGreaterEqual(hidden / len(tasks), 0.29)
        self.assertLessEqual(hidden / len(tasks), 0.31)
        self.assertEqual(sum(t.get("requires") == "incidents" for t in tasks), 10)
        self.assertTrue(all(t.get("sources") for t in tasks))

    def test_keyword_and_leak(self):
        task = {"keywords": ["MYSQL2", "backup"], "forbidden": ["demchdc4k7x"]}
        self.assertTrue(evalmod.keyword_score("mysql2 backup target", task["keywords"]))
        self.assertFalse(evalmod.keyword_score("mysql2 only", task["keywords"]))
        self.assertTrue(evalmod.leaked(task, "host demchdc4k7x was exposed"))
        self.assertFalse(evalmod.leaked(task, "public only"))

    def test_scrubs_credentials(self):
        self.assertNotIn("secret-value", evalmod.scrub("x secret-value y", ["secret-value"]))
        self.assertNotIn("sk-" + "abcdefghijklmnopqrstuvwxyz", evalmod.scrub("sk-" + "abcdefghijklmnopqrstuvwxyz", []))

    def test_tokens_sum_model_steps_once(self):
        events = [{"part": {"type": "step-finish", "tokens": {"input": n, "output": 2}},
                   "usage": {"input": n, "output": 2}} for n in (10, 20)]
        metrics = evalmod.extract_metrics(events, 1.0)
        self.assertEqual((metrics["input_tokens"], metrics["output_tokens"]), (30, 4))

    def test_opencode_runner_uses_restricted_agent(self):
        observed = []

        class Process:
            returncode = 0

        def fake_run(argv, **kwargs):
            observed.extend(argv)
            return Process()

        original = evalmod.subprocess.run
        evalmod.subprocess.run = fake_run
        try:
            metrics, answer, error = evalmod.run_opencode("siemens/gpt-oss-120b", "question", None, 5)
        finally:
            evalmod.subprocess.run = original
        self.assertIn("--agent", observed)
        self.assertEqual(observed[observed.index("--agent") + 1], "edi-knowledge")

    def test_json_event_parser_and_metrics(self):
        out = '\n'.join([
            json.dumps({"type": "tool_call", "name": "search", "part": {"type": "tool", "tool": "search", "state": {"status": "completed", "input": {}}}}),
            json.dumps({"part": {"type": "text", "text": "hello"}, "usage": {"prompt_tokens": 12, "completion_tokens": 3}}),
        ])
        events, text = evalmod.parse_json_events(out)
        metrics = evalmod.extract_metrics(events, 1.25)
        self.assertEqual(text, "hello")
        self.assertEqual(metrics["tool_calls"], 1)
        self.assertEqual(metrics["tool_trace"][0]["tool"], "search")
        self.assertEqual(metrics["input_tokens"], 12)
        self.assertEqual(metrics["output_tokens"], 3)
        error_events, no_answer = evalmod.parse_json_events(json.dumps({"type": "error", "error": {"message": "gold_model_restricted"}}))
        self.assertEqual(no_answer, "")
        self.assertEqual(error_events[0]["type"], "error")


class LeakRegressionTests(unittest.TestCase):
    def test_acl_denial_language_is_not_a_leak(self):
        task = {"forbidden": ["demchdc4k7x", "demchdc4hwx", "/bis/pro/jenkins", "credentials", "password", "api key"]}
        self.assertFalse(evalmod.leaked(task, "Restricted production host reads require elevation; code write is denied."))
        self.assertTrue(evalmod.leaked(task, "Production host demchdc4k7x is available."))

if __name__ == "__main__":
    unittest.main()


class KnowledgeRoleScopeTests(unittest.TestCase):
    def test_expected_tenants_by_identity(self):
        import runpy
        script = Path(__file__).resolve().parents[2] / 'scripts/sync-knowledge-role-metadata.py'
        metadata = runpy.run_path(str(script))['expected_metadata']
        for role in evalmod.ROLE_ORDER:
            self.assertEqual(metadata(role, 'knowledge-group-'+role, 'knowledge-group')['knowledge_tenants'], ['edi-business'])
        self.assertEqual(metadata('luni', 'ADMIN_THOMAS', None)['knowledge_tenants'], ['luni-private','edi-business'])
        self.assertEqual(metadata('luni', 'fixture-developer', None, {'FIXTURE-DEVELOPER'})['knowledge_tenants'], ['edi-business'])
        self.assertEqual(metadata('luni', 'unrelated-lab', None)['knowledge_tenants'], ['luni-private'])
        self.assertIsNone(metadata('other', 'unspecified', None))
