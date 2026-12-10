"""Application settings read from environment variables (.env file).

Only things that must stay out of the database live here: secrets, paths
and model server addresses. Everything a user may change at runtime
(Allteq IDs, payer rules, templates, cut-off time ...) is stored in the
database and edited on the Settings page.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Very small .env reader so we do not need an extra dependency.

    Lines look like KEY=value. Existing environment variables win.
    """
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    value = os.environ.get(name)
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


@dataclass
class Config:
    app_name: str = "OrderBridge"
    base_dir: Path = Path(__file__).resolve().parent.parent
    data_dir: Path = Path("data")
    secret_key: str = ""
    default_language: str = "fi"
    timezone: str = "Europe/Helsinki"
    https_only_cookies: bool = False
    max_upload_mb: int = 20
    workers: int = 2

    admin_username: str = ""
    admin_password: str = ""
    initial_settings_file: str = ""

    # LLM providers
    llm_provider: str = "off"  # off | openrouter | local
    llm_timeout: int = 120
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = ""
    openrouter_deny_data_collection: bool = True
    local_llm_base_url: str = "http://localhost:11434/v1"
    local_llm_api_key: str = "local"
    local_llm_model: str = ""

    extra: dict = field(default_factory=dict)

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def db_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'orderbridge.db').as_posix()}"


def load_config() -> Config:
    base_dir = Path(__file__).resolve().parent.parent
    _load_dotenv(base_dir / ".env")

    data_dir = Path(os.environ.get("DATA_DIR", str(base_dir / "data")))
    if not data_dir.is_absolute():
        data_dir = (base_dir / data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    secret = os.environ.get("SECRET_KEY", "")
    if not secret:
        # Keep a generated key on disk so sessions survive restarts.
        key_file = data_dir / ".secret_key"
        if key_file.is_file():
            secret = key_file.read_text().strip()
        else:
            secret = secrets.token_urlsafe(48)
            key_file.write_text(secret)

    cfg = Config(
        app_name=os.environ.get("APP_NAME", "OrderBridge"),
        base_dir=base_dir,
        data_dir=data_dir,
        secret_key=secret,
        default_language=os.environ.get("DEFAULT_LANGUAGE", "fi"),
        timezone=os.environ.get("TIMEZONE", "Europe/Helsinki"),
        https_only_cookies=_bool("HTTPS_ONLY_COOKIES", False),
        max_upload_mb=_int("MAX_UPLOAD_MB", 20),
        workers=_int("WORKERS", 2),
        admin_username=os.environ.get("ADMIN_USERNAME", ""),
        admin_password=os.environ.get("ADMIN_PASSWORD", ""),
        initial_settings_file=os.environ.get("INITIAL_SETTINGS_FILE", ""),
        llm_provider=os.environ.get("LLM_PROVIDER", "off").strip().lower(),
        llm_timeout=_int("LLM_TIMEOUT", 120),
        openrouter_api_key=os.environ.get("OPENROUTER_API_KEY", ""),
        openrouter_base_url=os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        openrouter_model=os.environ.get("OPENROUTER_MODEL", ""),
        openrouter_deny_data_collection=_bool("OPENROUTER_DENY_DATA_COLLECTION", True),
        local_llm_base_url=os.environ.get("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1"),
        local_llm_api_key=os.environ.get("LOCAL_LLM_API_KEY", "local"),
        local_llm_model=os.environ.get("LOCAL_LLM_MODEL", ""),
    )
    cfg.files_dir.mkdir(parents=True, exist_ok=True)
    return cfg


config = load_config()
