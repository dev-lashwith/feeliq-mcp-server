from __future__ import annotations

import base64
import logging
import os
import re
import secrets
import threading
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ...core import config as core_config


logger = logging.getLogger(__name__)

_HKDF_SALT = b"feeliq-ai-core-v1"
_HKDF_INFO = b"ai-provider-secret-key"
_MASTER_KEY_FILENAME = ".ai_master_key"
_file_lock = threading.Lock()
_warned_local_key_paths: set[str] = set()

KeySource = Literal["env_ai_key", "env_pepper", "local_file"]


def encryption_key_source() -> KeySource:
    """Return which configured source supplies the active symmetric encryption key."""
    if (core_config.AI_ENCRYPTION_KEY or "").strip():
        return "env_ai_key"
    if (core_config.MCP_KEY_PEPPER or "").strip():
        return "env_pepper"
    return "local_file"


def _derive_fernet_key(secret_material: bytes) -> bytes:
    """Derive a URL-safe base64 32-byte Fernet key from arbitrary secret bytes via HKDF-SHA256."""
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    )
    return base64.urlsafe_b64encode(hkdf.derive(secret_material))


def _load_or_create_local_master_key() -> bytes:
    key_path = Path(core_config.STORAGE_ROOT) / _MASTER_KEY_FILENAME
    with _file_lock:
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.exists():
            raw = key_path.read_text(encoding="utf-8").strip()
            if raw:
                return raw.encode("utf-8")

        generated = secrets.token_urlsafe(32)
        try:
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raw = key_path.read_text(encoding="utf-8").strip()
            if raw:
                return raw.encode("utf-8")
            key_path.write_text(generated, encoding="utf-8")
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(generated)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass

        resolved = str(key_path)
        if resolved not in _warned_local_key_paths:
            _warned_local_key_paths.add(resolved)
            logger.warning(
                "AI_ENCRYPTION_KEY and MCP_KEY_PEPPER are unset; generated local AI master key at %s",
                resolved,
            )
        return generated.encode("utf-8")


def _active_fernet() -> Fernet:
    source = encryption_key_source()
    if source == "env_ai_key":
        material = core_config.AI_ENCRYPTION_KEY.strip().encode("utf-8")
    elif source == "env_pepper":
        material = core_config.MCP_KEY_PEPPER.strip().encode("utf-8")
    else:
        material = _load_or_create_local_master_key()
    return Fernet(_derive_fernet_key(material))


def encrypt_secret(plaintext: str) -> str:
    """Encrypt an API key or secret into a Fernet token string; empty strings stay empty."""
    if not plaintext:
        return ""
    token = _active_fernet().encrypt(plaintext.encode("utf-8"))
    return token.decode("ascii")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a Fernet token produced by ``encrypt_secret``; raises ValueError on mismatch/corruption."""
    if not ciphertext:
        return ""
    try:
        plaintext = _active_fernet().decrypt(ciphertext.encode("ascii"))
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Failed to decrypt AI provider secret with the active encryption key.") from exc
    return plaintext.decode("utf-8")


def mask_secret_hint(secret: str) -> str:
    """Return a safe display hint for a secret (e.g., '...8580', '***', or '')."""
    cleaned = (secret or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 4:
        return "***"
    return f"...{cleaned[-4:]}"


_SECRET_SCRUB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:sk-or-v1-|sk-proj-|sk-|gsk_|AIza)[A-Za-z0-9_-]{6,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{4,}", re.IGNORECASE), r"\1[REDACTED_KEY]"),
    (
        re.compile(
            r"([?&](?:api[_-]?key|access_token|key|token|secret)=)([^&\s'\"<>]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED_KEY]",
    ),
    (
        re.compile(
            r"([\"']?(?:proxy-authorization|authorization|x-api-key|x-goog-api-key|api-subscription-key|x-auth-token|api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"']?)(?:(?:Bearer|Basic|Token)\s+)?([^\s,;'\"}]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED_KEY]",
    ),
)


def sanitize_secret_text(text: str | None, *, max_len: int = 240) -> str:
    """Normalize whitespace and scrub API keys, tokens, auth headers, and secret query params."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    for pattern, repl in _SECRET_SCRUB_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned[:max_len]
