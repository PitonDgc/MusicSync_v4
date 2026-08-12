"""Аутентификация: хэширование паролей (PBKDF2) и подписанные токены.

Пароли в открытом виде не хранятся. Токен — base64url(JSON) + подпись
HMAC-SHA256 секретом из settings БД, так что переживает перезапуски.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time

import db

_PBKDF2_ITERATIONS = 260_000
COOKIE_NAME = "ms_session"
TOKEN_TTL = 60 * 60 * 24 * 30  # 30 дней
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.\-]{3,32}$")


def _secret() -> str:
    key = "auth_secret"
    val = db.get_setting(key)
    if not val:
        val = secrets.token_urlsafe(48)
        db.set_setting(key, val)
    return val


def hash_password(password: str):
    """Возвращает (salt_hex, hash_hex)."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    return salt.hex(), dk.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def create_token(user_id: int, username: str, role: str) -> str:
    payload = {
        "uid": user_id,
        "u": username,
        "r": role,
        "exp": int(time.time()) + TOKEN_TTL,
    }
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return body + "." + _b64e(sig)


def decode_token(token: str):
    """Возвращает payload ({uid, u, exp}) или None."""
    try:
        body, sig = token.split(".", 1)
        expected = hmac.new(
            _secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(sig, _b64e(expected)):
            return None
        payload = json.loads(_b64d(body).decode("utf-8"))
        if int(payload.get("exp", 0)) < time.time():
            return None
        return payload
    except Exception:
        return None
