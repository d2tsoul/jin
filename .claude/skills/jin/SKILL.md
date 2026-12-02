---
name: jin
description: Use the jin CLI to create, read and change issues, projects, milestones, labels, blockers, sub-issues and comments in the local issue tracker. Use when asked to file, find, update, move, label, link or comment on an issue, or to report what is in the tracker.
---

# jin: local issue tracker

`jin` stores issues in a SQLite file at `.jin/jin.db`. It finds the file by walking up from the current folder. If a command says no database was found, run `jin init` in the repo root.

Add `--json` to any command when you will read the output yourself. Without it you get text for people. Errors go to stderr with exit code 1, as `{"error": "..."}` under `--json`.

## Rules

- An issue is addressed as `KEY-12`: the project key and a number.
- States: `triage`, `backlog`, `in_progress`, `done`, `cancelled`. New issues start in `triage`.
- An issue cannot enter `in_progress` while an open issue blocks it. Close the blocker first. Use `--force` only when the user says so.
- A label must exist before you attach it. Create it with `jin label create`, or attach with `--create`.
- A sub-issue and a milestone must be in the same project as the issue.
- Pass `-` as a description or comment body to read it from stdin. Use this for long or multi-line text.
- Deleting is permanent. Prefer `jin issue move KEY-12 cancelled` unless the user asks to delete.

## Read

```bash
jin project list
jin project show APP
jin issue list --project APP --state backlog --json
jin issue list --label "gemini:neon high" --unblocked
jin issue list --milestone v1 --search "login"
jin issue show APP-12 --json        # labels, blockers, sub-issues, comments
jin issue tree APP-12               # sub-issue tree; pass APP for the whole project
jin milestone list APP
jin milestone show APP v1
jin label list
jin block list APP-12
jin comment list APP-12
```

## Change

```bash
jin project create APP "Mobile App" -d "What the project is"
jin milestone create APP v1 -d "First public release" --due 2027-01-15
jin milestone update APP v1 --name v1.0 --no-due

jin issue create APP "Add rate limit to login" -d "Max 5 tries a minute per IP." -m v1 -l "backend" -p APP-3
jin issue update APP-12 -t "New title" -d -          # description from stdin
jin issue move APP-12 in_progress
jin issue set-milestone APP-12 v1                     # --none clears it
jin issue set-parent APP-12 APP-3                     # --none detaches it

jin label create "claude:opus 5.5 medium" -d "Hard design work"
jin label add APP-12 "claude:opus 5.5 medium"
jin label remove APP-12 "claude:opus 5.5 medium"

jin block add APP-7 APP-12        # APP-7 blocks APP-12
jin block remove APP-7 APP-12

jin comment add APP-12 "Found the cause: the token is never refreshed." -a claude
```

## Writing a good issue

The decision model checks every triage issue, so write issues that pass:

- The title names one concrete outcome.
- The description lets someone start without asking questions: what is wrong or wanted, where, and how to tell it is done.
- Search first (`jin issue list -P APP -q "..."`) so you do not file a duplicate.
- Split large work into sub-issues with `-p`, and record order with `jin block add`.

Related skills: `jin-triage` to verify triage issues, `jin-work` to pick up and finish an issue.
