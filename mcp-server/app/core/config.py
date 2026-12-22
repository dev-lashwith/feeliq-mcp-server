import os
from pathlib import Path

from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def _parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


_RAW_USE_OLLAMA = os.getenv("USE_OLLAMA_MODEL")
USE_GROQ_MODEL = _parse_bool_env("USE_GROQ_MODEL", False)
USE_OPENROUTER_MODEL = _parse_bool_env("USE_OPENROUTER_MODEL", False)
USE_OLLAMA_MODEL = (
    _parse_bool_env("USE_OLLAMA_MODEL", True)
    if _RAW_USE_OLLAMA is not None and _RAW_USE_OLLAMA.strip()
    else not (USE_GROQ_MODEL or USE_OPENROUTER_MODEL)
)

# Category settings take precedence when either is explicitly configured.
MODEL_CATEGORIES_CONFIGURED = any(
    os.getenv(name, "").strip() for name in ("USE_LOCAL_MODEL", "USE_CLOUD_MODEL")
)
USE_LOCAL_MODEL = _parse_bool_env("USE_LOCAL_MODEL", False)
USE_CLOUD_MODEL = _parse_bool_env("USE_CLOUD_MODEL", False)
AI_MODEL_PROVIDER = os.getenv("AI_MODEL_PROVIDER", "").strip().lower()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "minicpm-v4.6:latest").strip() or "minicpm-v4.6:latest"
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180"))
OLLAMA_CONCURRENCY = max(1, int(os.getenv("OLLAMA_CONCURRENCY", "4")))

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_BASE_URL = (
    os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").strip().rstrip("/")
    or "https://api.groq.com/openai/v1"
)
GROQ_MODEL = (
    os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
    or "qwen/qwen3.8-27b"
)
GROQ_TIMEOUT_SECONDS = float(os.getenv("GROQ_TIMEOUT_SECONDS", "60"))
GROQ_CONCURRENCY = max(1, int(os.getenv("GROQ_CONCURRENCY", "1")))

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_BASE_URL = (
    os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip().rstrip("/")
    or "https://openrouter.ai/api/v1"
)
OPENROUTER_MODEL = (
    os.getenv("OPENROUTER_MODEL", "qwen/qwen2.5-vl-72b-instruct").strip()
    or "qwen/qwen2.5-vl-72b-instruct"
)
OPENROUTER_TIMEOUT_SECONDS = float(os.getenv("OPENROUTER_TIMEOUT_SECONDS", "90"))
OPENROUTER_CONCURRENCY = max(1, int(os.getenv("OPENROUTER_CONCURRENCY", "2")))
OPENROUTER_APP_NAME = os.getenv("OPENROUTER_APP_NAME", "FeelIQ Timetable Analyzer").strip() or "FeelIQ Timetable Analyzer"
OPENROUTER_SITE_URL = os.getenv("OPENROUTER_SITE_URL", "http://localhost:8000").strip() or "http://localhost:8000"
MCP_RATE_LIMIT_PER_MIN = max(0, int(os.getenv("MCP_RATE_LIMIT_PER_MIN", "120")))
MCP_KEY_PEPPER = os.getenv("MCP_KEY_PEPPER", "").strip()
AUTH_CACHE_TTL_SECONDS = max(0, int(os.getenv("AUTH_CACHE_TTL_SECONDS", "15")))
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").strip().lower() in {"1", "true", "yes"}
ADMIN_LOGIN_MAX_ATTEMPTS = max(3, int(os.getenv("ADMIN_LOGIN_MAX_ATTEMPTS", "5")))
ADMIN_LOGIN_LOCKOUT_MINUTES = max(1, int(os.getenv("ADMIN_LOGIN_LOCKOUT_MINUTES", "15")))
CORS_ALLOWED_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS", "")
MCP_ALLOWED_HOSTS = os.getenv("MCP_ALLOWED_HOSTS", "")
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
PDF_RENDER_DPI = int(os.getenv("PDF_RENDER_DPI", "200"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "100"))
STORAGE_ROOT = Path(
    os.getenv("TIMETABLE_STORAGE_DIR", str(Path(__file__).resolve().parents[2] / "data"))
).expanduser().resolve()
ADMIN_BOOTSTRAP_EMAIL = os.getenv("ADMIN_BOOTSTRAP_EMAIL", "").strip().lower()
ADMIN_BOOTSTRAP_PASSWORD = os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "")

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_POOL_MIN = max(1, int(os.getenv("DB_POOL_MIN", "1")))
DB_POOL_MAX = max(DB_POOL_MIN, int(os.getenv("DB_POOL_MAX", "10")))

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SECRET_KEY = (
    os.getenv("SUPABASE_SECRET_KEY", "") or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
).strip()
SUPABASE_STORAGE_BUCKET = (
    os.getenv("SUPABASE_STORAGE_BUCKET", "timetable-files").strip() or "timetable-files"
)
USER_SESSION_TTL_HOURS = max(1, int(os.getenv("USER_SESSION_TTL_HOURS", "168")))
DEFAULT_KEY_EXPIRY_DAYS = max(1, int(os.getenv("MCP_DEFAULT_KEY_EXPIRY_DAYS", "90")))
