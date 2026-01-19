from datetime import datetime, timezone
import logging
from typing import Any, Optional

from fastapi import HTTPException, Request

from app.core.config import settings
from app.core.state import ADMIN_API_KEY_ID, session_manager, store

logger = logging.getLogger(__name__)

def get_store():
    return store


def get_session_manager():
    return session_manager


def parse_bearer_token(request: Request) -> Optional[str]:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    return auth.split(" ", 1)[1].strip()


async def require_api_key(request: Request) -> dict[str, Any]:
    token = parse_bearer_token(request)
    if not token:
        logger.warning("Missing API key")
        raise HTTPException(status_code=401, detail="Missing API key")
    if token == settings.ADMIN_KEY:
        return {
            "id": ADMIN_API_KEY_ID,
            "api_key": token,
            "created_at": "",
            "expires_at": "",
            "revoked": False,
        }
    record = await store.get_api_key(token)
    if not record:
        logger.warning("Invalid API key")
        raise HTTPException(status_code=401, detail="Invalid API key")
    if record["revoked"]:
        logger.warning("Revoked API key id=%s", record["id"])
        raise HTTPException(status_code=401, detail="API key revoked")
    try:
        expires_at = datetime.fromisoformat(record["expires_at"])
    except ValueError:
        logger.warning("Invalid API key expiry id=%s", record["id"])
        raise HTTPException(status_code=401, detail="API key expired")
    if expires_at <= datetime.now(timezone.utc):
        logger.warning("Expired API key id=%s", record["id"])
        raise HTTPException(status_code=401, detail="API key expired")
    return record


def require_admin(request: Request) -> None:
    admin_key = request.headers.get("X-Admin-Key")
    if not admin_key or admin_key != settings.ADMIN_KEY:
        logger.warning("Unauthorized admin access attempt")
        raise HTTPException(status_code=401, detail="Unauthorized")


def get_session_id(request: Request) -> str:
    session_id = request.headers.get("X-Session-Id")
    if not session_id:
        raise HTTPException(status_code=400, detail="Missing X-Session-Id")
    return session_id
