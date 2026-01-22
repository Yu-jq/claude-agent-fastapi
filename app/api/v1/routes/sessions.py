import logging

from fastapi import APIRouter, HTTPException, Request

from app.core.config import settings
from app.core.dependencies import get_store, require_api_key
from app.core.config import settings
from app.schemas.session import (
    CreateSessionRequest,
    CreateSessionResponse,
    MessageListResponse,
    PolicyResponse,
    SessionListResponse,
    UpdateSessionRequest,
    UpdateSessionResponse,
)
from app.services.session_service import create_session, resolve_policy

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/api/sessions", response_model=CreateSessionResponse)
async def create_session_route(request: Request, _payload: CreateSessionRequest):
    api_key = await require_api_key(request)
    store = get_store()
    try:
        session_id = await create_session(store, api_key)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    logger.info(
        "Session created id=%s api_key_id=%s cwd=%s",
        session_id,
        api_key["id"],
        settings.WORKSPACE or settings.CWD,
    )
    return {"session_id": session_id}


@router.get("/api/sessions", response_model=SessionListResponse)
async def list_sessions(request: Request):
    api_key = await require_api_key(request)
    store = get_store()
    sessions = await store.list_sessions(api_key["id"], include_deleted=False)
    logger.info("Sessions listed api_key_id=%s count=%d", api_key["id"], len(sessions))
    return {"sessions": sessions}


@router.get("/api/policy", response_model=PolicyResponse)
async def get_policy(request: Request):
    api_key = await require_api_key(request)
    policy = resolve_policy(api_key.get("policy"))
    return {"policy": policy}


@router.patch("/api/sessions/{session_id}", response_model=UpdateSessionResponse)
async def update_session(request: Request, session_id: str, payload: UpdateSessionRequest):
    api_key = await require_api_key(request)
    store = get_store()
    session = await store.get_session(session_id)
    if not session or session["api_key_id"] != api_key["id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title required")
    await store.update_session_title(session_id, title)
    logger.info("Session title updated id=%s title=%s", session_id, title)
    return {"session_id": session_id, "title": title}


@router.get("/api/sessions/{session_id}/messages", response_model=MessageListResponse)
async def list_messages(request: Request, session_id: str):
    api_key = await require_api_key(request)
    store = get_store()
    session = await store.get_session(session_id)
    if not session or session["api_key_id"] != api_key["id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    messages = await store.list_messages(session_id)
    logger.info("Messages listed session=%s count=%d", session_id, len(messages))
    return {"messages": messages}


@router.delete("/api/sessions/{session_id}")
async def delete_session(request: Request, session_id: str):
    api_key = await require_api_key(request)
    store = get_store()
    session = await store.get_session(session_id)
    if not session or session["api_key_id"] != api_key["id"]:
        raise HTTPException(status_code=404, detail="Session not found")
    await store.soft_delete_session(session_id)
    logger.info("Session soft deleted id=%s api_key_id=%s", session_id, api_key["id"])
    return {"success": True}
