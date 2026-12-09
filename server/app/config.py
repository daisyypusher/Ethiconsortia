from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# server/.env, no matter which folder you run the command from
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    database_url: str
    cors_origins: str = "http://localhost:5173"   # comma-separated
    session_days: int = 30                         # sliding, like a Discord login
    demo_school_database_url: str = ""

    mail_script_url: str = ""
    mail_script_token: str = ""
    mail_from_name: str = "Ethiconsortia"
    app_url: str = "http://localhost:8000"
    reset_minutes: int = 30
    cookie_secure: bool = True       # secure by default; override only for local HTTP development
    api_proxy_secret: str = ""       # required for requests routed through Vercel
    initial_manager_bootstrap_secret: str = ""  # temporary first-Leader setup; keep private
    school_integration_encryption_key: str = ""  # Fernet key kept only in the Render environment

    supabase_url: str = ""
    supabase_service_role_key: str = ""
    chat_storage_bucket: str = "chat-attachments"
settings = Settings()