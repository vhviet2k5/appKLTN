"""Request authentication for the API server.

The browser sends the opaque bearer token issued by POST /api/auth/login.
We resolve it to a user via the local SQLite auth tables and return the
identity; all persistence is scoped to that user (the RLS replacement).
"""

from __future__ import annotations

from fastapi import Header, HTTPException, status

from viettravel.auth.service import user_for_token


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

    user = user_for_token(token)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    return RequestUser(user_id=user.id, access_token=token)
