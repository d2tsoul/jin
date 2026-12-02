from __future__ import annotations

import sqlite3
from pathlib import Path

JIN_DIR = ".jin"
DB_FILE = "jin.db"

MIGRATIONS: list[str] = [
    """
    CREATE TABLE projects (
      id INTEGER PRIMARY KEY,
      key TEXT NOT NULL UNIQUE,
      name TEXT NOT NULL,
      description TEXT NOT NULL DEFAULT '',
      next_number INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE milestones (
      id INTEGER PRIMARY KEY,
      project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
      name TEXT NOT NULL COLLATE NOCASE,
      description TEXT NOT NULL DEFAULT '',
      due_date TEXT,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      UNIQUE (project_id, name)
    );

    CREATE TABLE issues (
      id INTEGER PRIMARY KEY,
      project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
      number INTEGER NOT NULL,
      title TEXT NOT NULL,
      description TEXT NOT NULL DEFAULT '',
      state TEXT NOT NULL DEFAULT 'triage'
        CHECK (state IN ('triage', 'backlog', 'in_progress', 'done', 'cancelled')),
      milestone_id INTEGER REFERENCES milestones(id) ON DELETE SET NULL,
      parent_id INTEGER REFERENCES issues(id) ON DELETE SET NULL,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      updated_at TEXT NOT NULL DEFAULT (datetime('now')),
      UNIQUE (project_id, number)
    );
    CREATE INDEX issues_state ON issues(state);
    CREATE INDEX issues_parent ON issues(parent_id);
    CREATE INDEX issues_milestone ON issues(milestone_id);

    CREATE TABLE labels (
      id INTEGER PRIMARY KEY,
      name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      description TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE issue_labels (
      issue_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
      label_id INTEGER NOT NULL REFERENCES labels(id) ON DELETE CASCADE,
      PRIMARY KEY (issue_id, label_id)
    );

    CREATE TABLE issue_blockers (
      blocker_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
      blocked_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      PRIMARY KEY (blocker_id, blocked_id),
      CHECK (blocker_id <> blocked_id)
    );
    CREATE INDEX issue_blockers_blocked ON issue_blockers(blocked_id);

    CREATE TABLE comments (
      id INTEGER PRIMARY KEY,
      issue_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
      author TEXT NOT NULL,
      body TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX comments_issue ON comments(issue_id);

    CREATE TABLE decisions (
      id INTEGER PRIMARY KEY,
      issue_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
      model TEXT NOT NULL,
      verdict TEXT NOT NULL,
      reason TEXT NOT NULL DEFAULT '',
      task_type TEXT,
      assigned_label TEXT,
      raw TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX decisions_issue ON decisions(issue_id);
    """,
]


def migrate(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA foreign_keys = ON")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    for v in range(version, len(MIGRATIONS)):
        # executescript commits any open transaction first, so the script carries its own.
        db.executescript(f"BEGIN;\n{MIGRATIONS[v]}\nPRAGMA user_version = {v + 1};\nCOMMIT;")


def open_db(path: str | Path) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: no implicit transactions, the store opens its own.
    db = sqlite3.connect(str(path), isolation_level=None)
    db.row_factory = sqlite3.Row
    migrate(db)
    return db


def find_root(start: Path | None = None) -> Path | None:
    """Walk up from `start` to the nearest folder that holds .jin/jin.db."""
    current = (start or Path.cwd()).resolve()
    for folder in (current, *current.parents):
        if (folder / JIN_DIR / DB_FILE).exists():
            return folder
    return None


def db_path_for(root: Path) -> Path:
    return root / JIN_DIR / DB_FILE
