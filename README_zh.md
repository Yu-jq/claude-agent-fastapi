# Claude Agent 后端

FastAPI 后端封装 Claude Agent SDK，对外提供 OpenAI 风格的流式
聊天接口。它管理长会话 Claude session，持久化到 SQLite，并提供
管理员的 API Key 与会话管理能力。


**[English](./README.md) | 中文**


## 亮点

- 流式聊天接口（`/v1/chat/completions`），SSE 逐步输出。
- 会话创建与复用，每个会话对应一个 Claude client。
- SQLite 持久化：API Key、会话、消息、工具/状态事件。
- Result/Thinking 事件落库，可回放到前端。
- 管理员接口使用 `X-Admin-Key` 保护。
- 会话删除为软删除（`deleted_at`）。
- 启动时导入 `~/.claude/history.jsonl` 历史会话。
- 日志按天写入 `backend/logs/app_YYYYMMDD.log`。

## 架构

详见 `docs/ARCHITECTURE.md`，包含完整架构与数据流说明。

## 快速开始

1) 创建 `.env`（从 `.env.example` 拷贝）并填写必要配置。

2) 启动后端：

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

3) 健康检查：

```bash
curl http://localhost:8000/api/health
```

Windows 用户请参考 `backend/WINDOWS_SETUP.md`。

## 配置

环境变量（见 `backend/app/core/config.py`）：

- `CWD`（必填）：默认工作目录。
- `HOST`（默认 `0.0.0.0`）
- `PORT`（默认 `8000`）
- `DEBUG`（默认 `true`，为 `false` 时关闭 docs/openapi）
- `PERMISSION_MODE`（默认 `acceptEdits`）
- `ANTHROPIC_API_KEY`（Claude SDK 必填）
- `ANTHROPIC_BASE_URL`（默认 `https://open.bigmodel.cn/api/anthropic`）
- `ADMIN_KEY`（默认 `change-me`）
- `API_KEY_EXPIRE_DAYS`（默认 `30`）
- `SQLITE_PATH`（默认 `data/app.db`）

## 核心接口

认证：
- 用户 API：`Authorization: Bearer <api_key>`
- 管理员 API：`X-Admin-Key: <admin_key>`
- `ADMIN_KEY` 也可以作为普通用户 API Key 使用。

会话管理：
- `POST /api/sessions` 创建会话
- `GET /api/sessions` 获取会话列表（不含软删除）
- `PATCH /api/sessions/{session_id}` 修改标题
- `DELETE /api/sessions/{session_id}` 软删除
- `GET /api/sessions/{session_id}/messages` 获取消息

聊天（SSE）：
- `POST /v1/chat/completions`
  - 需要 `X-Session-Id`
  - 无论是否请求流式，后端都按流式返回

中断：
- `POST /api/interrupt`（需要 `X-Session-Id`）

管理员：
- `GET /api/admin/sessions`
- `GET /api/admin/sessions/{session_id}/messages`
- `GET /api/admin/apikeys`
- `POST /api/admin/apikeys`
- `POST /api/admin/apikeys/{api_key_id}/revoke`

## SSE 事件类型

流式返回包含 OpenAI 风格 `data:` chunk 与自定义事件：

- `data: {...}`（OpenAI chat completion delta）
- `event: status` + `{"state":"thinking_start|thinking_end|cancelled|error"}`
- `event: tool_use` + `{"tool","input","tool_use_id"}`
- `event: tool_result` + `{"tool_use_id","output"}`
- `event: result` + `{"content": "<final text>"}`

## 数据模型（SQLite）

表结构：
- `api_keys`：API Key、过期时间、撤销状态
- `sessions`：会话元数据、配置、`deleted_at`
- `messages`：用户/助手消息与工具/状态事件

消息类型：
- `message`、`status`、`tool_use`、`tool_result`、`thinking`、`result`

## 备注

- 会话配置创建后不可修改。
- 软删除会话对用户不可见，但管理员可见。
- 历史导入仅读取 `~/.claude/history.jsonl`（只导入会话元数据）。
