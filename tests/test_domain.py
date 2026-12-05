import unittest

from app import ai, domain


class UpgradePathTest(unittest.TestCase):
    def test_major_upgrade_is_high_risk(self):
        project = domain.validate_project(
            {
                "name": "api",
                "current_version": "1.4.2",
                "target_version": "2.0.0",
                "dependencies": "lib | 1.4.2 | 2.0.0 | breaking",
            }
        )
        plan = domain.build_plan(project)
        self.assertEqual(plan["risk"], "high")
        self.assertEqual(plan["decision"], "block")
        self.assertGreaterEqual(plan["score"], 50)

    def test_patch_upgrade_can_go(self):
        project = domain.validate_project(
            {"name": "api", "current_version": "1.4.2", "target_version": "1.4.3"}
        )
        plan = domain.build_plan(project)
        self.assertEqual(plan["decision"], "go")

    def test_bad_version_rejected(self):
        with self.assertRaises(ValueError):
            domain.validate_project({"name": "api", "current_version": "1.2", "target_version": "1.3.0"})

    def test_dependency_line_parsing(self):
        deps = domain.parse_dependencies("sqlalchemy | 1.4.2 | 2.0.0 | breaking\nfastapi, 0.95.0, 0.115.0")
        self.assertEqual(deps[0]["upgrade_type"], "major")
        self.assertTrue(deps[0]["breaking"])
        self.assertEqual(deps[1]["upgrade_type"], "minor")

    def test_plan_has_six_phases_and_tasks(self):
        project = domain.validate_project(
            {
                "name": "api",
                "current_version": "1.0.0",
                "target_version": "1.1.0",
                "dependencies": "lib | 1.0.0 | 1.1.0",
            }
        )
        plan = domain.build_plan(project)
        self.assertEqual(len(plan["phases"]), 6)
        self.assertEqual(len(plan["tasks"]), 6)
        self.assertEqual(plan["tasks"][0]["status"], "pending")

    def test_observation_pass_marks_verification_tasks_done(self):
        project = domain.validate_project(
            {
                "name": "api",
                "current_version": "1.0.0",
                "target_version": "2.0.0",
                "dependencies": "lib | 1.0.0 | 2.0.0",
            }
        )
        plan = domain.build_plan(project)
        updated, observation = domain.apply_observation(plan, "PASS contract\nPASS regression")
        self.assertEqual(observation["status"], "pass")
        self.assertTrue(any(task["phase"] == "verify" and task["status"] == "done" for task in updated["tasks"]))

    def test_observation_failure_blocks_verification_tasks(self):
        project = domain.validate_project(
            {"name": "api", "current_version": "1.0.0", "target_version": "1.0.1"}
        )
        plan = domain.build_plan(project)
        updated, observation = domain.apply_observation(plan, "PASS contract\nFAIL serializer")
        self.assertEqual(observation["status"], "fail")
        self.assertTrue(any(task["status"] == "blocked" for task in updated["tasks"]))

    def test_four_capabilities_are_distinct(self):
        project = domain.validate_project(
            {
                "name": "api",
                "current_version": "1.0.0",
                "target_version": "2.0.0",
                "dependencies": "lib | 1.0.0 | 2.0.0 | breaking",
            }
        )
        plan = domain.build_plan(project)
        outputs = [
            ai.run("judge", project, plan),
            ai.run("explain", project, plan),
            ai.run("generate", project, plan),
            ai.run("observe", project, plan, {"output": "PASS contract"}),
        ]
        self.assertEqual({item["capability"] for item in outputs}, {"judge", "explain", "generate", "observe"})
        self.assertTrue(outputs[2]["code"])
        self.assertTrue(all(item["title"] for item in outputs))

    def test_toggle_task(self):
        project = domain.validate_project(
            {"name": "api", "current_version": "1.0.0", "target_version": "1.0.1"}
        )
        plan = domain.build_plan(project)
        updated = domain.toggle_task(plan, 0)
        self.assertEqual(updated["tasks"][0]["status"], "done")
        self.assertEqual(plan["tasks"][0]["status"], "pending")


if __name__ == "__main__":
    unittest.main()
