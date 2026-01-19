from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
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

cwd_path = Path(settings.CWD)
if not cwd_path.exists():
    raise ValueError(f"Working directory does not exist: {settings.CWD}")
