---
name: jin-triage
description: Run and manage jin triage, where the decision model verifies issues in triage against the parameters in decission.settings.json and assigns a model label. Use when asked to triage issues, explain a triage verdict, fix an issue the decision model sent back, or change the triage parameters or model routing.
---

# jin triage

Every new issue starts in `triage`. The decision model reads the issue through OpenRouter and returns a verdict:

| Verdict | What jin does |
| --- | --- |
| `accept` | Moves the issue to `backlog`. With `assignModel` on, attaches the routed model label. |
| `needs_info` | Leaves the issue in `triage` and comments what is missing. |
| `reject` | Leaves it in `triage`, or moves it to `cancelled` when `cancelOnReject` is on. |

Each run adds a comment by `decision-model` and a row in the decision log.

## Commands

```bash
jin triage run APP-12           # verify one issue
jin triage run --all            # verify every issue in triage
jin triage run --all -P APP     # only one project
jin triage log APP-12 --json    # past verdicts, with the raw model reply
jin triage settings             # settings in use and the file path
```

Triage needs the OpenRouter key in the environment variable named by `apiKeyEnv` (default `OPENROUTER_API_KEY`). If it is missing, tell the user. Do not move issues to backlog by hand to get around it unless the user asks.

`jin triage run --all` exits with code 1 when any issue failed. The rest are still processed.

## When an issue comes back as needs_info

1. Read the reason: `jin issue show APP-12` and look at the last `decision-model` comment.
2. Fix the issue with `jin issue update APP-12 -d -`, or split it into sub-issues.
3. If you cannot supply what is missing, ask the user. Do not invent requirements.
4. Run `jin triage run APP-12` again.

## Settings: decission.settings.json

The file sits next to the `.jin` folder. Missing keys fall back to defaults.

| Key | Meaning |
| --- | --- |
| `enabled` | `false` turns the decision model off. `jin triage run` then refuses to run. |
| `model` | OpenRouter slug of the decision model. |
| `parameters` | The checks every issue must pass, one sentence each. |
| `assignModel` | `false` stops the model label from being assigned. Issues are still verified. |
| `routing` | Maps a task type to a label, e.g. `backend` to `gemini:neon high`. `description` tells the decision model when the type applies. |
| `defaultLabel` | Label for accepted issues that match no rule. `null` assigns none. |
| `cancelOnReject` | `true` moves rejected issues to `cancelled`. |
| `baseUrl`, `apiKeyEnv`, `temperature` | OpenRouter connection details. |

On accept, jin removes any other routing label from the issue before it adds the new one, so an issue carries one model label. Labels outside `routing` are kept. Missing labels are created.

Change settings only when the user asks. After a change, run `jin triage settings` to confirm the file still loads.
