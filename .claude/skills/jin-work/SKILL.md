---
name: jin-work
description: Pick up an issue from the jin backlog, work on it and close it out. Use when asked to work on the next issue, take a jin issue, find work assigned to a model, or finish and report on an issue.
---

# Working a jin issue

## 1. Find an issue

Take issues from `backlog` that nothing open blocks. Triage has already attached a model label such as `claude:sonnet 5.5 medium`; take the issues labelled for the model you run as, unless the user names an issue.

```bash
jin issue list --state backlog --unblocked --label "claude:sonnet 5.5 medium" --json
jin issue list --state backlog --unblocked --json      # when the user did not restrict by model
```

Do not take issues in `triage`. They have not been verified. See the `jin-triage` skill.

## 2. Read it fully

```bash
jin issue show APP-12 --json
```

Read the description, every comment, `blocked_by`, `sub_issues` and the parent (`jin issue show <parent>`). If the issue has open sub-issues, work those first, one at a time.

## 3. Start

```bash
jin issue move APP-12 in_progress
jin comment add APP-12 "Starting. Plan: ..." -a claude
```

If the move fails because of a blocker, pick another issue or work the blocker. Do not pass `--force` unless the user says so.

## 4. While working

- Found separate work: file it, do not widen the issue. `jin issue create APP "..." -d -`, and link it with `jin block add` or `-p` if it relates.
- Stuck on something only the user can answer: comment the question on the issue, move it back with `jin issue move APP-12 backlog`, and tell the user.
- The issue turns out wrong or unneeded: comment why, then `jin issue move APP-12 cancelled`.

## 5. Finish

Before you mark the issue done, check the work against the description and run the project's tests. Then:

```bash
jin comment add APP-12 - -a claude <<'EOF'
Done. What changed: ...
How it was checked: ...
Left out or follow-ups: APP-15
EOF
jin issue move APP-12 done
```

Closing an issue unblocks whatever it blocked. Check `jin block list APP-12` and tell the user which issues are now free. When every sub-issue of a parent is done, check whether the parent is done as well. Do not close a parent that still has open sub-issues.
