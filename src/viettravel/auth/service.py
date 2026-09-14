"""Local account management for the SQLite backend.

Email + password accounts live in the `users` table; passwords are hashed
with pbkdf2_hmac (stdlib only). Login issues an opaque bearer token stored
in `auth_tokens` - the same token shape the web app already sent, so the
frontend contract stays `Authorization: Bearer <token>`.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from contextlib import closing

from viettravel.config import get_settings
from viettravel.storage.sqlite_repo import connect

TOKEN_TTL_SECONDS = 30 * 24 * 3600.0
_PBKDF2_ITERATIONS = 200_000
_MIN_PASSWORD_LEN = 6


class AuthError(Exception):
    """Raised on invalid credentials or bad input; maps to an HTTP status."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class LocalUser:
    id: str
    email: str
    is_admin: bool = False


def _admin_emails() -> set[str]:
    raw = get_settings().admin_emails
    return {entry.strip().lower() for entry in raw.split(",") if entry.strip()}


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def _issue_token(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with closing(connect()) as conn, conn:
        conn.execute(
            "insert into auth_tokens (token, user_id, created_at, expires_at) values (?, ?, ?, ?)",
            (token, user_id, now, now + TOKEN_TTL_SECONDS),
        )
    return token


def _validate_credentials(email: str, password: str) -> None:
    email = email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise AuthError("Please enter a valid email address.")
    if len(password) < _MIN_PASSWORD_LEN:
        raise AuthError(f"Password must be at least {_MIN_PASSWORD_LEN} characters.")


def _first_account_is_admin() -> bool:
    """No admin exists yet -> the very first account bootstraps one."""
    with closing(connect()) as conn:
        count = conn.execute(
            "select count(*) from users where is_admin = 1"
        ).fetchone()[0]
    return count == 0


def register(email: str, password: str) -> tuple[LocalUser, str]:
    """Create the account and log the user in; returns (user, token)."""
    _validate_credentials(email, password)
    email = email.strip().lower()
    user_id = uuid.uuid4().hex
    is_admin = email in _admin_emails() or _first_account_is_admin()
    try:
        with closing(connect()) as conn, conn:
            conn.execute(
                "insert into users (id, email, password_hash, is_admin, created_at) "
                "values (?, ?, ?, ?, ?)",
                (user_id, email, _hash_password(password), int(is_admin), time.time()),
            )
    except Exception as exc:  # noqa: BLE001 - sqlite3.IntegrityError unique
        if "unique" in str(exc).lower():
            raise AuthError("An account with this email already exists.", 409) from exc
        raise
    return LocalUser(id=user_id, email=email, is_admin=is_admin), _issue_token(user_id)


def login(email: str, password: str) -> tuple[LocalUser, str]:
    """Verify credentials; returns (user, token)."""
    email = email.strip().lower()
    with closing(connect()) as conn:
        row = conn.execute(
            "select id, email, password_hash, is_admin from users where email = ?", (email,)
        ).fetchone()
    if row is None or not _verify_password(password, row["password_hash"]):
        raise AuthError("Incorrect email or password.", 401)
    return (
        LocalUser(id=row["id"], email=row["email"], is_admin=bool(row["is_admin"])),
        _issue_token(row["id"]),
    )


def user_for_token(token: str) -> LocalUser | None:
    """Resolve a bearer token to its user; expired/unknown tokens -> None."""
    if not token:
        return None
    with closing(connect()) as conn:
        row = conn.execute(
            """
            select u.id, u.email, u.is_admin from auth_tokens t
            join users u on u.id = t.user_id
            where t.token = ? and t.expires_at > ?
            """,
            (token, time.time()),
        ).fetchone()
    if row is None:
        return None
    # An email promoted via ADMIN_EMAILS after registering gains admin on the
    # next token check without needing to re-register.
    is_admin = bool(row["is_admin"]) or row["email"] in _admin_emails()
    return LocalUser(id=row["id"], email=row["email"], is_admin=is_admin)


def revoke_token(token: str) -> None:
    with closing(connect()) as conn, conn:
        conn.execute("delete from auth_tokens where token = ?", (token,))
