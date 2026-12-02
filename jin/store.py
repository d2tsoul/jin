from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from typing import Any, Iterator

STATES = ("triage", "backlog", "in_progress", "done", "cancelled")
_STATE_ALIASES = {"inprogress": "in_progress", "canceled": "cancelled"}
_ISSUE_REF = re.compile(r"^([A-Za-z][A-Za-z0-9]*)-(\d+)$")
_PROJECT_KEY = re.compile(r"^[A-Z][A-Z0-9]{0,9}$")
_SEP = "\x1f"

Row = dict[str, Any]


class JinError(Exception):
    """An error the user can fix. The message says how."""


def normalize_state(value: str) -> str:
    s = re.sub(r"[\s-]+", "_", value.strip().lower())
    s = _STATE_ALIASES.get(s, s)
    if s not in STATES:
        raise JinError(f'Unknown state "{value}". Use one of: {", ".join(STATES)}.')
    return s


def _check_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise JinError(f'"{value}" is not a date. Use YYYY-MM-DD.') from None
    return value


_ISSUE_SELECT = """
  SELECT i.id, p.key || '-' || i.number AS ref, p.key AS project, i.title, i.description, i.state,
         m.name AS milestone,
         (SELECT pp.key || '-' || pi.number FROM issues pi JOIN projects pp ON pp.id = pi.project_id
           WHERE pi.id = i.parent_id) AS parent,
         (SELECT group_concat(name, char(31)) FROM
           (SELECT l.name FROM issue_labels il JOIN labels l ON l.id = il.label_id
             WHERE il.issue_id = i.id ORDER BY l.name)) AS labels,
         i.created_at, i.updated_at
  FROM issues i
  JOIN projects p ON p.id = i.project_id
  LEFT JOIN milestones m ON m.id = i.milestone_id
"""

_LINK_SELECT = """
  SELECT p.key || '-' || i.number AS ref, i.title, i.state
  FROM issues i JOIN projects p ON p.id = i.project_id
"""

_LABEL_SELECT = """
  SELECT l.id, l.name, l.description,
         (SELECT count(*) FROM issue_labels il WHERE il.label_id = l.id) AS issues
  FROM labels l
"""


class Store:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    # ---------- helpers ----------

    def _all(self, sql: str, *params: Any) -> list[Row]:
        return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    def _get(self, sql: str, *params: Any) -> Row | None:
        row = self.db.execute(sql, params).fetchone()
        return dict(row) if row else None

    def _run(self, sql: str, *params: Any) -> sqlite3.Cursor:
        return self.db.execute(sql, params)

    @contextmanager
    def _tx(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    # ---------- projects ----------

    def create_project(self, key: str, name: str, description: str = "") -> Row:
        key = key.strip().upper()
        if not _PROJECT_KEY.match(key):
            raise JinError("Project key must be 1-10 letters or digits and start with a letter, e.g. APP.")
        if not name.strip():
            raise JinError("Project name cannot be empty.")
        if self._get("SELECT 1 FROM projects WHERE key = ?", key):
            raise JinError(f"Project {key} already exists.")
        self._run("INSERT INTO projects (key, name, description) VALUES (?, ?, ?)", key, name.strip(), description)
        return self.get_project(key)

    def list_projects(self) -> list[Row]:
        return self._all("SELECT id, key, name, description, created_at FROM projects ORDER BY key")

    def get_project(self, key: str) -> Row:
        p = self._get(
            "SELECT id, key, name, description, created_at FROM projects WHERE key = ?", key.strip().upper()
        )
        if not p:
            raise JinError(f'Project "{key}" not found. Run "jin project list" to see projects.')
        return p

    def update_project(self, key: str, name: str | None = None, description: str | None = None) -> Row:
        p = self.get_project(key)
        if name is not None and not name.strip():
            raise JinError("Project name cannot be empty.")
        self._run(
            "UPDATE projects SET name = ?, description = ? WHERE id = ?",
            name.strip() if name is not None else p["name"],
            description if description is not None else p["description"],
            p["id"],
        )
        return self.get_project(p["key"])

    def delete_project(self, key: str) -> Row:
        p = self.get_project(key)
        self._run("DELETE FROM projects WHERE id = ?", p["id"])
        return p

    # ---------- milestones ----------

    def _milestone_row(self, project_id: int, name: str) -> Row | None:
        return self._get("SELECT id FROM milestones WHERE project_id = ? AND name = ?", project_id, name.strip())

    def _milestone_id(self, project: Row, name: str) -> int:
        m = self._milestone_row(project["id"], name)
        if not m:
            raise JinError(f'Milestone "{name}" not found in project {project["key"]}.')
        return m["id"]

    def _milestones(self, where: str = "", *params: Any) -> list[Row]:
        return self._all(
            f"""SELECT m.id, p.key AS project, m.name, m.description, m.due_date, m.created_at,
                  (SELECT count(*) FROM issues i WHERE i.milestone_id = m.id
                    AND i.state NOT IN ('done', 'cancelled')) AS open_issues,
                  (SELECT count(*) FROM issues i WHERE i.milestone_id = m.id) AS total_issues
                FROM milestones m JOIN projects p ON p.id = m.project_id
                {where} ORDER BY p.key, m.due_date IS NULL, m.due_date, m.name""",
            *params,
        )

    def create_milestone(self, project: str, name: str, description: str = "", due_date: str | None = None) -> Row:
        p = self.get_project(project)
        name = name.strip()
        if not name:
            raise JinError("Milestone name cannot be empty.")
        if self._milestone_row(p["id"], name):
            raise JinError(f'Milestone "{name}" already exists in project {p["key"]}.')
        self._run(
            "INSERT INTO milestones (project_id, name, description, due_date) VALUES (?, ?, ?, ?)",
            p["id"], name, description, _check_date(due_date),
        )
        return self.get_milestone(p["key"], name)

    def list_milestones(self, project: str | None = None) -> list[Row]:
        if not project:
            return self._milestones()
        return self._milestones("WHERE m.project_id = ?", self.get_project(project)["id"])

    def get_milestone(self, project: str, name: str) -> Row:
        p = self.get_project(project)
        return self._milestones("WHERE m.id = ?", self._milestone_id(p, name))[0]

    def update_milestone(
        self,
        project: str,
        name: str,
        new_name: str | None = None,
        description: str | None = None,
        due_date: str | None = None,
        clear_due: bool = False,
    ) -> Row:
        p = self.get_project(project)
        current = self.get_milestone(p["key"], name)
        final_name = new_name.strip() if new_name is not None else current["name"]
        if not final_name:
            raise JinError("Milestone name cannot be empty.")
        clash = self._milestone_row(p["id"], final_name)
        if clash and clash["id"] != current["id"]:
            raise JinError(f'Milestone "{final_name}" already exists in project {p["key"]}.')
        due = None if clear_due else (_check_date(due_date) if due_date else current["due_date"])
        self._run(
            "UPDATE milestones SET name = ?, description = ?, due_date = ? WHERE id = ?",
            final_name,
            description if description is not None else current["description"],
            due,
            current["id"],
        )
        return self.get_milestone(p["key"], final_name)

    def delete_milestone(self, project: str, name: str) -> Row:
        m = self.get_milestone(project, name)
        self._run("DELETE FROM milestones WHERE id = ?", m["id"])
        return m

    # ---------- issues ----------

    def _issue_id(self, ref: str) -> int:
        match = _ISSUE_REF.match(ref.strip())
        if not match:
            raise JinError(f'"{ref}" is not an issue reference. Use the form KEY-12.')
        row = self._get(
            "SELECT i.id FROM issues i JOIN projects p ON p.id = i.project_id WHERE p.key = ? AND i.number = ?",
            match[1].upper(), int(match[2]),
        )
        if not row:
            raise JinError(f"Issue {ref.strip().upper()} not found.")
        return row["id"]

    @staticmethod
    def _to_issue(row: Row) -> Row:
        row["labels"] = row["labels"].split(_SEP) if row["labels"] else []
        return row

    def _issue_by_id(self, issue_id: int) -> Row:
        row = self._get(f"{_ISSUE_SELECT} WHERE i.id = ?", issue_id)
        assert row is not None
        return self._to_issue(row)

    def _touch(self, issue_id: int) -> None:
        self._run("UPDATE issues SET updated_at = datetime('now') WHERE id = ?", issue_id)

    def create_issue(
        self,
        project: str,
        title: str,
        description: str = "",
        milestone: str | None = None,
        parent: str | None = None,
        labels: list[str] | None = None,
        state: str | None = None,
    ) -> Row:
        title = title.strip()
        if not title:
            raise JinError("Issue title cannot be empty.")
        final_state = normalize_state(state) if state else "triage"
        with self._tx():
            p = self.get_project(project)
            milestone_id = self._milestone_id(p, milestone) if milestone else None
            label_ids = [self._label_id(name) for name in labels or []]
            number = self._get(
                "UPDATE projects SET next_number = next_number + 1 WHERE id = ? RETURNING next_number - 1 AS number",
                p["id"],
            )["number"]
            issue_id = self._run(
                "INSERT INTO issues (project_id, number, title, description, state, milestone_id)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                p["id"], number, title, description, final_state, milestone_id,
            ).lastrowid
            for label_id in label_ids:
                self._run("INSERT OR IGNORE INTO issue_labels (issue_id, label_id) VALUES (?, ?)", issue_id, label_id)
            if parent:
                self._apply_parent(issue_id, self._issue_id(parent))
            return self._issue_by_id(issue_id)

    def get_issue(self, ref: str) -> Row:
        """One issue with its blockers, sub-issues and comments."""
        issue_id = self._issue_id(ref)
        return {
            **self._issue_by_id(issue_id),
            "blocked_by": self._all(
                f"{_LINK_SELECT} JOIN issue_blockers b ON b.blocker_id = i.id WHERE b.blocked_id = ? ORDER BY i.id",
                issue_id,
            ),
            "blocks": self._all(
                f"{_LINK_SELECT} JOIN issue_blockers b ON b.blocked_id = i.id WHERE b.blocker_id = ? ORDER BY i.id",
                issue_id,
            ),
            "sub_issues": self._all(f"{_LINK_SELECT} WHERE i.parent_id = ? ORDER BY i.id", issue_id),
            "comments": self._comments_for(issue_id),
        }

    def list_issues(
        self,
        project: str | None = None,
        state: str | None = None,
        label: str | None = None,
        milestone: str | None = None,
        parent: str | None = None,
        blocked: bool | None = None,
        search: str | None = None,
    ) -> list[Row]:
        where: list[str] = []
        params: list[Any] = []
        if project:
            where.append("i.project_id = ?")
            params.append(self.get_project(project)["id"])
        if state:
            where.append("i.state = ?")
            params.append(normalize_state(state))
        if label:
            where.append("EXISTS (SELECT 1 FROM issue_labels il WHERE il.issue_id = i.id AND il.label_id = ?)")
            params.append(self._label_id(label))
        if milestone:
            where.append("m.name = ?")
            params.append(milestone.strip())
        if parent:
            where.append("i.parent_id = ?")
            params.append(self._issue_id(parent))
        if blocked is not None:
            where.append(
                f"""{'' if blocked else 'NOT '}EXISTS (
                      SELECT 1 FROM issue_blockers b JOIN issues bi ON bi.id = b.blocker_id
                      WHERE b.blocked_id = i.id AND bi.state NOT IN ('done', 'cancelled'))"""
            )
        if search:
            where.append("(i.title LIKE ? ESCAPE '\\' OR i.description LIKE ? ESCAPE '\\')")
            like = "%" + re.sub(r"([\\%_])", r"\\\1", search) + "%"
            params += [like, like]
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return [self._to_issue(r) for r in self._all(f"{_ISSUE_SELECT} {clause} ORDER BY p.key, i.number", *params)]

    def update_issue(self, ref: str, title: str | None = None, description: str | None = None) -> Row:
        issue_id = self._issue_id(ref)
        current = self._issue_by_id(issue_id)
        if title is not None and not title.strip():
            raise JinError("Issue title cannot be empty.")
        self._run(
            "UPDATE issues SET title = ?, description = ?, updated_at = datetime('now') WHERE id = ?",
            title.strip() if title is not None else current["title"],
            description if description is not None else current["description"],
            issue_id,
        )
        return self._issue_by_id(issue_id)

    def move_issue(self, ref: str, state: str, force: bool = False) -> Row:
        """Change an issue's state. Entering in_progress is refused while an open issue blocks it, unless forced."""
        issue_id = self._issue_id(ref)
        new_state = normalize_state(state)
        if new_state == "in_progress" and not force:
            blockers = self._open_blockers(issue_id)
            if blockers:
                names = ", ".join(f'{b["ref"]} ({b["state"]})' for b in blockers)
                raise JinError(
                    f"{ref.strip().upper()} is blocked by {names}. Finish or cancel those first, or pass --force."
                )
        self._run("UPDATE issues SET state = ?, updated_at = datetime('now') WHERE id = ?", new_state, issue_id)
        return self._issue_by_id(issue_id)

    def delete_issue(self, ref: str) -> Row:
        issue_id = self._issue_id(ref)
        issue = self._issue_by_id(issue_id)
        self._run("DELETE FROM issues WHERE id = ?", issue_id)
        return issue

    def set_milestone(self, ref: str, milestone: str | None) -> Row:
        issue_id = self._issue_id(ref)
        issue = self._issue_by_id(issue_id)
        milestone_id = self._milestone_id(self.get_project(issue["project"]), milestone) if milestone else None
        self._run("UPDATE issues SET milestone_id = ?, updated_at = datetime('now') WHERE id = ?", milestone_id, issue_id)
        return self._issue_by_id(issue_id)

    def set_parent(self, ref: str, parent: str | None) -> Row:
        issue_id = self._issue_id(ref)
        if parent is None:
            self._run("UPDATE issues SET parent_id = NULL, updated_at = datetime('now') WHERE id = ?", issue_id)
        else:
            self._apply_parent(issue_id, self._issue_id(parent))
        return self._issue_by_id(issue_id)

    def _apply_parent(self, issue_id: int, parent_id: int) -> None:
        child = self._issue_by_id(issue_id)
        parent = self._issue_by_id(parent_id)
        if child["project"] != parent["project"]:
            raise JinError(
                f'{child["ref"]} and {parent["ref"]} are in different projects. '
                "A sub-issue must share its parent's project."
            )
        loop = self._get(
            """WITH RECURSIVE up(id) AS (
                 SELECT ? UNION SELECT i.parent_id FROM issues i JOIN up ON i.id = up.id WHERE i.parent_id IS NOT NULL
               ) SELECT 1 AS hit FROM up WHERE id = ?""",
            parent_id, issue_id,
        )
        if loop:
            raise JinError(f'{parent["ref"]} cannot be the parent of {child["ref"]}: that would create a loop.')
        self._run("UPDATE issues SET parent_id = ?, updated_at = datetime('now') WHERE id = ?", parent_id, issue_id)

    def tree(self, issue: str | None = None, project: str | None = None) -> list[Row]:
        """Sub-issue tree under one issue, or every top-level issue of a project."""
        select = (
            "SELECT i.id, p.key || '-' || i.number AS ref, i.title, i.state"
            " FROM issues i JOIN projects p ON p.id = i.project_id"
        )

        def build(node: Row) -> Row:
            children = self._all(f"{select} WHERE i.parent_id = ? ORDER BY i.number", node["id"])
            return {
                "ref": node["ref"],
                "title": node["title"],
                "state": node["state"],
                "children": [build(c) for c in children],
            }

        if issue:
            roots = self._all(f"{select} WHERE i.id = ?", self._issue_id(issue))
        elif project:
            roots = self._all(
                f"{select} WHERE i.project_id = ? AND i.parent_id IS NULL ORDER BY i.number",
                self.get_project(project)["id"],
            )
        else:
            raise JinError("Give an issue or a project.")
        return [build(r) for r in roots]

    # ---------- labels ----------

    def _label_id(self, name: str) -> int:
        row = self._get("SELECT id FROM labels WHERE name = ?", name.strip())
        if not row:
            raise JinError(f'Label "{name}" not found. Create it with: jin label create "{name}"')
        return row["id"]

    def _label_by_name(self, name: str) -> Row:
        row = self._get(f"{_LABEL_SELECT} WHERE l.name = ?", name.strip())
        assert row is not None
        return row

    def create_label(self, name: str, description: str = "") -> Row:
        name = name.strip()
        if not name:
            raise JinError("Label name cannot be empty.")
        if self._get("SELECT 1 FROM labels WHERE name = ?", name):
            raise JinError(f'Label "{name}" already exists.')
        self._run("INSERT INTO labels (name, description) VALUES (?, ?)", name, description)
        return self._label_by_name(name)

    def ensure_label(self, name: str, description: str = "") -> Row:
        """Return the label, creating it when it does not exist yet."""
        name = name.strip()
        if not name:
            raise JinError("Label name cannot be empty.")
        self._run("INSERT OR IGNORE INTO labels (name, description) VALUES (?, ?)", name, description)
        return self._label_by_name(name)

    def list_labels(self) -> list[Row]:
        return self._all(f"{_LABEL_SELECT} ORDER BY l.name")

    def delete_label(self, name: str) -> Row:
        self._label_id(name)
        label = self._label_by_name(name)
        self._run("DELETE FROM labels WHERE id = ?", label["id"])
        return label

    def add_label(self, ref: str, name: str, create: bool = False) -> Row:
        issue_id = self._issue_id(ref)
        label_id = self.ensure_label(name)["id"] if create else self._label_id(name)
        self._run("INSERT OR IGNORE INTO issue_labels (issue_id, label_id) VALUES (?, ?)", issue_id, label_id)
        self._touch(issue_id)
        return self._issue_by_id(issue_id)

    def remove_label(self, ref: str, name: str) -> Row:
        issue_id = self._issue_id(ref)
        cur = self._run("DELETE FROM issue_labels WHERE issue_id = ? AND label_id = ?", issue_id, self._label_id(name))
        if not cur.rowcount:
            raise JinError(f'{ref.strip().upper()} does not have the label "{name}".')
        self._touch(issue_id)
        return self._issue_by_id(issue_id)

    # ---------- blockers ----------

    def _open_blockers(self, issue_id: int) -> list[Row]:
        return self._all(
            f"""{_LINK_SELECT} JOIN issue_blockers b ON b.blocker_id = i.id
                WHERE b.blocked_id = ? AND i.state NOT IN ('done', 'cancelled') ORDER BY i.id""",
            issue_id,
        )

    def add_blocker(self, blocker: str, blocked: str) -> Row:
        """Record that `blocker` blocks `blocked`."""
        blocker_id = self._issue_id(blocker)
        blocked_id = self._issue_id(blocked)
        if blocker_id == blocked_id:
            raise JinError("An issue cannot block itself.")
        loop = self._get(
            """WITH RECURSIVE down(id) AS (
                 SELECT ? UNION SELECT b.blocked_id FROM issue_blockers b JOIN down ON b.blocker_id = down.id
               ) SELECT 1 AS hit FROM down WHERE id = ?""",
            blocked_id, blocker_id,
        )
        if loop:
            raise JinError(
                f"{blocked.strip().upper()} already blocks {blocker.strip().upper()}, directly or through other "
                "issues. Adding this would create a loop."
            )
        self._run("INSERT OR IGNORE INTO issue_blockers (blocker_id, blocked_id) VALUES (?, ?)", blocker_id, blocked_id)
        self._touch(blocked_id)
        return self.get_issue(blocked)

    def remove_blocker(self, blocker: str, blocked: str) -> Row:
        cur = self._run(
            "DELETE FROM issue_blockers WHERE blocker_id = ? AND blocked_id = ?",
            self._issue_id(blocker), self._issue_id(blocked),
        )
        if not cur.rowcount:
            raise JinError(f"{blocker.strip().upper()} does not block {blocked.strip().upper()}.")
        return self.get_issue(blocked)

    def list_blockers(self, ref: str) -> Row:
        issue = self.get_issue(ref)
        return {"issue": issue["ref"], "blocked_by": issue["blocked_by"], "blocks": issue["blocks"]}

    # ---------- comments ----------

    def _comments_for(self, issue_id: int) -> list[Row]:
        return self._all(
            """SELECT c.id, p.key || '-' || i.number AS issue, c.author, c.body, c.created_at
               FROM comments c JOIN issues i ON i.id = c.issue_id JOIN projects p ON p.id = i.project_id
               WHERE c.issue_id = ? ORDER BY c.id""",
            issue_id,
        )

    def add_comment(self, ref: str, body: str, author: str = "user") -> Row:
        if not body.strip():
            raise JinError("Comment body cannot be empty.")
        issue_id = self._issue_id(ref)
        self._run(
            "INSERT INTO comments (issue_id, author, body) VALUES (?, ?, ?)", issue_id, author.strip() or "user", body
        )
        self._touch(issue_id)
        return self._comments_for(issue_id)[-1]

    def list_comments(self, ref: str) -> list[Row]:
        return self._comments_for(self._issue_id(ref))

    def delete_comment(self, comment_id: int) -> Row:
        cur = self._run("DELETE FROM comments WHERE id = ?", comment_id)
        if not cur.rowcount:
            raise JinError(f"Comment {comment_id} not found.")
        return {"id": comment_id}

    # ---------- decisions ----------

    def record_decision(
        self,
        ref: str,
        model: str,
        verdict: str,
        reason: str,
        task_type: str | None,
        assigned_label: str | None,
        raw: str,
    ) -> Row:
        self._run(
            "INSERT INTO decisions (issue_id, model, verdict, reason, task_type, assigned_label, raw)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            self._issue_id(ref), model, verdict, reason, task_type, assigned_label, raw,
        )
        return self.list_decisions(ref)[-1]

    def list_decisions(self, ref: str | None = None) -> list[Row]:
        base = """SELECT d.id, p.key || '-' || i.number AS issue, d.model, d.verdict, d.reason, d.task_type,
                         d.assigned_label, d.raw, d.created_at
                  FROM decisions d JOIN issues i ON i.id = d.issue_id JOIN projects p ON p.id = i.project_id"""
        if ref:
            return self._all(f"{base} WHERE d.issue_id = ? ORDER BY d.id", self._issue_id(ref))
        return self._all(f"{base} ORDER BY d.id")
