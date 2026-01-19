from typing import Optional

from pydantic import BaseModel


class ApiKeyCreateRequest(BaseModel):
    expires_at: Optional[str] = None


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


class ApiKeyListResponse(BaseModel):
    api_keys: list[ApiKeyInfo]
