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
    # The form token lasts as long as her sign-in. With the library's default (one hour) work sent from a page that had
    # been open longer (a long recording, a video, the app left open) was refused.
    WTF_CSRF_TIME_LIMIT = None
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE")
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE")
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB uploads
    # Static files carry ?v=ASSET_VERSION, so phones can keep them for a week; bump the version to refresh them.
    ASSET_VERSION = "2026.12.30a"
    SEND_FILE_MAX_AGE_DEFAULT = 7 * 24 * 3600
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER") or os.path.join(BASE_DIR, "instance", "uploads")  # outside /static: served only via permission-checked routes
    # ---- course media (videos, voice notes, PDFs) kept on the platform instead of Telegram ----
    # Files go to UPLOAD_FOLDER/course on the server disk, or to Cloudflare R2 when the four R2_* values are set
    # (recommended for videos: 10 GB free, no download fees). Admins upload in small chunks, so big videos work.
    MEDIA_MAX_MB = int(os.environ.get("MEDIA_MAX_MB", "1500"))          # largest single file
    MEDIA_CHUNK_MB = 4                                                     # small pieces survive weak connections; below MAX_CONTENT_LENGTH
    MEDIA_TMP = os.environ.get("MEDIA_TMP")                                # default: UPLOAD_FOLDER/_parts
    MEDIA_PDF_MAX_PAGES = int(os.environ.get("MEDIA_PDF_MAX_PAGES", "200"))
    BOOK_PDF_MAX_PAGES = int(os.environ.get("BOOK_PDF_MAX_PAGES", "600"))  # Book Club books are longer than lesson PDFs
    MEDIA_LINK_MINUTES = 180                                               # life of an R2 viewing link
    R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID")
    R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID")
    R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY")
    R2_BUCKET = os.environ.get("R2_BUCKET")
    R2_ENDPOINT = os.environ.get("R2_ENDPOINT")                            # optional override
    # ---- founding members (launch offer) ----
    # Until FOUNDING_UNTIL (end of that day, UTC) a member whose share link is opened by FOUNDING_VISITS different
    # people becomes a founding member: full access (FOUNDING_DAYS for a student with a confirmed seat in a paid course,
    # FOUNDING_DAYS_OTHERS for every other member), a profile badge, FOUNDING_DISCOUNT % off every
    # plan for good, and a line on her certificates.
    FOUNDING_UNTIL = os.environ.get("FOUNDING_UNTIL", "2027-01-31")
    FOUNDING_VISITS = int(os.environ.get("FOUNDING_VISITS", "3"))
    FOUNDING_DAYS = int(os.environ.get("FOUNDING_DAYS", "90"))
    FOUNDING_DAYS_OTHERS = int(os.environ.get("FOUNDING_DAYS_OTHERS", "45"))
    FOUNDING_DISCOUNT = int(os.environ.get("FOUNDING_DISCOUNT", "20"))
    # Free month (app/free_month.py): last day a new account opens with a month instead of the 7-day trial, or "off".
    # One month from the opening on 2026-12-31. The admin can change it at Admin > Members > Free month.
    FREE_MONTH_UNTIL = os.environ.get("FREE_MONTH_UNTIL", "2027-01-31")
    # Render (and most hosts) sit behind one proxy: trust its X-Forwarded-For so visitors and rate limits use real addresses
    PROXY_HOPS = int(os.environ.get("PROXY_HOPS", "1" if os.environ.get("RENDER") else "0"))
    ALLOWED_UPLOADS = {"pdf", "docx", "pptx", "png", "jpg", "jpeg", "mp3", "m4a", "webm", "ogg", "wav", "mp4"}
    # Voice rooms. "builtin" = WebRTC voice (optional camera) inside the platform (no time limit, low data use).
    # "jitsi" = embed a self-hosted / JaaS Jitsi domain instead (the public meet.jit.si cuts embedded calls after 5 min).
    # Telegram reminder bot (create it with @BotFather). Leave empty to use in-platform notifications only.
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
    TELEGRAM_BOT_USERNAME = (os.environ.get("TELEGRAM_BOT_USERNAME") or "").lstrip("@")
    SITE_URL = os.environ.get("SITE_URL")  # e.g. https://girls-castle.onrender.com (Render sets RENDER_EXTERNAL_URL)
    REMINDERS_ENABLED = os.environ.get("REMINDERS_ENABLED", "1") == "1"
    # warm Telegram messages to course students after 2, 3, 7 and 14 days away (see app/telegram/absence.py)
    ABSENCE_NUDGES = os.environ.get("ABSENCE_NUDGES", "1") == "1"
    # Telegram messages for daily course tasks, cheers and the help offer (see app/telegram/task_nudges.py)
    STREAK_NUDGES = os.environ.get("STREAK_NUDGES", "1") == "1"    # streak and friends' messages on Telegram
    SIGNUP_NUDGES = os.environ.get("SIGNUP_NUDGES", "1") == "1"    # days 1, 3, 7 and 21 after sign-up
    LEVEL_PLANS = os.environ.get("LEVEL_PLANS", "1") == "1"        # her level and plan after the speaking test
    TASK_NUDGES = os.environ.get("TASK_NUDGES", "1") == "1"
    VOICE_PROVIDER = os.environ.get("VOICE_PROVIDER", "builtin")
    VOICE_MAX_PEERS = int(os.environ.get("VOICE_MAX_PEERS", 8))  # direct (peer-to-peer) mode
    # Optional cameras: how many may be on at once in one room. Without the media server every camera is sent
    # separately to each viewer, so the limit is lower. 0 = no cameras.
    VIDEO_MAX_CAMS = int(os.environ.get("VIDEO_MAX_CAMS", 4))
    VIDEO_MAX_CAMS_SFU = int(os.environ.get("VIDEO_MAX_CAMS_SFU", 8))
    VIDEO_BITRATE = int(os.environ.get("VIDEO_BITRATE", 150_000))  # bits per second for one 320x240 camera
    # Media server (Cloudflare Realtime SFU). When set, every room uses it: each member sends her voice once,
    # whatever the group size, and all traffic runs over Cloudflare's network (works on restrictive mobile networks).
    # Sign in with Google (Google Cloud → APIs & Services → Credentials → OAuth client, type "Web application")
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET")
    # "I'm not a robot" check on sign-up. With both Turnstile keys (Cloudflare dashboard -> Turnstile, free) it uses
    # Cloudflare Turnstile; without them, a built-in picture code. HUMAN_CHECK=0 turns the check off.
    HUMAN_CHECK = os.environ.get("HUMAN_CHECK", "1") == "1"
    TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY")
    TURNSTILE_SECRET_KEY = os.environ.get("TURNSTILE_SECRET_KEY")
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
    # Option B: our own relay on the VPS (deploy/setup-turn.sh fills in both values).
    TURN_URLS = os.environ.get("TURN_URLS")  # comma-separated
    TURN_SECRET = os.environ.get("TURN_SECRET")
    # Option C: any other TURN server, TURN_URLS with fixed credentials.
    TURN_USERNAME = os.environ.get("TURN_USERNAME")
    TURN_CREDENTIAL = os.environ.get("TURN_CREDENTIAL")
    # Speaking coach bot. Without a key the coach runs in a simple built-in practice mode.
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
    # Open-source models only (Abeer's choice, 2026-12-26): Gemma 4 (Apache 2.0). With both Cloudflare values the coach
    # uses the free daily allowance of Cloudflare Workers AI first and OpenRouter when that is used up or down.
    # COACH_PROVIDER picks one instead: "cloudflare", "openrouter" or "anthropic" ("auto" = every one that has a key).
    COACH_PROVIDER = (os.environ.get("COACH_PROVIDER") or "auto").strip().lower()
    CLOUDFLARE_ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    CLOUDFLARE_AI_TOKEN = os.environ.get("CLOUDFLARE_AI_TOKEN")
    COACH_CLOUDFLARE_MODEL = os.environ.get("COACH_CLOUDFLARE_MODEL") or "@cf/google/gemma-4-26b-a4b-it"
    COACH_MODEL = os.environ.get("COACH_MODEL") or "google/gemma-4-31b-it:free"     # on OpenRouter
    # The coach's own ears and voice on our server (deploy/setup-coach-voice.sh sets this). Empty = the phone's.
    # Who gets it is chosen in the admin pages (app/coach/voice.py).
    COACH_VOICE_URL = os.environ.get("COACH_VOICE_URL")
    COACH_FALLBACK_MODEL = os.environ.get("COACH_FALLBACK_MODEL", "openrouter/free")  # used when COACH_MODEL fails
    # The companion who guides members on every page (built on the coach's Claude connection). Rename freely.
    COMPANION_NAME_AR = os.environ.get("COMPANION_NAME_AR", "دليلة")
    COMPANION_NAME_EN = os.environ.get("COMPANION_NAME_EN", "Dalila")
    # Member messages per day in free practice. 0 = no limit (Abeer's choice, 2026-12-19); the per-minute rate limit
    # still stops abuse. Coach practice inside a challenge is limited by minutes instead (Challenge.coach_minutes).
    # Today's practice counts after this many minutes of conversation (never a number of replies); she can go on after it.
    COACH_GOAL_MINUTES = int(os.environ.get("COACH_GOAL_MINUTES", 10))
    COACH_DAILY_LIMIT = int(os.environ.get("COACH_DAILY_LIMIT", 0))
    DEFAULT_TIMEZONE = os.environ.get("DEFAULT_TIMEZONE", "UTC")  # IANA timezone name for date boundaries
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True
    # default "contact the trainer" link on course pages (questions about content, payment, payment confirmation)
    TRAINER_CONTACT_URL = os.environ.get("TRAINER_CONTACT_URL", "https://t.me/Ibtihaaalll")
    CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL")  # shown in the footer, privacy policy and terms
    # Members' improvement suggestions -> GitHub issues (app/suggestions.py). Without a token they stay in the admin page only.
    # Token: GitHub -> Settings -> Developer settings -> Fine-grained token, this repository only, "Issues: Read and write".
    SUGGESTIONS_GITHUB_TOKEN = os.environ.get("SUGGESTIONS_GITHUB_TOKEN")
    SUGGESTIONS_GITHUB_REPO = os.environ.get("SUGGESTIONS_GITHUB_REPO", "birowaad/Girls-Castle")
    GUEST_TESTS_PER_DAY = int(os.environ.get("GUEST_TESTS_PER_DAY", 150))   # speaking tests without an account (/level)
    SUGGESTIONS_PER_DAY = int(os.environ.get("SUGGESTIONS_PER_DAY", 3))   # per member, against spam
    MAIL_SERVER = os.environ.get("MAIL_SERVER")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", 587))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_FROM = os.environ.get("MAIL_FROM", "no-reply@girlscastle.local")
    PASSWORD_RESET_MAX_AGE = 3600          # emailed "forgot password" link
    TEAM_RESET_MAX_AGE = 48 * 3600         # link an admin copies from the member page and sends on Telegram
    # where members ask for help when email can't reach them (default: the trainer contact link)
    SUPPORT_CONTACT_URL = os.environ.get("SUPPORT_CONTACT_URL")


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    FREE_MONTH_UNTIL = "off"  # tests of the free month switch it on
    HUMAN_CHECK = False  # tests that need it switch it on
    COACH_VOICE_URL = None
    CLOUDFLARE_AI_TOKEN = None
    SUGGESTIONS_GITHUB_TOKEN = None  # never open real GitHub issues from tests (tests that need it fake the API)
    SECRET_KEY = "test"
