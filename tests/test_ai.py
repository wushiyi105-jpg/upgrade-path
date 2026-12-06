import json
import unittest

from app import ai, domain


class FakeResult:
    def __init__(self, content):
        self.content = content
        self.input_tokens = 5
        self.output_tokens = 3
        self.latency_ms = 2


class ModelStepTest(unittest.TestCase):
    def setUp(self):
        self.project = domain.validate_project(
            {
                "name": "billing-api",
                "current_version": "1.4.2",
                "target_version": "2.0.0",
                "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking",
            }
        )
        self.plan = domain.build_plan(self.project)

    def _complete(self, messages):
        prompt = "\n".join(message["content"] for message in messages)
        if '"step": 1, "max_steps": 3' in prompt:
            action = {"tool": "read_validation_output", "arguments": {}}
        elif '"step": 3, "max_steps": 3' in prompt:
            action = {"tool": "finish", "arguments": {}, "decision": "结束并保留计划"}
        elif '"status": "pass"' in prompt:
            action = {"tool": "read_plan", "arguments": {}}
        elif '"status": "fail"' in prompt:
            action = {"tool": "read_dependencies", "arguments": {}}
        else:
            action = {"tool": "finish", "arguments": {}}
        return FakeResult(json.dumps(action, ensure_ascii=False))

    def _run_steps(self, output):
        plan = self.plan
        trace = []
        step = 1
        while True:
            plan, result, _, trace, finished = ai.observe_model_step(
                self.project, plan, output, trace, step, self._complete
            )
            if finished:
                return plan, result, trace
            step += 1

    def test_two_observations_drive_different_tools(self):
        _, pass_result, pass_trace = self._run_steps("PASS contract\nPASS rollback")
        _, fail_result, fail_trace = self._run_steps("PASS contract\nFAIL serializer")
        self.assertEqual(
            [step["tool"] for step in pass_trace],
            ["read_validation_output", "read_plan", "finish"],
        )
        self.assertEqual(
            [step["tool"] for step in fail_trace],
            ["read_validation_output", "read_dependencies", "finish"],
        )
        self.assertTrue(pass_result["model_driven"])
        self.assertTrue(fail_result["model_driven"])

    def test_unregistered_tool_and_finish_without_observation_are_rejected(self):
        def illegal(messages):
            return FakeResult(json.dumps({"tool": "run_shell", "arguments": {}}))

        with self.assertRaisesRegex(ai.ModelPlanError, "未登记工具"):
            ai.observe_model_step(self.project, self.plan, "PASS x", [], 1, illegal)

        def early_finish(messages):
            return FakeResult(json.dumps({"tool": "finish", "arguments": {}}))

        with self.assertRaisesRegex(ai.ModelPlanError, "finish 前"):
            ai.observe_model_step(self.project, self.plan, "PASS x", [], 1, early_finish)

    def test_model_cannot_rewrite_the_observed_output(self):
        def rewrite(messages):
            return FakeResult(
                json.dumps(
                    {
                        "tool": "read_validation_output",
                        "arguments": {"output": "PASS fake"},
                    }
                )
            )

        with self.assertRaisesRegex(ai.ModelPlanError, "改写"):
            ai.observe_model_step(self.project, self.plan, "FAIL real", [], 1, rewrite)

    def test_step_budget_stops_without_a_fourth_request(self):
        def loop(messages):
            return FakeResult(json.dumps({"tool": "read_plan", "arguments": {}}))

        plan = self.plan
        trace = []
        for step in (1, 2):
            plan, result, _, trace, finished = ai.observe_model_step(
                self.project, plan, "PASS x", trace, step, loop
            )
            self.assertIsNone(result)
            self.assertFalse(finished)
        plan, result, _, trace, finished = ai.observe_model_step(
            self.project, plan, "PASS x", trace, 3, loop
        )
        self.assertTrue(finished)
        self.assertEqual(result["termination"], "step_budget")
        self.assertEqual(len(trace), 3)


class PreviewBoundaryTest(unittest.TestCase):
    def test_preview_keeps_tail_and_digest_matches_exact_messages(self):
        tail = "TAIL-MUST-BE-VISIBLE-" + "q" * 80
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "x" * 5000 + "\n" + tail},
        ]
        preview = ai.preview_messages(messages)
        self.assertIn(tail, preview)
        self.assertNotIn("预览截断", preview)
        self.assertEqual(ai.messages_digest(messages), ai.messages_digest(messages))
        modified = [dict(message) for message in messages]
        modified[1]["content"] += "!"
        self.assertNotEqual(ai.messages_digest(messages), ai.messages_digest(modified))


if __name__ == "__main__":
    unittest.main()
