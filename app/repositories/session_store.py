from __future__ import annotations

import asyncio
import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionStore:
    def __init__(self, db_path: Path):
        self._db_path = db_path
        self._init_lock = asyncio.Lock()
        self._initialized = False

    async def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        async with self._init_lock:
            if self._initialized:
                return
            await asyncio.to_thread(self._init_sync)
            self._initialized = True

    def _init_sync(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    id TEXT PRIMARY KEY,
                    api_key TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    policy_json TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    claude_session_id TEXT UNIQUE,
                    api_key_id TEXT NOT NULL,
                    cwd TEXT NOT NULL,
                    title TEXT,
                    created_at TEXT NOT NULL,
                    last_active_at TEXT NOT NULL,
                    options_json TEXT NOT NULL,
                    deleted_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'message',
                    metadata_json TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_api_keys_api_key ON api_keys(api_key)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_api_key_id ON sessions(api_key_id)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_cwd ON sessions(cwd)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_last_active_at ON sessions(last_active_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id)"
            )
            message_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(messages)").fetchall()
            }
            if "kind" not in message_columns:
                conn.execute(
                    "ALTER TABLE messages ADD COLUMN kind TEXT NOT NULL DEFAULT 'message'"
                )
            if "metadata_json" not in message_columns:
                conn.execute("ALTER TABLE messages ADD COLUMN metadata_json TEXT")
            session_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "deleted_at" not in session_columns:
                conn.execute("ALTER TABLE sessions ADD COLUMN deleted_at TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_deleted_at ON sessions(deleted_at)"
            )
            api_key_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(api_keys)").fetchall()
            }
            if "policy_json" not in api_key_columns:
                conn.execute("ALTER TABLE api_keys ADD COLUMN policy_json TEXT")

    async def create_api_key(
        self,
        expires_days: Optional[int] = None,
        expires_at: Optional[str] = None,
        policy: Optional[dict[str, Any]] = None,
    ) -> dict[str, str]:
        await self._ensure_initialized()
        return await asyncio.to_thread(
            self._create_api_key_sync, expires_days, expires_at, policy
        )

    def _create_api_key_sync(
        self,
        expires_days: Optional[int],
        expires_at: Optional[str],
        policy: Optional[dict[str, Any]],
    ) -> dict[str, str]:
        api_key_id = str(uuid.uuid4())
        api_key = secrets.token_urlsafe(32)
        created_at = _utc_now()
        if expires_at:
            expires_at_value = expires_at
        else:
            if expires_days is None:
                raise ValueError("expires_days or expires_at is required")
            expires_at_value = (
                datetime.now(timezone.utc) + timedelta(days=expires_days)
            ).isoformat()
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO api_keys (id, api_key, created_at, expires_at, revoked, policy_json)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (
                    api_key_id,
                    api_key,
                    created_at,
                    expires_at_value,
                    json.dumps(policy) if policy else None,
                ),
            )
        return {
            "id": api_key_id,
            "api_key": api_key,
            "created_at": created_at,
            "expires_at": expires_at_value,
        }

    async def list_api_keys(self) -> list[dict[str, Any]]:
        await self._ensure_initialized()
        return await asyncio.to_thread(self._list_api_keys_sync)

    def _list_api_keys_sync(self) -> list[dict[str, Any]]:
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, api_key, created_at, expires_at, revoked, policy_json
                FROM api_keys
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [
            {
                "id": row[0],
                "api_key": row[1],
                "created_at": row[2],
                "expires_at": row[3],
                "revoked": bool(row[4]),
                "policy": json.loads(row[5]) if row[5] else None,
            }
            for row in rows
        ]

    async def revoke_api_key(self, api_key_id: str) -> None:
        await self._ensure_initialized()
        await asyncio.to_thread(self._revoke_api_key_sync, api_key_id)

    def _revoke_api_key_sync(self, api_key_id: str) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "UPDATE api_keys SET revoked = 1 WHERE id = ?", (api_key_id,)
            )

    async def get_api_key(self, api_key: str) -> Optional[dict[str, Any]]:
        await self._ensure_initialized()
        return await asyncio.to_thread(self._get_api_key_sync, api_key)

    def _get_api_key_sync(self, api_key: str) -> Optional[dict[str, Any]]:
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                """
                SELECT id, api_key, created_at, expires_at, revoked, policy_json
                FROM api_keys
                WHERE api_key = ?
                """,
                (api_key,),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "api_key": row[1],
            "created_at": row[2],
            "expires_at": row[3],
            "revoked": bool(row[4]),
            "policy": json.loads(row[5]) if row[5] else None,
        }

    async def update_api_key_policy(
        self, api_key_id: str, policy: dict[str, Any]
    ) -> None:
        await self._ensure_initialized()
        await asyncio.to_thread(self._update_api_key_policy_sync, api_key_id, policy)

    def _update_api_key_policy_sync(
        self, api_key_id: str, policy: dict[str, Any]
    ) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "UPDATE api_keys SET policy_json = ? WHERE id = ?",
                (json.dumps(policy), api_key_id),
            )

    async def create_session(
        self,
        api_key_id: str,
        cwd: str,
        options: dict[str, Any],
    ) -> str:
        await self._ensure_initialized()
        return await asyncio.to_thread(self._create_session_sync, api_key_id, cwd, options)

    def _create_session_sync(
        self,
        api_key_id: str,
        cwd: str,
        options: dict[str, Any],
    ) -> str:
        session_id = str(uuid.uuid4())
        now = _utc_now()
        options_json = json.dumps(options)
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    id,
                    claude_session_id,
                    api_key_id,
                    cwd,
                    title,
                    created_at,
                    last_active_at,
                    options_json,
                    deleted_at
                )
                VALUES (?, NULL, ?, ?, NULL, ?, ?, ?, NULL)
                """,
                (session_id, api_key_id, cwd, now, now, options_json),
            )
        return session_id

    async def get_session(
        self, session_id: str, include_deleted: bool = False
    ) -> Optional[dict[str, Any]]:
        await self._ensure_initialized()
        return await asyncio.to_thread(self._get_session_sync, session_id, include_deleted)

    def _get_session_sync(
        self, session_id: str, include_deleted: bool
    ) -> Optional[dict[str, Any]]:
        with sqlite3.connect(self._db_path) as conn:
            if include_deleted:
                row = conn.execute(
                    """
                    SELECT id, claude_session_id, api_key_id, cwd, title,
                           created_at, last_active_at, options_json, deleted_at
                    FROM sessions
                    WHERE id = ?
                    """,
                    (session_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT id, claude_session_id, api_key_id, cwd, title,
                           created_at, last_active_at, options_json, deleted_at
                    FROM sessions
                    WHERE id = ? AND deleted_at IS NULL
                    """,
                    (session_id,),
                ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "claude_session_id": row[1],
            "api_key_id": row[2],
            "cwd": row[3],
            "title": row[4],
            "created_at": row[5],
            "last_active_at": row[6],
            "options_json": row[7],
            "deleted_at": row[8],
        }

    async def list_sessions(
        self, api_key_id: Optional[str] = None, include_deleted: bool = False
    ) -> list[dict[str, Any]]:
        await self._ensure_initialized()
        return await asyncio.to_thread(self._list_sessions_sync, api_key_id, include_deleted)

    def _list_sessions_sync(
        self, api_key_id: Optional[str], include_deleted: bool
    ) -> list[dict[str, Any]]:
        with sqlite3.connect(self._db_path) as conn:
            deleted_clause = "" if include_deleted else "AND deleted_at IS NULL"
            if api_key_id:
                rows = conn.execute(
                    """
                    SELECT id, claude_session_id, api_key_id, cwd, title,
                           created_at, last_active_at
                    FROM sessions
                    WHERE api_key_id = ? {deleted_clause}
                    ORDER BY last_active_at DESC
                    """.format(deleted_clause=deleted_clause),
                    (api_key_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, claude_session_id, api_key_id, cwd, title,
                           created_at, last_active_at
                    FROM sessions
                    WHERE 1=1 {deleted_clause}
                    ORDER BY last_active_at DESC
                    """.format(deleted_clause=deleted_clause)
                ).fetchall()
        return [
            {
                "id": row[0],
                "claude_session_id": row[1],
                "api_key_id": row[2],
                "cwd": row[3],
                "title": row[4],
                "created_at": row[5],
                "last_active_at": row[6],
            }
            for row in rows
        ]

    async def update_session_claude_id(
        self, session_id: str, claude_session_id: Optional[str]
    ) -> None:
        await self._ensure_initialized()
        await asyncio.to_thread(
            self._update_session_claude_id_sync, session_id, claude_session_id
        )

    def _update_session_claude_id_sync(
        self, session_id: str, claude_session_id: Optional[str]
    ) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                UPDATE sessions
                SET claude_session_id = ?
                WHERE id = ?
                """,
                (claude_session_id, session_id),
            )

    async def touch_session(self, session_id: str) -> None:
        await self._ensure_initialized()
        await asyncio.to_thread(self._touch_session_sync, session_id)

    def _touch_session_sync(self, session_id: str) -> None:
        now = _utc_now()
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "UPDATE sessions SET last_active_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now, session_id),
            )

    async def set_title_if_empty(self, session_id: str, title: str) -> None:
        if not title:
            return
        await self._ensure_initialized()
        await asyncio.to_thread(self._set_title_if_empty_sync, session_id, title)

    def _set_title_if_empty_sync(self, session_id: str, title: str) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                UPDATE sessions
                SET title = CASE
                    WHEN title IS NULL OR title = '' THEN ?
                    ELSE title
                END
                WHERE id = ?
                """,
                (title, session_id),
            )

    async def update_session_title(self, session_id: str, title: str) -> None:
        await self._ensure_initialized()
        await asyncio.to_thread(self._update_session_title_sync, session_id, title)

    def _update_session_title_sync(self, session_id: str, title: str) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "UPDATE sessions SET title = ? WHERE id = ? AND deleted_at IS NULL",
                (title, session_id),
            )

    async def soft_delete_session(self, session_id: str) -> None:
        await self._ensure_initialized()
        await asyncio.to_thread(self._soft_delete_session_sync, session_id)

    def _soft_delete_session_sync(self, session_id: str) -> None:
        now = _utc_now()
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "UPDATE sessions SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now, session_id),
            )

    async def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        kind: str = "message",
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        if kind == "message" and not content:
            return
        await self._ensure_initialized()
        await asyncio.to_thread(
            self._add_message_sync, session_id, role, content, kind, metadata
        )

    def _add_message_sync(
        self,
        session_id: str,
        role: str,
        content: str,
        kind: str,
        metadata: Optional[dict[str, Any]],
    ) -> None:
        now = _utc_now()
        metadata_json = json.dumps(metadata, default=str) if metadata else None
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO messages (session_id, role, content, kind, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, content, kind, metadata_json, now),
            )

    async def list_messages(self, session_id: str) -> list[dict[str, str]]:
        await self._ensure_initialized()
        return await asyncio.to_thread(self._list_messages_sync, session_id)

    def _list_messages_sync(self, session_id: str) -> list[dict[str, Any]]:
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                """
                SELECT role, content, kind, metadata_json, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY id ASC
                """,
                (session_id,),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for role, content, kind, metadata_json, created_at in rows:
            metadata = None
            if metadata_json:
                try:
                    metadata = json.loads(metadata_json)
                except json.JSONDecodeError:
                    metadata = None
            results.append(
                {
                    "role": role,
                    "content": content,
                    "kind": kind,
                    "metadata": metadata,
                    "created_at": created_at,
                }
            )
        return results

    async def import_history(
        self,
        history_path: Path,
        admin_api_key_id: str,
        default_options: dict[str, Any],
    ) -> int:
        await self._ensure_initialized()
        return await asyncio.to_thread(
            self._import_history_sync, history_path, admin_api_key_id, default_options
        )

    def _import_history_sync(
        self,
        history_path: Path,
        admin_api_key_id: str,
        default_options: dict[str, Any],
    ) -> int:
        if not history_path.exists():
            return 0
        imported = 0
        with sqlite3.connect(self._db_path) as conn:
            with history_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    claude_session_id = data.get("sessionId") or data.get("session_id")
                    project = data.get("project") or ""
                    display = data.get("display") or ""
                    if not claude_session_id:
                        continue

                    existing = conn.execute(
                        "SELECT id FROM sessions WHERE claude_session_id = ?",
                        (claude_session_id,),
                    ).fetchone()
                    if existing:
                        continue

                    timestamp = data.get("timestamp")
                    created_at = _utc_now()
                    if isinstance(timestamp, (int, float)):
                        created_at = datetime.fromtimestamp(
                            timestamp / 1000, tz=timezone.utc
                        ).isoformat()
                    options = dict(default_options)
                    if project:
                        options["cwd"] = project
                    options_json = json.dumps(options)
                    session_id = str(uuid.uuid4())
                    conn.execute(
                        """
                        INSERT INTO sessions (
                            id,
                            claude_session_id,
                            api_key_id,
                            cwd,
                            title,
                            created_at,
                            last_active_at,
                            options_json,
                            deleted_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
                        """,
                        (
                            session_id,
                            claude_session_id,
                            admin_api_key_id,
                            project or options.get("cwd", ""),
                            display[:80],
                            created_at,
                            created_at,
                            options_json,
                        ),
                    )
                    imported += 1
        return imported


__all__ = ["SessionStore"]
