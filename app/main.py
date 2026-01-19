import asyncio
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.routes import admin, chat, health, sessions
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.state import ADMIN_API_KEY_ID, session_manager, store
from app.services.session_service import default_options

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = configure_logging(Path(__file__).resolve().parents[1] / "logs")


def create_app() -> FastAPI:
    docs_url = "/docs" if settings.DEBUG else None
    redoc_url = "/redoc" if settings.DEBUG else None
    openapi_url = "/openapi.json" if settings.DEBUG else None
    app = FastAPI(
        title="Claude Agent Backend",
        description="Claude Code Web Interface Backend",
        version="1.0.0",
        debug=settings.DEBUG,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(sessions.router)
    app.include_router(chat.router)
    app.include_router(admin.router)

    @app.on_event("startup")
    async def startup() -> None:
        logger.info("Startup initializing session store")
        history_path = Path.home() / ".claude" / "history.jsonl"
        if history_path.exists():
            logger.info("Using user history.jsonl at %s", history_path)
        imported = await store.import_history(
            history_path, ADMIN_API_KEY_ID, default_options()
        )
        if imported:
            logger.info("Imported %d sessions from history.jsonl", imported)

    @app.on_event("shutdown")
    async def shutdown() -> None:
        logger.info("Shutdown requested")
        await session_manager.cleanup()

    return app


app = create_app()
