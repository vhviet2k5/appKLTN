"""Request authentication for the API server.

The browser sends the user's Supabase access token as a Bearer token.
We verify it against Supabase Auth and return the user identity so all
persistence runs with the user's own token (RLS-enforced).
"""

from __future__ import annotations

import httpx
from fastapi import Header, HTTPException, status

from viettravel.config import get_settings


class RequestUser:
    def __init__(self, user_id: str, access_token: str) -> None:
        self.user_id = user_id
        self.access_token = access_token


async def get_request_user(
    authorization: str = Header(default=""),
) -> RequestUser:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = authorization.split(" ", 1)[1].strip()

    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{settings.supabase_url}/auth/v1/user",
                headers={"apikey": settings.supabase_anon_key, "Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Auth service unavailable")
    if resp.status_code != 200:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    data = resp.json()
    user_id = data.get("id") or data.get("sub")
    if not user_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token payload")
    return RequestUser(user_id=user_id, access_token=token)
