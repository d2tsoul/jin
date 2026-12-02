from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .store import JinError

SETTINGS_FILE = "decission.settings.json"

Settings = dict[str, Any]

DEFAULT_SETTINGS: Settings = {
    # False turns the decision model off entirely.
    "enabled": True,
    # OpenRouter slug of the decision model.
    "model": "d1.3-ultra",
    "baseUrl": "https://openrouter.ai/api/v1",
    # Name of the environment variable that holds the OpenRouter key.
    "apiKeyEnv": "OPENROUTER_API_KEY",
    "temperature": 0,
    # Checks every triage issue must pass.
    "parameters": [
        "The title names one concrete outcome.",
        "The description gives enough detail to start work without asking questions.",
        "The issue is not a duplicate of another open issue in the project.",
        "The issue is small enough for one piece of work, or it is split into sub-issues.",
    ],
    # True moves rejected issues to cancelled instead of leaving them in triage.
    "cancelOnReject": False,
    # False stops the decision model from picking a model for the task.
    "assignModel": True,
    "routing": [
        {"taskType": "backend", "description": "Servers, APIs, databases, infrastructure", "label": "gemini:neon high"},
        {"taskType": "ios", "description": "iOS and Swift app work", "label": "claude:sonnet 5.5 medium"},
        {"taskType": "frontend", "description": "Web UI and styling", "label": "claude:sonnet 5.5 medium"},
        {
            "taskType": "architecture",
            "description": "Design, hard debugging, cross-cutting refactors",
            "label": "claude:opus 5.5 medium",
        },
    ],
    # Label for accepted issues that match no routing rule. None assigns nothing.
    "defaultLabel": None,
}


def default_settings() -> Settings:
    return copy.deepcopy(DEFAULT_SETTINGS)


def load_settings(path: Path) -> Settings:
    if not path.exists():
        return default_settings()
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise JinError(f"{path} is not valid JSON: {e}") from None
    return validate_settings(parsed, str(path))


def write_default_settings(path: Path) -> bool:
    if path.exists():
        return False
    path.write_text(json.dumps(DEFAULT_SETTINGS, indent=2) + "\n", encoding="utf-8")
    return True


def validate_settings(data: Any, source: str = SETTINGS_FILE) -> Settings:
    if not isinstance(data, dict):
        raise JinError(f"{source} must hold a JSON object.")
    s = {**default_settings(), **data}

    def fail(message: str) -> None:
        raise JinError(f"{source}: {message}")

    for key in ("enabled", "cancelOnReject", "assignModel"):
        if not isinstance(s[key], bool):
            fail(f'"{key}" must be true or false.')
    for key in ("model", "baseUrl", "apiKeyEnv"):
        if not isinstance(s[key], str) or not s[key]:
            fail(f'"{key}" must be a non-empty string.')
    if isinstance(s["temperature"], bool) or not isinstance(s["temperature"], (int, float)):
        fail('"temperature" must be a number.')
    if not isinstance(s["parameters"], list) or not all(isinstance(p, str) for p in s["parameters"]):
        fail('"parameters" must be a list of strings.')
    if s["defaultLabel"] is not None and not isinstance(s["defaultLabel"], str):
        fail('"defaultLabel" must be a string or null.')
    if not isinstance(s["routing"], list):
        fail('"routing" must be a list.')
    seen: set[str] = set()
    for rule in s["routing"]:
        if (
            not isinstance(rule, dict)
            or not isinstance(rule.get("taskType"), str)
            or not rule["taskType"]
            or not isinstance(rule.get("label"), str)
            or not rule["label"]
        ):
            fail('each routing rule needs a "taskType" and a "label".')
        task_type = rule["taskType"].lower()
        if task_type in seen:
            fail(f'routing has "{rule["taskType"]}" twice.')
        seen.add(task_type)
        if not isinstance(rule.get("description"), str):
            rule["description"] = ""
    return s
