from pathlib import Path

from app.core.config import settings
from app.repositories.session_store import SessionStore
from app.runtime.session_manager import SessionManager

ADMIN_API_KEY_ID = "admin"

store = SessionStore(Path(settings.SQLITE_PATH))
session_manager = SessionManager(store)
