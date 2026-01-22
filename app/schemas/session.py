from typing import Any, Optional

from pydantic import BaseModel


class CreateSessionRequest(BaseModel):
    cwd: Optional[str] = None
    permission_mode: Optional[str] = None
    allowed_tools: Optional[list[str]] = None
    setting_sources: Optional[list[str]] = None
    other: Optional[dict[str, Any]] = None


class CreateSessionResponse(BaseModel):
    session_id: str


class UpdateSessionRequest(BaseModel):
    title: str


class UpdateSessionResponse(BaseModel):
    session_id: str
    title: str


class SessionInfo(BaseModel):
    id: str
    title: Optional[str] = None
    cwd: str
    created_at: str
    last_active_at: str


class AdminSessionInfo(SessionInfo):
    api_key_id: str
    claude_session_id: Optional[str] = None


class SessionListResponse(BaseModel):
    sessions: list[SessionInfo]


class AdminSessionListResponse(BaseModel):
    sessions: list[AdminSessionInfo]


class MessageInfo(BaseModel):
    role: str
    content: str
    kind: str = "message"
    metadata: Optional[dict[str, Any]] = None
    created_at: str


class MessageListResponse(BaseModel):
    messages: list[MessageInfo]


class PolicyResponse(BaseModel):
    policy: dict[str, Any]


class InterruptResponse(BaseModel):
    success: bool
    message: Optional[str] = None
