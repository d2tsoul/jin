import json
import unittest

from jin.db import open_db
from jin.decision import DECISION_AUTHOR, parse_answer, triage_all, triage_issue
from jin.settings import DEFAULT_SETTINGS, default_settings, validate_settings
from jin.store import JinError, Store


def reply(**answer):
    return lambda messages, settings: json.dumps(answer)


class DecisionCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = open_db(":memory:")
        self.s = Store(self.db)
        self.s.create_project("APP", "App")
        self.s.create_issue("APP", "Add a rate limit to the login endpoint", "Max 5 tries a minute.")
        self.settings = default_settings()

    def tearDown(self) -> None:
        self.db.close()

    def triage(self, **answer):
        return triage_issue(self.s, self.settings, "APP-1", reply(**answer))


class TriageIssue(DecisionCase):
    def test_accept_moves_to_backlog_assigns_label_comments_and_logs(self):
        r = self.triage(verdict="accept", reason="Clear.", task_type="backend")
        self.assertEqual(r["issue"]["state"], "backlog")
        self.assertEqual(r["issue"]["labels"], ["gemini:neon high"])
        self.assertEqual(r["issue"]["comments"][-1]["author"], DECISION_AUTHOR)
        d = r["decision"]
        self.assertEqual((d["verdict"], d["task_type"], d["assigned_label"]), ("accept", "backend", "gemini:neon high"))
        self.assertEqual(len(self.s.list_decisions("APP-1")), 1)

    def test_routes_an_ios_task_to_the_ios_label(self):
        r = self.triage(verdict="accept", reason="ok", task_type="iOS")
        self.assertEqual(r["issue"]["labels"], ["claude:sonnet 5.5 medium"])

    def test_skips_the_label_when_assign_model_is_off(self):
        self.settings["assignModel"] = False
        r = self.triage(verdict="accept", reason="ok", task_type="backend")
        self.assertEqual(r["issue"]["state"], "backlog")
        self.assertEqual(r["issue"]["labels"], [])
        self.assertIsNone(r["decision"]["assigned_label"])

    def test_replaces_an_earlier_routed_label_and_keeps_other_labels(self):
        self.s.add_label("APP-1", "claude:sonnet 5.5 medium", create=True)
        self.s.add_label("APP-1", "urgent", create=True)
        r = self.triage(verdict="accept", reason="ok", task_type="backend")
        self.assertEqual(r["issue"]["labels"], ["gemini:neon high", "urgent"])

    def test_uses_default_label_when_no_rule_matches(self):
        self.settings["defaultLabel"] = "claude:haiku 5.5 low"
        r = self.triage(verdict="accept", reason="ok", task_type=None)
        self.assertEqual(r["issue"]["labels"], ["claude:haiku 5.5 low"])

    def test_needs_info_leaves_the_issue_in_triage_with_a_comment(self):
        r = self.triage(verdict="needs_info", reason="Which endpoint?", task_type="backend")
        self.assertEqual(r["issue"]["state"], "triage")
        self.assertEqual(r["issue"]["labels"], [])
        self.assertIn("Which endpoint?", r["issue"]["comments"][-1]["body"])

    def test_reject_cancels_only_when_cancel_on_reject_is_on(self):
        answer = dict(verdict="reject", reason="Duplicate.", task_type=None)
        self.assertEqual(self.triage(**answer)["issue"]["state"], "triage")
        self.settings["cancelOnReject"] = True
        self.assertEqual(self.triage(**answer)["issue"]["state"], "cancelled")

    def test_refuses_a_disabled_model_bad_replies_and_issues_outside_triage(self):
        ok = reply(verdict="accept", reason="ok", task_type=None)
        with self.assertRaisesRegex(JinError, "off"):
            triage_issue(self.s, {**self.settings, "enabled": False}, "APP-1", ok)
        with self.assertRaisesRegex(JinError, "did not return JSON"):
            triage_issue(self.s, self.settings, "APP-1", lambda m, s: "sure thing")
        self.assertEqual(self.s.get_issue("APP-1")["state"], "triage")
        self.s.move_issue("APP-1", "backlog")
        with self.assertRaisesRegex(JinError, "Only issues in triage"):
            triage_issue(self.s, self.settings, "APP-1", ok)

    def test_sends_parameters_task_types_and_other_open_issues(self):
        self.s.create_issue("APP", "Another open one")
        seen = []

        def complete(messages, settings):
            seen.append("\n".join(m["content"] for m in messages))
            return json.dumps({"verdict": "accept", "reason": "ok", "task_type": "backend"})

        triage_issue(self.s, self.settings, "APP-1", complete)
        self.assertIn(self.settings["parameters"][0], seen[0])
        self.assertIn("- ios", seen[0])
        self.assertIn("Another open one", seen[0])


class TriageAll(DecisionCase):
    def test_verifies_every_triage_issue_and_reports_failures_without_stopping(self):
        self.s.create_issue("APP", "Second")
        self.s.create_issue("APP", "Third", state="backlog")
        calls = []

        def complete(messages, settings):
            calls.append(1)
            if len(calls) == 1:
                raise JinError("boom")
            return json.dumps({"verdict": "accept", "reason": "ok", "task_type": "ios"})

        out = triage_all(self.s, self.settings, "APP", complete)
        self.assertEqual(len(calls), 2)
        self.assertEqual(out["failures"], [{"issue": "APP-1", "error": "boom"}])
        self.assertEqual([r["issue"]["ref"] for r in out["results"]], ["APP-2"])


class ParseAndSettings(unittest.TestCase):
    def test_reads_json_wrapped_in_a_code_fence(self):
        self.assertEqual(
            parse_answer('```json\n{"verdict":"ACCEPT","reason":"x","task_type":""}\n```'),
            {"verdict": "accept", "reason": "x", "task_type": None},
        )
        with self.assertRaisesRegex(JinError, "unknown verdict"):
            parse_answer('{"verdict":"maybe"}')

    def test_fills_defaults_and_rejects_bad_settings(self):
        s = validate_settings({"assignModel": False})
        self.assertEqual((s["assignModel"], s["model"]), (False, DEFAULT_SETTINGS["model"]))
        with self.assertRaisesRegex(JinError, "assignModel"):
            validate_settings({"assignModel": "no"})
        with self.assertRaisesRegex(JinError, "routing"):
            validate_settings({"routing": [{"taskType": "x"}]})
        with self.assertRaisesRegex(JinError, "JSON object"):
            validate_settings([])


if __name__ == "__main__":
    unittest.main()
