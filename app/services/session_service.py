from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.repositories.session_store import SessionStore

_DEFAULT_DISALLOWED_TOOL_RULES = [
    "Read(./.env)",
    "Read(./.env.*)",
    "Read(./secrets/**)",
    "Edit(./.env)",
    "Edit(./secrets/**)",
    "Write(./.env*)",
]


def default_options() -> dict[str, Any]:
    options = build_options_from_policy(default_policy())
    options["cwd"] = str(_workspace_root())
    return options


def default_policy() -> dict[str, Any]:
    return {
        "allowed_tools": ["Skill", "Read", "Glob", "Grep"],
        "permission_mode": "acceptEdits",
        "setting_sources": ["project"],
        "process_display_mode": "status",
        "sandbox": {
            "enabled": True,
            "autoAllowBashIfSandboxed": False,
            "excludedCommands": [],
            "allowUnsandboxedCommands": False,
            "network": {
                "allowUnixSockets": [],
                "allowAllUnixSockets": False,
                "allowLocalBinding": False,
            },
            "ignoreViolations": {
                "file": [],
                "network": [],
            },
            "enableWeakerNestedSandbox": False,
        },
    }


def build_options_from_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    applied = _apply_policy(policy)
    disallowed_tools = _resolve_disallowed_tools(applied["allowed_tools"])
    disallowed_tools = list(
        set(disallowed_tools).union(_DEFAULT_DISALLOWED_TOOL_RULES)
    )
    other: dict[str, Any] = {
        "disallowed_tools": disallowed_tools,
    }
    if applied.get("sandbox") is not None:
        other["sandbox"] = applied["sandbox"]
    return {
        "permission_mode": applied["permission_mode"],
        "allowed_tools": applied["allowed_tools"],
        "setting_sources": applied["setting_sources"],
        "other": other,
    }


def _apply_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    applied = default_policy()
    if not policy:
        return applied
    if "allowed_tools" in policy:
        applied["allowed_tools"] = policy["allowed_tools"] or []
    if "permission_mode" in policy:
        applied["permission_mode"] = policy["permission_mode"]
    if "setting_sources" in policy:
        applied["setting_sources"] = policy["setting_sources"] or []
    if "process_display_mode" in policy:
        applied["process_display_mode"] = policy["process_display_mode"]
    if "sandbox" in policy:
        applied["sandbox"] = policy["sandbox"]
    return applied


def resolve_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    return _apply_policy(policy)


def _resolve_disallowed_tools(allowed_tools: list[str]) -> list[str]:
    default_disallowed = ["Bash", "Edit", "Write"]
    return [tool for tool in default_disallowed if tool not in allowed_tools]


def _workspace_root() -> Path:
    root = Path(settings.WORKSPACE or settings.CWD).expanduser()
    return root.resolve()


def _user_workspace_dir(api_key_id: str) -> Path:
    digest = hashlib.sha256(api_key_id.encode("utf-8")).hexdigest()
    return _workspace_root() / digest


def _ensure_user_workspace(api_key_id: str) -> Path:
    user_dir = _user_workspace_dir(api_key_id)
    (user_dir / ".claude" / "skills").mkdir(parents=True, exist_ok=True)
    return user_dir


async def create_session(
    store: SessionStore, api_key: dict[str, Any]
) -> str:
    policy = deepcopy(api_key.get("policy") or default_policy())
    options = build_options_from_policy(policy)
    cwd = _ensure_user_workspace(api_key["id"])
    options["cwd"] = str(cwd)
    return await store.create_session(api_key["id"], str(cwd), options)
