import os
from pathlib import Path

from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().parents[2] / ".env")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "minicpm-v4.6:latest").strip() or "minicpm-v4.6:latest"
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180"))
OLLAMA_CONCURRENCY = max(1, int(os.getenv("OLLAMA_CONCURRENCY", "4")))
MCP_RATE_LIMIT_PER_MIN = max(0, int(os.getenv("MCP_RATE_LIMIT_PER_MIN", "120")))
MCP_KEY_PEPPER = os.getenv("MCP_KEY_PEPPER", "").strip()
AUTH_CACHE_TTL_SECONDS = max(0, int(os.getenv("AUTH_CACHE_TTL_SECONDS", "15")))
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").strip().lower() in {"1", "true", "yes"}
ADMIN_LOGIN_MAX_ATTEMPTS = max(3, int(os.getenv("ADMIN_LOGIN_MAX_ATTEMPTS", "5")))
ADMIN_LOGIN_LOCKOUT_MINUTES = max(1, int(os.getenv("ADMIN_LOGIN_LOCKOUT_MINUTES", "15")))
CORS_ALLOWED_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS", "")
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
