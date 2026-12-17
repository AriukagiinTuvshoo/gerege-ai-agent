"""
Transparent application-layer encryption for tenant secrets stored in `pages`
(qpay_password, telegram_bot_token, gemini_api_key, page_access_token).

Uses Fernet (AES-128-CBC + HMAC-SHA256) derived from DB_FIELD_ENCRYPTION_KEY /
APP_SECRET_KEY / SESSION_SECRET. Values are prefixed with `enc:v1:` so legacy
plaintext rows remain transparently readable until re-saved.
"""
import base64
import hashlib
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

ENC_PREFIX = "enc:v1:"


def _get_fernet() -> Fernet:
    env = (os.getenv("ENVIRONMENT") or os.getenv("ENV") or os.getenv("APP_ENV") or "").strip().lower()
    is_prod = env in ("prod", "production")
    raw = (
        os.getenv("DB_FIELD_ENCRYPTION_KEY")
        or os.getenv("APP_SECRET_KEY")
        or os.getenv("SESSION_SECRET")
        or ""
    ).strip()
    if not raw:
        if is_prod:
            raise RuntimeError(
                "DB_FIELD_ENCRYPTION_KEY (or APP_SECRET_KEY / SESSION_SECRET) is required in production (fail-closed)"
            )
        raw = "gerege-local-dev-field-key-v1"
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    fernet_key = base64.urlsafe_b64encode(digest)
    return Fernet(fernet_key)


def is_encryption_enabled() -> bool:
    if os.getenv("DB_FIELD_ENCRYPTION_KEY", "").strip():
        return True
    env = (os.getenv("ENVIRONMENT") or os.getenv("ENV") or os.getenv("APP_ENV") or "").strip().lower()
    return env in ("prod", "production")


def encrypt_secret(value: Optional[str], *, force: bool = False) -> str:
    if not value:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if text.startswith(ENC_PREFIX):
        return text
    if not force and not is_encryption_enabled():
        return text
    token = _get_fernet().encrypt(text.encode("utf-8")).decode("ascii")
    return f"{ENC_PREFIX}{token}"


SIGNUP_PREFIX = "enc:signup:v1:"


def _signup_cipher():
    key = os.getenv("SIGNUP_ENCRYPTION_KEY", "").strip()
    if len(key) < 32:
        raise RuntimeError("Missing signup encryption key")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def encrypt_signup(value: str) -> str:
    """Independent key domain for OAuth state and self-service Page tokens."""
    return SIGNUP_PREFIX + _signup_cipher().encrypt(value.encode()).decode("ascii")


def decrypt_secret(value: Optional[str]) -> str:
    if not value:
        return ""
    text = str(value)
    if text.startswith(SIGNUP_PREFIX):
        try:
            return _signup_cipher().decrypt(text[len(SIGNUP_PREFIX):].encode("ascii")).decode()
        except (InvalidToken, RuntimeError, UnicodeError):
            return ""
    if not text.startswith(ENC_PREFIX):
        return text
    token = text[len(ENC_PREFIX) :].encode("ascii")
    try:
        return _get_fernet().decrypt(token).decode("utf-8")
    except InvalidToken:
        return ""
