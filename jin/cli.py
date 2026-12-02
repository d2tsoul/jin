from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .db import JIN_DIR, db_path_for, find_root, open_db
from .decision import triage_all, triage_issue
from .settings import SETTINGS_FILE, load_settings, write_default_settings
from .store import STATES, JinError, Store

Row = dict[str, Any]
STATE_LIST = ", ".join(STATES)

# ---------- context ----------


def _paths() -> tuple[Path, Path]:
    """Database path and settings path."""
    env_db = os.environ.get("JIN_DB")
    if env_db:
        db = Path(env_db).resolve()
        root = db.parent.parent if db.parent.name == JIN_DIR else db.parent
    else:
        root = find_root()
        if root is None:
            raise JinError('No jin database found here or in a parent folder. Run "jin init" first.')
        db = db_path_for(root)
    env_settings = os.environ.get("JIN_SETTINGS")
    return db, Path(env_settings).resolve() if env_settings else root / SETTINGS_FILE


def _store() -> Store:
    db, _ = _paths()
    if not db.exists():
        raise JinError(f'No database at {db}. Run "jin init" first.')
    return Store(open_db(db))


def _text(value: str | None) -> str | None:
    """Option text, or stdin when the value is "-"."""
    return sys.stdin.read().rstrip() if value == "-" else value


# ---------- output ----------


class Out:
    def __init__(self, as_json: bool) -> None:
        self.as_json = as_json

    def emit(self, data: Any, render: Callable[[], str]) -> None:
        print(json.dumps(data, indent=2, ensure_ascii=False) if self.as_json else render())


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "Nothing to show."
    cells = [headers] + [["" if c is None else str(c) for c in row] for row in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    return "\n".join("  ".join(c.ljust(widths[i]) for i, c in enumerate(row)).rstrip() for row in cells)


def _issue_table(issues: list[Row]) -> str:
    return _table(
        ["ISSUE", "STATE", "TITLE", "MILESTONE", "PARENT", "LABELS"],
        [[i["ref"], i["state"], i["title"], i["milestone"], i["parent"], ", ".join(i["labels"])] for i in issues],
    )


def _links(title: str, items: list[Row]) -> list[str]:
    if not items:
        return []
    return ["", f"{title}:"] + [f'  {l["ref"]}  [{l["state"]}]  {l["title"]}' for l in items]


def _comment_lines(comments: list[Row]) -> list[str]:
    lines: list[str] = []
    for c in comments:
        lines.append(f'  #{c["id"]} {c["author"]} at {c["created_at"]}')
        lines += [f"    {line}" for line in c["body"].split("\n")]
    return lines


def _issue_text(i: Row) -> str:
    return "\n".join(
        [
            f'{i["ref"]}  {i["title"]}',
            f'State:     {i["state"]}',
            f'Project:   {i["project"]}',
            f'Milestone: {i["milestone"] or "-"}',
            f'Parent:    {i["parent"] or "-"}',
            f'Labels:    {", ".join(i["labels"]) or "-"}',
            f'Created:   {i["created_at"]}   Updated: {i["updated_at"]}',
            *(["", i["description"]] if i["description"] else []),
            *_links("Blocked by", i["blocked_by"]),
            *_links("Blocks", i["blocks"]),
            *_links("Sub-issues", i["sub_issues"]),
            *(["", "Comments:", *_comment_lines(i["comments"])] if i["comments"] else []),
        ]
    )


def _summary(verb: str, i: Row) -> str:
    return f'{verb} {i["ref"]} [{i["state"]}] {i["title"]}'


def _tree_text(nodes: list[Row], depth: int = 0) -> str:
    lines: list[str] = []
    for n in nodes:
        lines.append(f'{"  " * depth}{n["ref"]}  [{n["state"]}]  {n["title"]}')
        if n["children"]:
            lines.append(_tree_text(n["children"], depth + 1))
    return "\n".join(lines)


def _triage_text(r: Row) -> str:
    issue, decision = r["issue"], r["decision"]
    line = f'{issue["ref"]}: {decision["verdict"]}, now {issue["state"]}'
    if decision["assigned_label"]:
        line += f', model {decision["assigned_label"]}'
    if decision["reason"]:
        line += f'\n  {decision["reason"]}'
    return line


# ---------- handlers ----------


def cmd_init(a: argparse.Namespace, out: Out) -> None:
    root = Path.cwd()
    db = Path(os.environ["JIN_DB"]).resolve() if os.environ.get("JIN_DB") else db_path_for(root)
    existed = db.exists()
    open_db(db).close()
    env_settings = os.environ.get("JIN_SETTINGS")
    settings = Path(env_settings).resolve() if env_settings else root / SETTINGS_FILE
    wrote = write_default_settings(settings)
    out.emit(
        {"db": str(db), "settings": str(settings), "created_db": not existed, "created_settings": wrote},
        lambda: "\n".join(
            [
                f'{"Database already exists at" if existed else "Created database at"} {db}',
                f'{"Wrote default settings to" if wrote else "Kept existing settings at"} {settings}',
            ]
        ),
    )


def cmd_project_create(a: argparse.Namespace, out: Out) -> None:
    p = _store().create_project(a.key, a.name, _text(a.description) or "")
    out.emit(p, lambda: f'Created project {p["key"]} ({p["name"]})')


def cmd_project_list(a: argparse.Namespace, out: Out) -> None:
    items = _store().list_projects()
    out.emit(items, lambda: _table(["KEY", "NAME", "DESCRIPTION"], [[p["key"], p["name"], p["description"]] for p in items]))


def cmd_project_show(a: argparse.Namespace, out: Out) -> None:
    s = _store()
    p = s.get_project(a.key)
    issues = s.list_issues(project=p["key"])
    counts = {state: sum(1 for i in issues if i["state"] == state) for state in STATES}
    milestones = [m["name"] for m in s.list_milestones(p["key"])]
    out.emit(
        {**p, "issue_counts": counts, "milestones": milestones},
        lambda: "\n".join(
            [
                f'{p["key"]}  {p["name"]}',
                *([p["description"]] if p["description"] else []),
                "Issues:     " + ", ".join(f"{state} {counts[state]}" for state in STATES),
                f'Milestones: {", ".join(milestones) or "-"}',
            ]
        ),
    )


def cmd_project_update(a: argparse.Namespace, out: Out) -> None:
    p = _store().update_project(a.key, a.name, _text(a.description))
    out.emit(p, lambda: f'Updated project {p["key"]} ({p["name"]})')


def cmd_project_delete(a: argparse.Namespace, out: Out) -> None:
    if not a.yes:
        raise JinError("This deletes the project with all its issues and milestones. Pass --yes to confirm.")
    p = _store().delete_project(a.key)
    out.emit(p, lambda: f'Deleted project {p["key"]} and everything in it')


def cmd_milestone_create(a: argparse.Namespace, out: Out) -> None:
    m = _store().create_milestone(a.project, a.name, _text(a.description) or "", a.due)
    out.emit(m, lambda: f'Created milestone "{m["name"]}" in {m["project"]}')


def cmd_milestone_list(a: argparse.Namespace, out: Out) -> None:
    items = _store().list_milestones(a.project)
    out.emit(
        items,
        lambda: _table(
            ["PROJECT", "MILESTONE", "DUE", "OPEN", "TOTAL", "DESCRIPTION"],
            [[m["project"], m["name"], m["due_date"], m["open_issues"], m["total_issues"], m["description"]] for m in items],
        ),
    )


def cmd_milestone_show(a: argparse.Namespace, out: Out) -> None:
    s = _store()
    m = s.get_milestone(a.project, a.name)
    issues = s.list_issues(project=m["project"], milestone=m["name"])
    out.emit(
        {**m, "issues": issues},
        lambda: "\n".join(
            [
                f'{m["project"]} / {m["name"]}',
                f'Due:    {m["due_date"] or "-"}',
                f'Issues: {m["open_issues"]} open of {m["total_issues"]}',
                *(["", m["description"]] if m["description"] else []),
                "",
                _issue_table(issues),
            ]
        ),
    )


def cmd_milestone_update(a: argparse.Namespace, out: Out) -> None:
    m = _store().update_milestone(a.project, a.name, a.new_name, _text(a.description), a.due, a.no_due)
    out.emit(m, lambda: f'Updated milestone "{m["name"]}" in {m["project"]}')


def cmd_milestone_delete(a: argparse.Namespace, out: Out) -> None:
    m = _store().delete_milestone(a.project, a.name)
    out.emit(m, lambda: f'Deleted milestone "{m["name"]}" from {m["project"]}')


def cmd_issue_create(a: argparse.Namespace, out: Out) -> None:
    i = _store().create_issue(a.project, a.title, _text(a.description) or "", a.milestone, a.parent, a.label, a.state)
    out.emit(i, lambda: _summary("Created", i))


def cmd_issue_list(a: argparse.Namespace, out: Out) -> None:
    blocked = True if a.blocked else False if a.unblocked else None
    items = _store().list_issues(a.project, a.state, a.label, a.milestone, a.parent, blocked, a.search)
    out.emit(items, lambda: _issue_table(items))


def cmd_issue_show(a: argparse.Namespace, out: Out) -> None:
    i = _store().get_issue(a.issue)
    out.emit(i, lambda: _issue_text(i))


def cmd_issue_tree(a: argparse.Namespace, out: Out) -> None:
    s = _store()
    nodes = s.tree(issue=a.target) if "-" in a.target else s.tree(project=a.target)
    out.emit(nodes, lambda: _tree_text(nodes) or "Nothing to show.")


def cmd_issue_update(a: argparse.Namespace, out: Out) -> None:
    i = _store().update_issue(a.issue, a.title, _text(a.description))
    out.emit(i, lambda: _summary("Updated", i))


def cmd_issue_move(a: argparse.Namespace, out: Out) -> None:
    i = _store().move_issue(a.issue, a.state, a.force)
    out.emit(i, lambda: _summary("Moved", i))


def cmd_issue_set_milestone(a: argparse.Namespace, out: Out) -> None:
    if not a.milestone and not a.none:
        raise JinError("Give a milestone name, or pass --none to clear it.")
    i = _store().set_milestone(a.issue, None if a.none else a.milestone)
    out.emit(i, lambda: f'{i["ref"]} milestone: {i["milestone"] or "none"}')


def cmd_issue_set_parent(a: argparse.Namespace, out: Out) -> None:
    if not a.parent and not a.none:
        raise JinError("Give a parent issue, or pass --none to detach.")
    i = _store().set_parent(a.issue, None if a.none else a.parent)
    out.emit(i, lambda: f'{i["ref"]} parent: {i["parent"] or "none"}')


def cmd_issue_delete(a: argparse.Namespace, out: Out) -> None:
    i = _store().delete_issue(a.issue)
    out.emit(i, lambda: _summary("Deleted", i))


def cmd_label_create(a: argparse.Namespace, out: Out) -> None:
    l = _store().create_label(a.name, a.description or "")
    out.emit(l, lambda: f'Created label "{l["name"]}"')


def cmd_label_list(a: argparse.Namespace, out: Out) -> None:
    items = _store().list_labels()
    out.emit(items, lambda: _table(["LABEL", "ISSUES", "DESCRIPTION"], [[l["name"], l["issues"], l["description"]] for l in items]))


def cmd_label_delete(a: argparse.Namespace, out: Out) -> None:
    l = _store().delete_label(a.name)
    out.emit(l, lambda: f'Deleted label "{l["name"]}" (was on {l["issues"]} issues)')


def cmd_label_add(a: argparse.Namespace, out: Out) -> None:
    i = _store().add_label(a.issue, a.name, a.create)
    out.emit(i, lambda: f'{i["ref"]} labels: {", ".join(i["labels"])}')


def cmd_label_remove(a: argparse.Namespace, out: Out) -> None:
    i = _store().remove_label(a.issue, a.name)
    out.emit(i, lambda: f'{i["ref"]} labels: {", ".join(i["labels"]) or "none"}')


def cmd_block_add(a: argparse.Namespace, out: Out) -> None:
    i = _store().add_blocker(a.blocker, a.blocked)
    out.emit(i, lambda: f'{i["ref"]} is blocked by: {", ".join(b["ref"] for b in i["blocked_by"])}')


def cmd_block_remove(a: argparse.Namespace, out: Out) -> None:
    i = _store().remove_blocker(a.blocker, a.blocked)
    out.emit(i, lambda: f'{i["ref"]} is blocked by: {", ".join(b["ref"] for b in i["blocked_by"]) or "nothing"}')


def cmd_block_list(a: argparse.Namespace, out: Out) -> None:
    b = _store().list_blockers(a.issue)
    lines = [b["issue"], *_links("Blocked by", b["blocked_by"]), *_links("Blocks", b["blocks"])]
    if len(lines) == 1:
        lines.append("No blockers either way.")
    out.emit(b, lambda: "\n".join(lines))


def cmd_comment_add(a: argparse.Namespace, out: Out) -> None:
    author = a.author or os.environ.get("JIN_AUTHOR") or "user"
    c = _store().add_comment(a.issue, _text(a.body) or "", author)
    out.emit(c, lambda: f'Added comment #{c["id"]} to {c["issue"]}')


def cmd_comment_list(a: argparse.Namespace, out: Out) -> None:
    items = _store().list_comments(a.issue)
    out.emit(items, lambda: "\n".join(_comment_lines(items)) if items else "No comments.")


def cmd_comment_delete(a: argparse.Namespace, out: Out) -> None:
    c = _store().delete_comment(a.id)
    out.emit(c, lambda: f'Deleted comment #{c["id"]}')


def cmd_triage_run(a: argparse.Namespace, out: Out) -> int:
    if not a.issue and not a.all:
        raise JinError("Give an issue, or pass --all to verify every issue in triage.")
    s = _store()
    settings = load_settings(_paths()[1])
    if a.issue:
        r = triage_issue(s, settings, a.issue)
        out.emit(r, lambda: _triage_text(r))
        return 0
    result = triage_all(s, settings, a.project)
    lines = [_triage_text(r) for r in result["results"]]
    lines += [f'{f["issue"]}: failed. {f["error"]}' for f in result["failures"]]
    out.emit(result, lambda: "\n".join(lines) or "No issues in triage.")
    return 1 if result["failures"] else 0


def cmd_triage_log(a: argparse.Namespace, out: Out) -> None:
    items = _store().list_decisions(a.issue)
    out.emit(
        items,
        lambda: _table(
            ["ISSUE", "WHEN", "VERDICT", "TASK", "LABEL", "REASON"],
            [[d["issue"], d["created_at"], d["verdict"], d["task_type"], d["assigned_label"], d["reason"]] for d in items],
        ),
    )


def cmd_triage_settings(a: argparse.Namespace, out: Out) -> None:
    path = _paths()[1]
    settings = load_settings(path)
    out.emit(
        {"path": str(path), "exists": path.exists(), "settings": settings},
        lambda: f'{path}{"" if path.exists() else " (missing, using defaults)"}\n{json.dumps(settings, indent=2)}',
    )


# ---------- parser ----------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jin",
        description="Local issue tracker with model-driven triage.",
        epilog="Add --json anywhere to print JSON instead of text.",
    )
    parser.add_argument("--version", action="version", version=f"jin {__version__}")
    groups = parser.add_subparsers(dest="group", metavar="<command>", required=True)

    def group(name: str, help: str) -> Any:
        g = groups.add_parser(name, help=help, description=help)
        return g.add_subparsers(dest="action", metavar="<action>", required=True)

    def leaf(parent: Any, name: str, func: Callable[..., Any], help: str) -> argparse.ArgumentParser:
        p = parent.add_parser(name, help=help, description=help)
        p.set_defaults(func=func)
        return p

    desc = dict(metavar="TEXT", help="description, or - to read stdin")

    leaf(groups, "init", cmd_init, f"Create the database ({JIN_DIR}/jin.db) and {SETTINGS_FILE} in this folder")

    g = group("project", "Create and read projects")
    p = leaf(g, "create", cmd_project_create, "Create a project. The key prefixes its issues, e.g. APP gives APP-1")
    p.add_argument("key")
    p.add_argument("name")
    p.add_argument("-d", "--description", **desc)
    leaf(g, "list", cmd_project_list, "List projects")
    p = leaf(g, "show", cmd_project_show, "Show one project with its issue counts per state")
    p.add_argument("key")
    p = leaf(g, "update", cmd_project_update, "Change a project name or description")
    p.add_argument("key")
    p.add_argument("-n", "--name")
    p.add_argument("-d", "--description", **desc)
    p = leaf(g, "delete", cmd_project_delete, "Delete a project with all its issues and milestones")
    p.add_argument("key")
    p.add_argument("--yes", action="store_true", help="confirm the delete")

    g = group("milestone", "Create and read milestones")
    p = leaf(g, "create", cmd_milestone_create, "Create a milestone in a project")
    p.add_argument("project")
    p.add_argument("name")
    p.add_argument("-d", "--description", **desc)
    p.add_argument("--due", metavar="DATE", help="due date, YYYY-MM-DD")
    p = leaf(g, "list", cmd_milestone_list, "List milestones, for one project or all")
    p.add_argument("project", nargs="?")
    p = leaf(g, "show", cmd_milestone_show, "Show a milestone and its issues")
    p.add_argument("project")
    p.add_argument("name")
    p = leaf(g, "update", cmd_milestone_update, "Change a milestone name, description or due date")
    p.add_argument("project")
    p.add_argument("name")
    p.add_argument("-n", "--name", dest="new_name", metavar="NAME", help="new name")
    p.add_argument("-d", "--description", **desc)
    p.add_argument("--due", metavar="DATE", help="due date, YYYY-MM-DD")
    p.add_argument("--no-due", action="store_true", help="clear the due date")
    p = leaf(g, "delete", cmd_milestone_delete, "Delete a milestone. Its issues stay and lose the milestone")
    p.add_argument("project")
    p.add_argument("name")

    g = group("issue", "Create, change and read issues")
    p = leaf(g, "create", cmd_issue_create, "Create an issue. It starts in triage")
    p.add_argument("project")
    p.add_argument("title")
    p.add_argument("-d", "--description", **desc)
    p.add_argument("-m", "--milestone", metavar="NAME", help="milestone in the same project")
    p.add_argument("-p", "--parent", metavar="ISSUE", help="make this a sub-issue of another issue")
    p.add_argument("-l", "--label", action="append", default=[], metavar="NAME", help="label to attach, repeatable")
    p.add_argument("-s", "--state", help=f"starting state: {STATE_LIST}")
    p = leaf(g, "list", cmd_issue_list, "List issues, with optional filters")
    p.add_argument("-P", "--project", metavar="KEY")
    p.add_argument("-s", "--state", help=STATE_LIST)
    p.add_argument("-l", "--label", metavar="NAME")
    p.add_argument("-m", "--milestone", metavar="NAME")
    p.add_argument("-p", "--parent", metavar="ISSUE", help="only sub-issues of this issue")
    p.add_argument("--blocked", action="store_true", help="only issues with an open blocker")
    p.add_argument("--unblocked", action="store_true", help="only issues with no open blocker")
    p.add_argument("-q", "--search", metavar="TEXT", help="text in the title or description")
    p = leaf(g, "show", cmd_issue_show, "Show one issue with labels, blockers, sub-issues and comments")
    p.add_argument("issue")
    p = leaf(g, "tree", cmd_issue_tree, "Show the sub-issue tree of an issue (APP-1) or a whole project (APP)")
    p.add_argument("target")
    p = leaf(g, "update", cmd_issue_update, "Change an issue title or description")
    p.add_argument("issue")
    p.add_argument("-t", "--title")
    p.add_argument("-d", "--description", **desc)
    p = leaf(g, "move", cmd_issue_move, f"Change an issue state: {STATE_LIST}")
    p.add_argument("issue")
    p.add_argument("state")
    p.add_argument("-f", "--force", action="store_true", help="start work even while an open issue blocks this one")
    p = leaf(g, "set-milestone", cmd_issue_set_milestone, "Set the milestone of an issue, or clear it with --none")
    p.add_argument("issue")
    p.add_argument("milestone", nargs="?")
    p.add_argument("--none", action="store_true", help="clear the milestone")
    p = leaf(g, "set-parent", cmd_issue_set_parent, "Make an issue a sub-issue of another, or detach it with --none")
    p.add_argument("issue")
    p.add_argument("parent", nargs="?")
    p.add_argument("--none", action="store_true", help="detach from the parent")
    p = leaf(g, "delete", cmd_issue_delete, "Delete an issue with its comments. Sub-issues stay and lose the parent")
    p.add_argument("issue")

    g = group("label", "Create labels and attach them to issues")
    p = leaf(g, "create", cmd_label_create, 'Create a label, e.g. "claude:opus 5.5 medium"')
    p.add_argument("name")
    p.add_argument("-d", "--description", metavar="TEXT")
    leaf(g, "list", cmd_label_list, "List labels with how many issues use each")
    p = leaf(g, "delete", cmd_label_delete, "Delete a label and remove it from every issue")
    p.add_argument("name")
    p = leaf(g, "add", cmd_label_add, "Attach a label to an issue")
    p.add_argument("issue")
    p.add_argument("name")
    p.add_argument("-c", "--create", action="store_true", help="create the label if it does not exist")
    p = leaf(g, "remove", cmd_label_remove, "Remove a label from an issue")
    p.add_argument("issue")
    p.add_argument("name")

    g = group("block", "Record that one issue blocks another")
    p = leaf(g, "add", cmd_block_add, "Record that BLOCKER blocks BLOCKED")
    p.add_argument("blocker")
    p.add_argument("blocked")
    p = leaf(g, "remove", cmd_block_remove, "Remove the record that BLOCKER blocks BLOCKED")
    p.add_argument("blocker")
    p.add_argument("blocked")
    p = leaf(g, "list", cmd_block_list, "Show what blocks an issue and what it blocks")
    p.add_argument("issue")

    g = group("comment", "Add and read comments")
    p = leaf(g, "add", cmd_comment_add, "Add a comment. Pass - as the body to read stdin")
    p.add_argument("issue")
    p.add_argument("body")
    p.add_argument("-a", "--author", metavar="NAME", help='who is commenting (default: $JIN_AUTHOR or "user")')
    p = leaf(g, "list", cmd_comment_list, "List the comments on an issue")
    p.add_argument("issue")
    p = leaf(g, "delete", cmd_comment_delete, "Delete a comment by its number")
    p.add_argument("id", type=int)

    g = group("triage", "Verify triage issues with the decision model")
    p = leaf(g, "run", cmd_triage_run, "Verify one triage issue, or all of them with --all")
    p.add_argument("issue", nargs="?")
    p.add_argument("--all", action="store_true", help="verify every issue in triage")
    p.add_argument("-P", "--project", metavar="KEY", help="with --all, only this project")
    p = leaf(g, "log", cmd_triage_log, "Show past decisions, for one issue or all")
    p.add_argument("issue", nargs="?")
    leaf(g, "settings", cmd_triage_settings, f"Show the settings in use and where {SETTINGS_FILE} lives")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    # --json is accepted anywhere on the line, so take it out before argparse sees it.
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    parsed = build_parser().parse_args(args)
    try:
        return parsed.func(parsed, Out(as_json)) or 0
    except JinError as e:
        print(json.dumps({"error": str(e)}) if as_json else f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
