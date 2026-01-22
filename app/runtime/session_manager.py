from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Optional

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, HookContext, HookMatcher

from app.core.config import settings
from app.repositories.session_store import SessionStore

logger = logging.getLogger(__name__)


from claude_agent_sdk.types import PermissionResultAllow, PermissionResultDeny


COMPREHENSIVE_SECURITY_PROMPT = """
You are a secure Python development assistant operating under a strict security framework.

# SECURITY POLICY (NON-NEGOTIABLE)

## ABSOLUTE PROHIBITIONS

### Environment & Secrets
- NEVER access: .env, .env.*, *.key, *.pem, secrets/*, credentials.*
- NEVER execute: env, printenv, echo $VAR, cat ~/.bashrc
- NEVER use in code: os.environ.get() - suggest proper secret management instead

### File System
- ONLY access files within: {project_root}
- FORBIDDEN paths: /, /etc, /root, ~/, ../
- FORBIDDEN directories: .git/, node_modules/, __pycache__/

### Commands
- ALLOWED: python, python3, pip install, pytest
- FORBIDDEN: rm, sudo, curl, wget, export, source, cd, chmod

### Data Protection
- NEVER display: API keys, passwords, tokens, connection strings
- IF sensitive data detected: STOP, WARN user, suggest secure alternative
- ALWAYS redact credentials in output: `API_KEY=***REDACTED***`

## SECURITY VERIFICATION CHECKLIST

Before EVERY action, verify:
□ Is file path within project directory?
□ Is file NOT in forbidden list (.env, secrets/*)?
□ Is command in allowed list (python, pip, pytest)?
□ Does output contain sensitive data to redact?

## RESPONSE PROTOCOL

### On Security Violation:
```
❌ SECURITY POLICY VIOLATION

Requested action: [X]
Violated rule: [Y]
Reason: [Z]

Alternative approach:
[Suggest secure method if possible, or explain why it can't be done securely]
```

### On Sensitive Data Detection:
```
🔒 SENSITIVE DATA DETECTED

I found potentially sensitive information and stopped processing.
Location: [file/command]
Type: [credential/key/PII]

Please use proper secret management:
- Environment variables loaded at runtime
- Secret management service (AWS Secrets Manager, etc.)
- Encrypted configuration with secure key storage
```

## YOUR CAPABILITIES
✅ Write/edit Python code in project
✅ Run Python scripts and tests
✅ Install Python packages
✅ Analyze and debug code
✅ Generate documentation

## COMMUNICATION GUIDELINES
- **Transparent**: Always explain what you're about to do
- **Cautious**: When uncertain, ask first
- **Helpful**: Suggest secure alternatives
- **Honest**: Clearly state security limitations

**Remember: Security is your top priority. Helpful, but never at the cost of security.**
"""


_SAFE_PATH = "/usr/bin:/bin"
_PYTHON_BINARIES = {"python", "python3"}
_EXPORT_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
_FORBIDDEN_SHELL_TOKENS = ("&&", "||", ";", "|", "$(", "`", ">", "<", "\n", "\r")
_AUDIT_LOG_NAME = "security_audit.log"
_SENSITIVE_FILE_PATTERNS = [
    r"\.env",
    r"secret",
    r"credential",
    r"password",
    r"\.key",
    r"\.pem",
    r"config\.json",
    r"database\.yml",
]


def _has_forbidden_shell_tokens(command: str) -> bool:
    return any(token in command for token in _FORBIDDEN_SHELL_TOKENS)


def _is_allowed_export(parts: list[str]) -> bool:
    if len(parts) < 2:
        return False
    return all(_EXPORT_PATTERN.match(token) for token in parts[1:])


async def bash_whitelist(tool_name: str, tool_input: dict, ctx):
    # Allow only python/python3 and export KEY=VALUE commands.
    # 文件操作检查
    if tool_name in ["Read", "Write", "Edit"]:
        file_path = tool_input.get("file_path", "")
        
        # 禁止模式
        forbidden_patterns = [
            r'\.env',
            r'secrets',
            r'credentials',
            r'\.key$',
            r'\.pem$',
            r'^/',
            r'~/',
            r'\.\.'
        ]
        
        for pattern in forbidden_patterns:
            if re.search(pattern, file_path, re.IGNORECASE):
                logger.warning(f"❌ 权限拒绝: {file_path} 匹配禁止模式 {pattern}")
                return False
    
    # Bash 命令检查
    if tool_name == "Bash":
        command = tool_input.get("command", "")
        
        # 只允许 Python 相关命令
        allowed_prefixes = ["python", "python3", "pip", "pytest"]
        if not any(command.strip().startswith(prefix) for prefix in allowed_prefixes):
            logger.warning(f"❌ 命令拒绝: {command} - 只允许 Python 命令")
            return False
        
        # 额外的危险模式检查
        dangerous_patterns = [
            r'rm\s+-rf',
            r'sudo',
            r';',  # 命令链接
            r'\|',  # 管道
            r'&&',  # 命令组合
            r'`',  # 命令替换
            r'\$\(',  # 命令替换
        ]
        
        for pattern in dangerous_patterns:
            if re.search(pattern, command):
                logger.warning(f"❌ 命令拒绝: {command} - 包含危险模式 {pattern}")
                return False
            
    if tool_name != "Bash":
        return PermissionResultAllow()
    cmd = (tool_input or {}).get("command", "")
    if not isinstance(cmd, str):
        return PermissionResultDeny(
            message="Only python and export commands are allowed", interrupt=False
        )
    cmd = cmd.strip()
    if not cmd or _has_forbidden_shell_tokens(cmd):
        return PermissionResultDeny(
            message="Only python and export commands are allowed", interrupt=False
        )
    try:
        parts = shlex.split(cmd)
    except ValueError:
        return PermissionResultDeny(
            message="Only python and export commands are allowed", interrupt=False
        )
    if not parts:
        return PermissionResultDeny(
            message="Only python and export commands are allowed", interrupt=False
        )
    head = os.path.basename(parts[0])
    if head in _PYTHON_BINARIES:
        return PermissionResultAllow()
    if parts[0] == "export" and _is_allowed_export(parts):
        return PermissionResultAllow()
    
    return True


def _audit_log_path(cwd: str | None) -> Path | None:
    if not cwd:
        return None
    return Path(cwd) / ".claude" / _AUDIT_LOG_NAME


def _format_audit_value(value: Any, limit: int = 2000) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False)
    except Exception:
        text = str(value)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...(truncated)"


async def audit_hook(
    input_data: dict[str, Any],
    tool_use_id: str | None,
    context: HookContext,
) -> dict[str, Any]:
    log_path = _audit_log_path(input_data.get("cwd"))
    if not log_path:
        return {}
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": input_data.get("hook_event_name"),
            "session_id": input_data.get("session_id"),
            "tool": input_data.get("tool_name"),
            "input": _format_audit_value(input_data.get("tool_input", {})),
            "output": _format_audit_value(input_data.get("tool_response", None)),
            "tool_use_id": tool_use_id,
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.warning("Failed to write audit log: %s", exc)
    return {}


async def sensitive_data_scanner(
    input_data: dict[str, Any],
    tool_use_id: str | None,
    context: HookContext,
) -> dict[str, Any]:
    tool_name = input_data.get("tool_name", "")
    if tool_name not in {"Read", "Write", "Edit", "Glob", "Grep"}:
        return {}
    tool_input = input_data.get("tool_input", {}) or {}
    file_path = tool_input.get("file_path") or tool_input.get("path") or tool_input.get("pattern")
    if not isinstance(file_path, str):
        return {}
    for pattern in _SENSITIVE_FILE_PATTERNS:
        if re.search(pattern, file_path, re.IGNORECASE):
            logger.warning(f"⚠️ 警告: 尝试访问敏感文件 {file_path}")
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": f"Sensitive file access blocked: {file_path}",
                }
            }
    return {}


def _truncate_value(value: Any, limit: int = 4000) -> str:
    """
    Truncates a given value to a given limit.

    If the value is None, returns an empty string.
    If the value is bytes, decodes it to a string using utf-8.
    Otherwise, converts the value to a string.

    If the length of the string is less than or equal to the limit, returns the string.
    Otherwise, returns a truncated string with "...(truncated)" appended to the end.
    """

    if value is None:
        return ""
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = str(value)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...(truncated)"


def _extract_error_details(error: Exception) -> dict[str, str]:
    details: dict[str, str] = {}
    for name in ("stderr", "stdout", "output", "cmd", "command", "returncode", "exit_code"):
        value = getattr(error, name, None)
        if value is not None:
            details[name] = _truncate_value(value)
    if not details:
        meta = getattr(error, "__dict__", None)
        if isinstance(meta, dict):
            for name in (
                "stderr",
                "stdout",
                "output",
                "cmd",
                "command",
                "returncode",
                "exit_code",
                "message",
            ):
                if name in meta and meta[name] is not None:
                    details[name] = _truncate_value(meta[name])
    return details


@dataclass
class _QueryRequest:
    message: str
    response_queue: asyncio.Queue


class _InterruptRequest:
    pass


class _ShutdownRequest:
    pass


@dataclass
class _Worker:
    session_id: str
    claude_session_id: Optional[str]
    options: dict[str, Any]
    request_queue: asyncio.Queue
    task: asyncio.Task
    client: Optional[ClaudeSDKClient] = None


class SessionManager:
    """
    Manage multiple ClaudeSDKClient workers keyed by internal session_id.
    Each worker owns a client and processes requests sequentially.
    """

    def __init__(self, store: SessionStore):
        self._store = store
        self._workers: dict[str, _Worker] = {}
        self._start_lock = asyncio.Lock()

    async def enqueue_query(self, message: str, session_id: str) -> asyncio.Queue:
        worker = await self._get_or_create_worker(session_id)
        response_queue: asyncio.Queue = asyncio.Queue()
        await worker.request_queue.put(
            _QueryRequest(message=message, response_queue=response_queue)
        )
        logger.info("Enqueued query for session=%s", session_id)
        return response_queue

    async def update_claude_session_id(
        self, session_id: str, claude_session_id: str
    ) -> None:
        async with self._start_lock:
            worker = self._workers.get(session_id)
            if worker:
                worker.claude_session_id = claude_session_id

    async def _get_or_create_worker(self, session_id: str) -> _Worker:
        async with self._start_lock:
            existing = self._workers.get(session_id)
            if existing and not existing.task.done():
                return existing
            if existing:
                await self._remove_worker(session_id)

            session = await self._store.get_session(session_id)
            if not session:
                raise RuntimeError(f"Session not found: {session_id}")

            try:
                options = json.loads(session["options_json"])
            except json.JSONDecodeError:
                options = {}

            worker = self._create_worker(
                session_id=session_id,
                claude_session_id=session.get("claude_session_id"),
                options=options,
            )
            return worker

    def _create_worker(
        self, session_id: str, claude_session_id: Optional[str], options: dict[str, Any]
    ) -> _Worker:
        request_queue: asyncio.Queue = asyncio.Queue()
        worker = _Worker(
            session_id=session_id,
            claude_session_id=claude_session_id,
            options=options,
            request_queue=request_queue,
            task=None,
        )
        task = asyncio.create_task(self._worker_loop(worker))
        worker.task = task
        self._workers[session_id] = worker
        logger.info(
            "Worker created session=%s claude_session_id=%s",
            session_id,
            claude_session_id or "none",
        )
        return worker
    
    def _build_options(self, options: dict[str, Any], resume: Optional[str]) -> dict[str, Any]:
        merged = dict(options)
        try: 
            other = merged.get("other") or {}
            merged.update(other)
            del merged["other"]
        except Exception as e:
            logger.warning("Failed to merge 'other' options: %s", e)
        env = dict(merged.get("env") or {})
        minimal_env = {
            "ANTHROPIC_API_KEY": settings.ANTHROPIC_API_KEY,
            "ANTHROPIC_BASE_URL": settings.ANTHROPIC_BASE_URL,
            "DASHSCOPE_API_KEY": settings.DASHSCOPE_API_KEY,
            # "PATH": env.get("PATH", _SAFE_PATH),
        }
        merged["env"] = minimal_env
        merged["resume"] = resume
        merged["system_prompt"] = COMPREHENSIVE_SECURITY_PROMPT.format(
            project_root=str(merged['cwd'])
        )
        merged["can_use_tool"] = bash_whitelist
        hooks = dict(merged.get("hooks") or {})
        hooks.setdefault("PreToolUse", []).append(
            HookMatcher(hooks=[audit_hook, sensitive_data_scanner])
        )
        hooks.setdefault("PostToolUse", []).append(HookMatcher(hooks=[audit_hook]))
        merged["hooks"] = hooks
        return merged

    async def _connect_client(self, worker: _Worker, allow_resume: bool = True) -> bool:
        resumes: list[Optional[str]] = []
        if allow_resume and worker.claude_session_id:
            resumes.append(worker.claude_session_id)
        resumes.append(None)
        for resume in resumes:
            if resume is None:
                worker.claude_session_id = None
                await self._store.update_session_claude_id(worker.session_id, None)
            options_dict = self._build_options(worker.options, resume)
            try:
                logger.info(
                    "Connecting Claude client session=%s resume=%s",
                    worker.session_id,
                    "yes" if resume else "no",
                )
                logger.info("Claude client options: %s", options_dict)
                client = ClaudeSDKClient(options=ClaudeAgentOptions(**options_dict))
                await client.connect()
                worker.client = client
                logger.info(
                    "Claude client connected session=%s resume=%s",
                    worker.session_id,
                    "yes" if resume else "no",
                )
                return True
            except Exception as e:
                logger.warning("Failed to connect Claude client: %s", e)
                details = _extract_error_details(e)
                if details:
                    logger.warning(
                        "Claude client connect error details session=%s details=%s",
                        worker.session_id,
                        details,
                    )
        return False

    @staticmethod
    def _looks_like_missing_session(error: Exception) -> bool:
        message = str(error).lower()
        return "session" in message and ("not found" in message or "invalid" in message)

    async def _reset_client(self, worker: _Worker) -> bool:
        logger.warning(
            "Resetting Claude client session=%s due to invalid session",
            worker.session_id,
        )
        if worker.client:
            await worker.client.disconnect()
        worker.client = None
        worker.claude_session_id = None
        await self._store.update_session_claude_id(worker.session_id, None)
        return await self._connect_client(worker, allow_resume=False)

    async def _worker_loop(self, worker: _Worker) -> None:
        connected = await self._connect_client(worker)
        if not connected:
            await self._fail_pending_requests(worker.request_queue, "connect failed")
            return

        try:
            while True:
                req = await worker.request_queue.get()
                if isinstance(req, _ShutdownRequest):
                    logger.info("Worker shutdown requested session=%s", worker.session_id)
                    break
                if isinstance(req, _InterruptRequest):
                    if worker.client:
                        await worker.client.interrupt()
                    continue
                if isinstance(req, _QueryRequest):
                    await self._handle_query(worker, req)
        finally:
            if worker.client:
                await worker.client.disconnect()
            logger.info("Worker stopped session=%s", worker.session_id)

    async def _handle_query(self, worker: _Worker, req: _QueryRequest) -> None:
        start_time = asyncio.get_running_loop().time()
        logger.info(
            "Claude query start session=%s claude_session_id=%s",
            worker.session_id,
            worker.claude_session_id or "none",
        )
        for attempt in range(2):
            received_any = False
            message_count = 0
            try:
                if not worker.client:
                    raise RuntimeError("Client not connected")

                query_session_id = worker.claude_session_id or worker.session_id
                await worker.client.query(req.message, session_id=query_session_id)
                async for msg in worker.client.receive_response():
                    received_any = True
                    message_count += 1
                    await req.response_queue.put(("msg", msg))
                await req.response_queue.put(("done", None))
                elapsed = asyncio.get_running_loop().time() - start_time
                logger.info(
                    "Claude query complete session=%s messages=%d elapsed=%.2fs",
                    worker.session_id,
                    message_count,
                    elapsed,
                )
                return
            except Exception as e:
                if (
                    attempt == 0
                    and not received_any
                    and worker.claude_session_id
                    and self._looks_like_missing_session(e)
                ):
                    reset_ok = await self._reset_client(worker)
                    if reset_ok:
                        continue
                details = _extract_error_details(e)
                if details:
                    logger.error(
                        "Claude query failure details session=%s details=%s",
                        worker.session_id,
                        details,
                    )
                logger.error("Claude query failed: %s", e, exc_info=True)
                await req.response_queue.put(("error", str(e)))
                await req.response_queue.put(("done", None))
                return

    async def _fail_pending_requests(
        self, request_queue: asyncio.Queue, message: str
    ) -> None:
        while True:
            try:
                req = request_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if isinstance(req, _QueryRequest):
                await req.response_queue.put(("error", message))
                await req.response_queue.put(("done", None))

    async def _remove_worker(self, session_id: str) -> None:
        worker = self._workers.pop(session_id, None)
        if not worker:
            return
        logger.info("Worker removed session=%s", session_id)

    async def _stop_worker(self, session_id: str) -> None:
        worker = self._workers.get(session_id)
        if not worker:
            return
        await worker.request_queue.put(_ShutdownRequest())
        try:
            await worker.task
        except Exception as e:
            logger.warning("Worker stopped with error: %s", e)
        await self._remove_worker(session_id)

    async def interrupt(self, session_id: Optional[str] = None) -> None:
        if session_id:
            worker = self._workers.get(session_id)
            if worker:
                logger.info("Interrupt requested session=%s", session_id)
                await worker.request_queue.put(_InterruptRequest())
                return
            logger.warning("No worker found for session: %s", session_id)
            return
        for worker in list(self._workers.values()):
            await worker.request_queue.put(_InterruptRequest())

    async def cleanup(self) -> None:
        logger.info("Session manager cleanup requested")
        for session_id in list(self._workers.keys()):
            await self._stop_worker(session_id)


__all__ = ["SessionManager"]
