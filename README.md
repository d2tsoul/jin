# jin

A local issue tracking CLI. Issues live in a SQLite file in your repo. A decision model verifies every new issue and picks the model that should do the work.

## Install

Needs Python 3.11 or newer. It uses only the standard library, so there are no dependencies and no build step.

```bash
uv tool install --editable .      # or: pip install -e .
```

This puts `jin` on your PATH. Without installing, run it from this folder with `python3 -m jin`.

## Start

```bash
jin init                                   # creates .jin/jin.db and decission.settings.json
jin project create APP "Mobile App"
jin milestone create APP v1 -d "First release" --due 2027-01-15
jin issue create APP "Add rate limit to login" -d "Max 5 tries a minute per IP." -m v1
export OPENROUTER_API_KEY=...
jin triage run --all
jin issue list
```

Every command takes `--json`. Run `jin <group> --help` for the full list of options.

## Model

| Thing | Notes |
| --- | --- |
| Project | Has a key such as `APP`. Issues are numbered per project: `APP-1`, `APP-2`. |
| Issue | Title, description, state, one project, an optional milestone and an optional parent issue. |
| State | `triage`, `backlog`, `in_progress`, `done`, `cancelled`. Any move is allowed, except that an issue cannot enter `in_progress` while an open issue blocks it (`--force` overrides). |
| Label | Free text you create, e.g. `claude:opus 5.5 medium`, `gemini:neon high`. Shared by all projects. |
| Milestone | Name, description and due date, inside one project. |
| Blocker | `jin block add A B` records that A blocks B. Loops are refused. |
| Sub-issue | An issue with a parent in the same project. Loops are refused. |
| Comment | Author and body on an issue. |
| Decision | One row per triage run: verdict, reason, task type, assigned label, raw model reply. |

## Commands

| Group | Changes | Reads |
| --- | --- | --- |
| `jin project` | `create`, `update`, `delete --yes` | `list`, `show` |
| `jin milestone` | `create`, `update`, `delete` | `list`, `show` |
| `jin issue` | `create`, `update`, `move`, `set-milestone`, `set-parent`, `delete` | `list`, `show`, `tree` |
| `jin label` | `create`, `delete`, `add`, `remove` | `list` |
| `jin block` | `add`, `remove` | `list` |
| `jin comment` | `add`, `delete` | `list` |
| `jin triage` | `run [issue]`, `run --all` | `log`, `settings` |

`jin issue list` filters by `--project`, `--state`, `--label`, `--milestone`, `--parent`, `--blocked`, `--unblocked` and `--search`.

## Triage and the decision model

`jin triage run` sends each triage issue to the decision model through OpenRouter, with the parameters from `decission.settings.json` and the other open issues of the project.

- `accept`: the issue moves to `backlog` and gets the model label for its task type.
- `needs_info`: the issue stays in `triage` with a comment that says what is missing.
- `reject`: the issue stays in `triage`, or moves to `cancelled` if `cancelOnReject` is on.

### decission.settings.json

```json
{
  "enabled": true,
  "model": "d1.3-ultra",
  "baseUrl": "https://openrouter.ai/api/v1",
  "apiKeyEnv": "OPENROUTER_API_KEY",
  "temperature": 0,
  "parameters": ["The title names one concrete outcome.", "..."],
  "cancelOnReject": false,
  "assignModel": true,
  "routing": [
    { "taskType": "backend", "description": "Servers, APIs, databases, infrastructure", "label": "gemini:neon high" },
    { "taskType": "ios", "description": "iOS and Swift app work", "label": "claude:sonnet 5.5 medium" }
  ],
  "defaultLabel": null
}
```

- Set `model` to the decision model's exact OpenRouter slug.
- Set `assignModel` to `false` to verify issues without assigning a model.
- Set `enabled` to `false` to turn the decision model off.
- Edit `parameters` to change what an issue must satisfy, and `routing` to change which model gets which kind of task.

## Environment

| Variable | Use |
| --- | --- |
| `OPENROUTER_API_KEY` | Key for triage. The variable name can be changed with `apiKeyEnv`. |
| `JIN_DB` | Path to the database, instead of the nearest `.jin/jin.db`. |
| `JIN_SETTINGS` | Path to the settings file. |
| `JIN_AUTHOR` | Default comment author. |

## Agent skills

`.claude/skills/` holds three skills for coding agents: `jin` (the commands), `jin-triage` (verifying issues and the settings) and `jin-work` (picking up and closing an issue).

## Develop

```bash
python3 -m unittest discover -s tests     # in-memory database, stubbed decision model
```

Source: `jin/db.py` (schema and migrations), `jin/store.py` (data layer and rules), `jin/settings.py`, `jin/decision.py` (OpenRouter and triage), `jin/cli.py`.
