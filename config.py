import os
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass


def normalize_database_url(url):
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


def default_term(today=None):
    today = today or date.today()
    return f"{today.year}-H{1 if today.month < 7 else 2}"


def env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def build_config():
    app_env = os.environ.get("APP_ENV", "development").lower()
    production = app_env == "production"
    secret_key = os.environ.get("SECRET_KEY")
    if production and not secret_key:
        raise RuntimeError("SECRET_KEY must be set when APP_ENV=production")

    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        database_url = normalize_database_url(database_url)
    else:
        instance_dir = BASE_DIR / "instance"
        instance_dir.mkdir(exist_ok=True)
        database_url = f"sqlite:///{instance_dir / 'database.db'}"

    return {
        "APP_ENV": app_env,
        "PRODUCTION": production,
        "DEBUG": False,
        "SECRET_KEY": secret_key or "dev-only-secret-change-me",
        "SQLALCHEMY_DATABASE_URI": database_url,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": production,
        "PERMANENT_SESSION_LIFETIME": 60 * 60 * 8,
        "AUTO_CREATE_DB": env_flag("AUTO_CREATE_DB", not production),
        "DEMO_MODE": env_flag("DEMO_MODE", False),
        "DEMO_PASSWORD": os.environ.get("DEMO_PASSWORD", "demo1234"),
        "CURRENT_TERM": os.environ.get("CURRENT_TERM") or default_term(),
        "DISPLAY_TZ": os.environ.get("DISPLAY_TZ", "Asia/Kolkata"),
        "MODEL_PATH": os.environ.get("MODEL_PATH", str(BASE_DIR / "models" / "risk_model.joblib")),
        "ATTENDANCE_TARGET": 75,
    }
