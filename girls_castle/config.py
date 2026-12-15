import os
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _bool(name, default=False):
    return os.environ.get(name, str(default)).lower() in ("1", "true", "yes")


def _db_url():
    url = os.environ.get("DATABASE_URL") or "sqlite:///" + os.path.join(BASE_DIR, "girls_castle.db")
    # Render gives "postgres://" or "postgresql://" without a driver; pin the psycopg (v3) driver explicitly.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    return url


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-insecure-key"
    SQLALCHEMY_DATABASE_URI = _db_url()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    DEFAULT_LANGUAGE = os.environ.get("DEFAULT_LANGUAGE", "en")
    LANGUAGES = ["en", "ar"]
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE")
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE")
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB uploads
    # Static files carry ?v=ASSET_VERSION, so phones can keep them for a week; bump the version to refresh them.
    ASSET_VERSION = "2026.12.15d"
    SEND_FILE_MAX_AGE_DEFAULT = 7 * 24 * 3600
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER") or os.path.join(BASE_DIR, "instance", "uploads")  # outside /static: served only via permission-checked routes
    ALLOWED_UPLOADS = {"pdf", "docx", "pptx", "png", "jpg", "jpeg", "mp3", "m4a", "webm", "ogg", "wav", "mp4"}
    # Voice rooms. "builtin" = audio-only WebRTC inside the platform (no time limit, low data use).
    # "jitsi" = embed a self-hosted / JaaS Jitsi domain instead (the public meet.jit.si cuts embedded calls after 5 min).
    # Telegram reminder bot (create it with @BotFather). Leave empty to use in-platform notifications only.
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
    TELEGRAM_BOT_USERNAME = (os.environ.get("TELEGRAM_BOT_USERNAME") or "").lstrip("@")
    SITE_URL = os.environ.get("SITE_URL")  # e.g. https://girls-castle.onrender.com (Render sets RENDER_EXTERNAL_URL)
    REMINDERS_ENABLED = os.environ.get("REMINDERS_ENABLED", "1") == "1"
    VOICE_PROVIDER = os.environ.get("VOICE_PROVIDER", "builtin")
    VOICE_MAX_PEERS = int(os.environ.get("VOICE_MAX_PEERS", 8))  # direct (peer-to-peer) mode
    # Media server (Cloudflare Realtime SFU). When set, every room uses it: each member sends her voice once,
    # whatever the group size, and all traffic runs over Cloudflare's network (works on restrictive mobile networks).
    # Sign in with Google (Google Cloud → APIs & Services → Credentials → OAuth client, type "Web application")
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET")
    SFU_APP_ID = os.environ.get("SFU_APP_ID")
    SFU_APP_SECRET = os.environ.get("SFU_APP_SECRET")
    SFU_API_BASE = os.environ.get("SFU_API_BASE", "https://rtc.live.cloudflare.com/v1")
    VOICE_MAX_PEERS_SFU = int(os.environ.get("VOICE_MAX_PEERS_SFU", 50))  # per room; use breakout rooms for bigger groups
    VOICE_BITRATE = int(os.environ.get("VOICE_BITRATE", 24000))  # bits/s per speaker (Opus voice)
    JITSI_DOMAIN = os.environ.get("JITSI_DOMAIN", "")
    # Relay (TURN) so calls connect on mobile networks that block direct connections.
    # Option A: Cloudflare Realtime TURN key (credentials are generated on the server, never stored in the page).
    TURN_KEY_ID = os.environ.get("TURN_KEY_ID")
    TURN_KEY_API_TOKEN = os.environ.get("TURN_KEY_API_TOKEN")
    # Option B: any TURN server with fixed credentials (comma-separated urls).
    TURN_URLS = os.environ.get("TURN_URLS")
    TURN_USERNAME = os.environ.get("TURN_USERNAME")
    TURN_CREDENTIAL = os.environ.get("TURN_CREDENTIAL")
    # Speaking coach bot. Without a key the coach runs in a simple built-in practice mode.
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    COACH_MODEL = os.environ.get("COACH_MODEL", "claude-haiku-5-5")
    COACH_DAILY_LIMIT = int(os.environ.get("COACH_DAILY_LIMIT", 40))  # member messages per day
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True
    MAIL_SERVER = os.environ.get("MAIL_SERVER")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", 587))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_FROM = os.environ.get("MAIL_FROM", "no-reply@girlscastle.local")
    PASSWORD_RESET_MAX_AGE = 3600


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    SECRET_KEY = "test"
