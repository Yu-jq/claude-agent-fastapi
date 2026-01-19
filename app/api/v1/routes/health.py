from fastapi import APIRouter

from app.core.config import settings

router = APIRouter()


@router.get("/api/health")
async def health():
    return {"status": "ok", "cwd": settings.CWD}
