from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    WORKSPACE: str = ""
    CWD: str = ""
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DEBUG: bool = True
    PERMISSION_MODE: str = "acceptEdits"
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_BASE_URL: str = ""
    ADMIN_KEY: str = ""
    API_KEY_EXPIRE_DAYS: int = 30
    SQLITE_PATH: str = "data/app.db"
    DASHSCOPE_API_KEY: str = ""

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()

workspace_root = Path(settings.WORKSPACE or settings.CWD)
if not workspace_root.exists():
    raise ValueError(f"Workspace directory does not exist: {workspace_root}")
