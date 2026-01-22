import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request

from app.core.config import settings
from app.core.dependencies import get_store, require_admin
from app.schemas.admin import (
    ApiKeyCreateRequest,
    ApiKeyCreateResponse,
    ApiKeyListResponse,
    ApiKeyUpdateRequest,
)
from app.schemas.session import AdminSessionListResponse, MessageListResponse
from app.services.session_service import default_policy

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/api/admin/sessions", response_model=AdminSessionListResponse)
async def admin_list_sessions(request: Request):
    require_admin(request)
    store = get_store()
    sessions = await store.list_sessions(include_deleted=True)
    logger.info("Admin listed sessions count=%d", len(sessions))
    return {"sessions": sessions}


@router.get("/api/admin/sessions/{session_id}/messages", response_model=MessageListResponse)
async def admin_list_messages(request: Request, session_id: str):
    require_admin(request)
    store = get_store()
    messages = await store.list_messages(session_id)
    logger.info("Admin listed messages session=%s count=%d", session_id, len(messages))
    return {"messages": messages}


@router.post("/api/admin/apikeys", response_model=ApiKeyCreateResponse)
async def admin_create_api_key(
    request: Request, payload: Optional[ApiKeyCreateRequest] = None
):
    require_admin(request)
    store = get_store()
    expires_at = payload.expires_at.strip() if payload and payload.expires_at else ""
    policy = (
        payload.policy.model_dump(exclude_none=True)
        if payload and payload.policy is not None
        else None
    )
    if policy is None:
        policy = default_policy()
    if expires_at:
        normalized = expires_at.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid expires_at format")
        if parsed.tzinfo is None:
            raise HTTPException(status_code=400, detail="expires_at must include timezone")
        if parsed <= datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="expires_at must be in the future")
        created = await store.create_api_key(
            expires_at=parsed.astimezone(timezone.utc).isoformat(),
            policy=policy,
        )
    else:
        created = await store.create_api_key(
            expires_days=settings.API_KEY_EXPIRE_DAYS,
            policy=policy,
        )
    logger.info("Admin created api key id=%s", created["id"])
    return created


@router.get("/api/admin/apikeys", response_model=ApiKeyListResponse)
async def admin_list_api_keys(request: Request):
    require_admin(request)
    store = get_store()
    api_keys = await store.list_api_keys()
    logger.info("Admin listed api keys count=%d", len(api_keys))
    return {"api_keys": api_keys}


@router.patch("/api/admin/apikeys/{api_key_id}")
async def admin_update_api_key_policy(
    request: Request, api_key_id: str, payload: ApiKeyUpdateRequest
):
    require_admin(request)
    store = get_store()
    policy = payload.policy.model_dump(exclude_none=True)
    await store.update_api_key_policy(api_key_id, policy)
    logger.info("Admin updated api key policy id=%s", api_key_id)
    return {"success": True}


@router.post("/api/admin/apikeys/{api_key_id}/revoke")
async def admin_revoke_api_key(request: Request, api_key_id: str):
    require_admin(request)
    store = get_store()
    await store.revoke_api_key(api_key_id)
    logger.info("Admin revoked api key id=%s", api_key_id)
    return {"success": True}
