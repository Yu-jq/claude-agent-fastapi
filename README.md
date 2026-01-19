# Claude Agent Backend

FastAPI backend that wraps the Claude Agent SDK and exposes an OpenAI-style
streaming chat API. It manages long-lived Claude sessions, persists data to
SQLite, and provides admin tools for API key and session management.


**English | [中文](./README_zh.md)**


## Highlights

- Streaming chat endpoint (`/v1/chat/completions`) with SSE deltas.
- Session creation and reuse with per-session Claude clients.
- SQLite persistence for API keys, sessions, messages, and tool/status events.
- Result/thinking SSE events stored for replay in the UI.
- Admin endpoints secured by `X-Admin-Key`.
- Soft-delete for sessions (`deleted_at`) instead of hard delete.
- History import from `~/.claude/history.jsonl` at startup.
- Daily log files under `backend/logs/app_YYYYMMDD.log`.

## Architecture

See `docs/ARCHITECTURE.md` for a detailed architecture and data-flow walk-through.

## Quick Start

1) Create `.env` (copy from `.env.example`) and set required values.

2) Run the backend:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

3) Check health:

```bash
curl http://localhost:8000/api/health
```

Windows users: see `backend/WINDOWS_SETUP.md`.

## Configuration

Env vars (from `backend/app/core/config.py`):

- `CWD` (required): default working directory for agent options.
- `HOST` (default `0.0.0.0`)
- `PORT` (default `8000`)
- `DEBUG` (default `true`, disables docs/openapi when `false`)
- `PERMISSION_MODE` (default `acceptEdits`)
- `ANTHROPIC_API_KEY` (required for Claude SDK)
- `ANTHROPIC_BASE_URL` (default `https://open.bigmodel.cn/api/anthropic`)
- `ADMIN_KEY` (default `change-me`)
- `API_KEY_EXPIRE_DAYS` (default `30`)
- `SQLITE_PATH` (default `data/app.db`)

## Core APIs

Authentication:
- User API: `Authorization: Bearer <api_key>`
- Admin API: `X-Admin-Key: <admin_key>`
- `ADMIN_KEY` can also be used as a normal user API key.

Session management:
- `POST /api/sessions` create session
- `GET /api/sessions` list sessions (excludes soft-deleted)
- `PATCH /api/sessions/{session_id}` update title
- `DELETE /api/sessions/{session_id}` soft delete
- `GET /api/sessions/{session_id}/messages` list messages

Chat (SSE):
- `POST /v1/chat/completions`
  - Requires `X-Session-Id`
  - Always streams (even if client does not request streaming)

Interrupt:
- `POST /api/interrupt` (requires `X-Session-Id`)

Admin:
- `GET /api/admin/sessions`
- `GET /api/admin/sessions/{session_id}/messages`
- `GET /api/admin/apikeys`
- `POST /api/admin/apikeys`
- `POST /api/admin/apikeys/{api_key_id}/revoke`

## SSE Event Types

The stream includes OpenAI-style `data:` chunks plus custom events:

- `data: {...}` (OpenAI chat completion delta)
- `event: status` with `{"state":"thinking_start|thinking_end|cancelled|error"}`
- `event: tool_use` with `{"tool","input","tool_use_id"}`
- `event: tool_result` with `{"tool_use_id","output"}`
- `event: result` with `{"content": "<final text>"}`

## Data Model (SQLite)

Tables:
- `api_keys`: API keys, expiry, revoke status
- `sessions`: session metadata, options, `deleted_at`
- `messages`: user/assistant messages and tool/status events

Message kinds:
- `message`, `status`, `tool_use`, `tool_result`, `thinking`, `result`

## Notes

- Session options are immutable after creation.
- Deleted sessions are filtered from user lists, but visible to admins.
- History import only uses `~/.claude/history.jsonl` (session metadata only).
