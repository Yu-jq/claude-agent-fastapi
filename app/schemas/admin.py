from typing import Any, Optional

from pydantic import BaseModel


class ApiKeyPolicy(BaseModel):
    allowed_tools: Optional[list[str]] = None
    permission_mode: Optional[str] = None
    setting_sources: Optional[list[str]] = None
    process_display_mode: Optional[str] = None
    sandbox: Optional[dict[str, Any]] = None


class ApiKeyCreateRequest(BaseModel):
    expires_at: Optional[str] = None
    policy: Optional[ApiKeyPolicy] = None


class ApiKeyUpdateRequest(BaseModel):
    policy: ApiKeyPolicy


class ApiKeyCreateResponse(BaseModel):
    id: str
    api_key: str
    created_at: str
    expires_at: str


class ApiKeyInfo(BaseModel):
    id: str
    api_key: str
    created_at: str
    expires_at: str
    revoked: bool
    policy: Optional[ApiKeyPolicy] = None


class ApiKeyListResponse(BaseModel):
    api_keys: list[ApiKeyInfo]
