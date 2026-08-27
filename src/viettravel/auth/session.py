"""Supabase auth for CLI: email+password login, JWT cached locally.

Token cache lives in ~/.viettravel/credentials.json (chmod 600 where supported).
"""

from __future__ import annotations

import json
import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from supabase import create_client

from viettravel.config import get_settings

_CACHE_DIR = Path.home() / ".viettravel"
_CACHE_FILE = _CACHE_DIR / "credentials.json"


@dataclass
class AuthSession:
    user_id: str
    email: str
    access_token: str
    refresh_token: str
    expires_at: float


def _load_cache() -> AuthSession | None:
    if not _CACHE_FILE.exists():
        return None
    try:
        data = json.loads(_CACHE_FILE.read_text("utf-8"))
        return AuthSession(**data)
    except Exception:
        return None


def _save_cache(session: AuthSession) -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _CACHE_FILE.write_text(json.dumps(session.__dict__), "utf-8")
    try:
        os.chmod(_CACHE_FILE, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def clear_cache() -> None:
    if _CACHE_FILE.exists():
        _CACHE_FILE.unlink()


def current_session() -> AuthSession | None:
    s = _load_cache()
    if s and s.expires_at > time.time() + 60:
        return s
    if s is None:
        return None
    # try refresh
    try:
        settings = get_settings()
        client = create_client(settings.supabase_url, settings.supabase_anon_key)
        resp = client.auth.refresh_session(s.refresh_token)
        new = AuthSession(
            user_id=resp.user.id,
            email=resp.user.email or "",
            access_token=resp.session.access_token,
            refresh_token=resp.session.refresh_token,
            expires_at=time.time() + (resp.session.expires_in or 3600),
        )
        _save_cache(new)
        return new
    except Exception:
        clear_cache()
        return None


def login(email: str, password: str) -> AuthSession:
    settings = get_settings()
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    resp = client.auth.sign_in_with_password({"email": email, "password": password})
    session = AuthSession(
        user_id=resp.user.id,
        email=resp.user.email or "",
        access_token=resp.session.access_token,
        refresh_token=resp.session.refresh_token,
        expires_at=time.time() + (resp.session.expires_in or 3600),
    )
    _save_cache(session)
    return session


def logout() -> None:
    clear_cache()
