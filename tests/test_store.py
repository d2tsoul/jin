import unittest

from jin.db import open_db
from jin.store import JinError, Store, normalize_state


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = open_db(":memory:")
        self.s = Store(self.db)
        self.s.create_project("app", "App")

    def tearDown(self) -> None:
        self.db.close()

    def refs(self, issues):
        return [i["ref"] for i in issues]


class ProjectsAndIssues(StoreCase):
    def test_numbers_issues_per_project_and_starts_in_triage(self):
        self.s.create_project("API", "Api")
        self.assertEqual(self.s.create_issue("APP", "One")["ref"], "APP-1")
        self.assertEqual(self.s.create_issue("APP", "Two")["ref"], "APP-2")
        api = self.s.create_issue("api", "First")
        self.assertEqual((api["ref"], api["state"]), ("API-1", "triage"))

    def test_rejects_duplicate_keys_and_empty_titles(self):
        with self.assertRaises(JinError):
            self.s.create_project("APP", "Again")
        with self.assertRaises(JinError):
            self.s.create_issue("APP", "  ")

    def test_failed_create_does_not_use_a_number(self):
        with self.assertRaises(JinError):
            self.s.create_issue("APP", "One", labels=["missing"])
        with self.assertRaises(JinError):
            self.s.create_issue("APP", "One", parent="APP-99")
        self.assertEqual(self.s.create_issue("APP", "One")["ref"], "APP-1")

    def test_updates_title_and_description(self):
        self.s.create_issue("APP", "Old")
        i = self.s.update_issue("app-1", title="New", description="Details")
        self.assertEqual((i["title"], i["description"]), ("New", "Details"))

    def test_deleting_a_project_removes_its_issues(self):
        self.s.create_issue("APP", "One")
        self.s.delete_project("APP")
        self.assertEqual(self.s.list_issues(), [])

    def test_does_not_reuse_the_number_of_a_deleted_issue(self):
        self.s.create_issue("APP", "One")
        self.s.delete_issue("APP-1")
        self.assertEqual(self.s.create_issue("APP", "Two")["ref"], "APP-2")

    def test_search_treats_wildcards_as_text(self):
        self.s.create_issue("APP", "Reach 100% coverage")
        self.s.create_issue("APP", "Other")
        self.assertEqual(self.refs(self.s.list_issues(search="100%")), ["APP-1"])
        self.assertEqual(self.s.list_issues(search="_"), [])


class States(StoreCase):
    def test_normalizes_state_names(self):
        self.assertEqual(normalize_state("In Progress"), "in_progress")
        self.assertEqual(normalize_state("in-progress"), "in_progress")
        self.assertEqual(normalize_state("Canceled"), "cancelled")
        with self.assertRaises(JinError):
            normalize_state("review")

    def test_moves_through_the_lifecycle(self):
        self.s.create_issue("APP", "One")
        for state in ("backlog", "in_progress", "done", "cancelled"):
            self.assertEqual(self.s.move_issue("APP-1", state)["state"], state)


class Blockers(StoreCase):
    def setUp(self) -> None:
        super().setUp()
        for title in ("Schema", "Endpoint", "Screen"):
            self.s.create_issue("APP", title)

    def test_refuses_to_start_a_blocked_issue_until_the_blocker_closes(self):
        self.s.add_blocker("APP-1", "APP-2")
        with self.assertRaisesRegex(JinError, "blocked by APP-1"):
            self.s.move_issue("APP-2", "in_progress")
        self.assertEqual(self.s.move_issue("APP-2", "in_progress", force=True)["state"], "in_progress")
        self.s.move_issue("APP-2", "backlog")
        self.s.move_issue("APP-1", "done")
        self.assertEqual(self.s.move_issue("APP-2", "in_progress")["state"], "in_progress")

    def test_rejects_self_blocks_and_loops(self):
        with self.assertRaises(JinError):
            self.s.add_blocker("APP-1", "APP-1")
        self.s.add_blocker("APP-1", "APP-2")
        self.s.add_blocker("APP-2", "APP-3")
        with self.assertRaisesRegex(JinError, "loop"):
            self.s.add_blocker("APP-3", "APP-1")

    def test_lists_both_directions_and_filters_blocked_issues(self):
        self.s.add_blocker("APP-1", "APP-2")
        self.assertEqual(self.refs(self.s.get_issue("APP-2")["blocked_by"]), ["APP-1"])
        self.assertEqual(self.refs(self.s.get_issue("APP-1")["blocks"]), ["APP-2"])
        self.assertEqual(self.refs(self.s.list_issues(blocked=True)), ["APP-2"])
        self.assertEqual(self.refs(self.s.list_issues(blocked=False)), ["APP-1", "APP-3"])
        self.s.remove_blocker("APP-1", "APP-2")
        self.assertEqual(self.s.list_issues(blocked=True), [])


class SubIssues(StoreCase):
    def test_builds_a_tree_and_rejects_loops_and_cross_project_parents(self):
        self.s.create_issue("APP", "Epic")
        self.s.create_issue("APP", "Child", parent="APP-1")
        self.s.create_issue("APP", "Grandchild", parent="APP-2")
        self.assertEqual(self.refs(self.s.get_issue("APP-1")["sub_issues"]), ["APP-2"])
        self.assertEqual(self.s.tree(issue="APP-1")[0]["children"][0]["children"][0]["ref"], "APP-3")
        self.assertEqual(len(self.s.tree(project="APP")), 1)
        with self.assertRaisesRegex(JinError, "loop"):
            self.s.set_parent("APP-1", "APP-3")
        with self.assertRaisesRegex(JinError, "loop"):
            self.s.set_parent("APP-1", "APP-1")

        self.s.create_project("API", "Api")
        self.s.create_issue("API", "Other")
        with self.assertRaisesRegex(JinError, "different projects"):
            self.s.set_parent("API-1", "APP-1")
        self.assertIsNone(self.s.set_parent("APP-3", None)["parent"])


class Labels(StoreCase):
    def test_creates_attaches_filters_and_removes_labels(self):
        self.s.create_label("claude:opus 5.5 medium")
        self.s.create_label("gemini:neon high")
        with self.assertRaisesRegex(JinError, "already exists"):
            self.s.create_label("Gemini:Neon High")
        self.s.create_issue("APP", "One", labels=["gemini:neon high"])
        self.s.create_issue("APP", "Two")
        self.s.add_label("APP-1", "claude:opus 5.5 medium")
        self.assertEqual(self.s.get_issue("APP-1")["labels"], ["claude:opus 5.5 medium", "gemini:neon high"])
        self.assertEqual(self.refs(self.s.list_issues(label="gemini:neon high")), ["APP-1"])
        with self.assertRaisesRegex(JinError, "not found"):
            self.s.add_label("APP-2", "missing")
        self.assertEqual(self.s.add_label("APP-2", "new one", create=True)["labels"], ["new one"])
        self.assertEqual(self.s.remove_label("APP-1", "gemini:neon high")["labels"], ["claude:opus 5.5 medium"])
        self.s.delete_label("claude:opus 5.5 medium")
        self.assertEqual(self.s.get_issue("APP-1")["labels"], [])


class Milestones(StoreCase):
    def test_holds_a_description_and_counts_its_issues(self):
        self.s.create_milestone("APP", "v1", "First release", "2027-01-15")
        self.s.create_issue("APP", "One", milestone="v1")
        self.s.create_issue("APP", "Two")
        self.s.set_milestone("APP-2", "v1")
        self.s.move_issue("APP-2", "done")
        m = self.s.get_milestone("APP", "v1")
        self.assertEqual(
            (m["description"], m["due_date"], m["open_issues"], m["total_issues"]),
            ("First release", "2027-01-15", 1, 2),
        )
        self.assertEqual(len(self.s.list_issues(milestone="v1")), 2)
        m = self.s.update_milestone("APP", "v1", new_name="v1.0", clear_due=True)
        self.assertEqual((m["name"], m["due_date"]), ("v1.0", None))
        self.assertIsNone(self.s.set_milestone("APP-1", None)["milestone"])
        self.s.delete_milestone("APP", "v1.0")
        self.assertIsNone(self.s.get_issue("APP-2")["milestone"])

    def test_rejects_a_milestone_from_another_project_and_bad_dates(self):
        self.s.create_project("API", "Api")
        self.s.create_milestone("API", "beta")
        self.s.create_issue("APP", "One")
        with self.assertRaisesRegex(JinError, "not found in project APP"):
            self.s.set_milestone("APP-1", "beta")
        for bad in ("soon", "2027-02-30"):
            with self.assertRaisesRegex(JinError, "YYYY-MM-DD"):
                self.s.create_milestone("APP", "x", due_date=bad)


class Comments(StoreCase):
    def test_adds_lists_and_deletes_comments(self):
        self.s.create_issue("APP", "One")
        c = self.s.add_comment("APP-1", "Looks good", "ana")
        self.s.add_comment("APP-1", "Second", "bo")
        self.assertEqual([x["author"] for x in self.s.list_comments("APP-1")], ["ana", "bo"])
        self.s.delete_comment(c["id"])
        self.assertEqual(len(self.s.get_issue("APP-1")["comments"]), 1)
        with self.assertRaises(JinError):
            self.s.delete_comment(999)


if __name__ == "__main__":
    unittest.main()
