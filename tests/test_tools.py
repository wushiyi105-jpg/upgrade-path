import unittest

from app import domain, tools


class ToolObservationTest(unittest.TestCase):
    def setUp(self):
        self.project = domain.validate_project(
            {
                "name": "billing-api",
                "repo": "acme/billing",
                "current_version": "1.4.2",
                "target_version": "2.0.0",
                "dependencies": "sqlalchemy | 1.4.2 | 2.0.0 | breaking",
            }
        )
        self.plan = domain.build_plan(self.project)

    def test_pass_and_fail_choose_different_registered_tools(self):
        _, pass_obs, pass_trace, pass_action = tools.observe_flow(
            self.project, self.plan, "PASS test_contract\nPASS test_rollback"
        )
        _, fail_obs, fail_trace, fail_action = tools.observe_flow(
            self.project, self.plan, "PASS test_contract\nFAIL test_serializer"
        )
        self.assertEqual(pass_obs["status"], "pass")
        self.assertEqual(fail_obs["status"], "fail")
        self.assertEqual(pass_trace[1]["tool"], "read_plan")
        self.assertEqual(fail_trace[1]["tool"], "read_dependencies")
        self.assertIn("灰度", pass_action)
        self.assertIn("先修复", fail_action)
        self.assertEqual(pass_trace[0]["tool"], "read_validation_output")
        self.assertEqual(fail_trace[0]["tool"], "read_validation_output")

    def test_only_registered_read_only_tools_can_run(self):
        self.assertTrue(all(item["read_only"] for item in tools.TOOL_SPECS))
        self.assertEqual({item["name"] for item in tools.TOOL_SPECS}, tools.TOOL_NAMES)
        with self.assertRaisesRegex(ValueError, "工具未登记"):
            tools.execute("run_shell", self.project, self.plan, "rm -rf /")
        with self.assertRaisesRegex(ValueError, "工具未登记"):
            tools.execute("http_request", self.project, self.plan, "")


if __name__ == "__main__":
    unittest.main()
