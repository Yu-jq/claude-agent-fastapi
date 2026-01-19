from pathlib import Path
from typing import Any

from app.core.config import settings
from app.repositories.session_store import SessionStore


def default_options() -> dict[str, Any]:
    return {
        "cwd": settings.CWD,
        "permission_mode": settings.PERMISSION_MODE,
        "allowed_tools": ["Skill", "Read", "Write", "Bash"],
        "setting_sources": ["user", "project"],
    }


def fixed_options(cwd: str | None = None) -> dict[str, Any]:
    """
    Build options using only server-defined defaults plus an optional cwd override.

    - cwd: if provided and non-empty, overrides the default cwd after existence check.
    - other fields: always taken from server defaults; payload-provided values are ignored.
    """
    options = default_options()
    requested_cwd = (cwd or "").strip()
    if requested_cwd:
        options["cwd"] = requested_cwd
    cwd_path = Path(options["cwd"]).expanduser()
    if not cwd_path.exists():
        raise ValueError(f"Working directory does not exist: {options['cwd']}")
    options["cwd"] = str(cwd_path)
    options["allowed_tools"] = ["Skill", "Read", "Glob", "Grep"]
    options["permission_mode"] = "acceptEdits"
    options["setting_sources"] = ["project"]
    options["other"] ={
        "disallowed_tools": ["Bash", "Edit", "Write"],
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
        }
    }
    
    return options


def build_options(payload: dict[str, Any]) -> dict[str, Any]:
    options = default_options()
    requested_cwd = (payload.get("cwd") or "").strip()
    if requested_cwd:
        options["cwd"] = requested_cwd
    if payload.get("permission_mode"):
        options["permission_mode"] = payload["permission_mode"]
    if payload.get("allowed_tools"):
        options["allowed_tools"] = payload["allowed_tools"]
    if payload.get("setting_sources"):
        options["setting_sources"] = payload["setting_sources"]
    if payload.get("other"):
        options.update(payload["other"])

    cwd_path = Path(options["cwd"]).expanduser()
    if not cwd_path.exists():
        raise ValueError(f"Working directory does not exist: {options['cwd']}")
    options["cwd"] = str(cwd_path)

    options = fixed_options(requested_cwd)
    return options


async def create_session(
    store: SessionStore, api_key_id: str, payload: dict[str, Any]
) -> str:
    options = build_options(payload)
    cwd = options.get("cwd") or settings.CWD
    return await store.create_session(api_key_id, cwd, options)
