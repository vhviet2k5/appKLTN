"""Chat API: streams VietTravel agent events to the web app via SSE.

Flow:
- POST /api/chat {message, session_id?, trip_id?} -> SSE stream of protocol
  events (one `data: <json>` per event), terminated by `data: [DONE]`.
- If the agent asks a clarifying question (ask_user), the stream stays open
  while the frontend collects the answer and POSTs it to /api/chat/answer.
- All persistence runs with the user's Supabase access token (RLS-enforced).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from viettravel.agent.memory import ConversationMemory
from viettravel.agent.supervisor import SupervisorAgent
from viettravel.protocol.events import AskUser, serialize_event
from viettravel.storage.models import ChatMessage, ChatSession, SavedPlan
from viettravel.storage.supabase_repo import SupabaseRepository

from .deps import RequestUser, get_request_user

router = APIRouter()


class UserSessionStore:
    """Sync SessionManager backed by Supabase (supabase-py calls are blocking).
    Satisfies SupervisorAgent's sync save_plan/save_chat_session contract."""

    def __init__(self, access_token: str, user_id: str) -> None:
        self._repo = SupabaseRepository(access_token)
        self._user_id = user_id

    def save_chat_session(self, session: ChatSession) -> None:
        c = self._repo._client()
        row = {
            "user_id": session.user_id or self._user_id,
            "trip_id": session.trip_id,
            "messages": [m.model_dump() for m in session.messages],
            "updated_at": "now()",
        }
        if session.id:
            c.table("chat_sessions").update(row).eq("id", session.id).execute()
        else:
            c.table("chat_sessions").insert(row).execute()

    def load_session(self, session_id: str) -> ChatSession | None:
        c = self._repo._client()
        resp = c.table("chat_sessions").select("*").eq("id", session_id).execute()
        if not resp.data:
            return None
        r = resp.data[0]
        return ChatSession(
            id=r["id"],
            user_id=r["user_id"],
            trip_id=r.get("trip_id"),
            messages=[ChatMessage(**m) for m in (r.get("messages") or [])],
        )

    def save_plan(self, plan: SavedPlan) -> SavedPlan:
        c = self._repo._client()
        row = {"trip_id": plan.trip_id, "version": plan.version, "payload": plan.payload}
        data = c.table("plans").insert(row).execute().data[0]
        plan.id = data["id"]
        return plan


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    trip_id: str | None = None


class AnswerRequest(BaseModel):
    session_id: str
    question_id: str
    answer: str


# Pending ask_user answers per active chat turn.
_pending_answers: dict[str, dict[str, asyncio.Future[str]]] = {}


async def _web_ask_user(session_key: str, event: AskUser) -> str:
    fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    _pending_answers.setdefault(session_key, {})[event.question_id] = fut
    try:
        return await asyncio.wait_for(fut, timeout=300)
    finally:
        _pending_answers.get(session_key, {}).pop(event.question_id, None)


@router.post("/api/chat")
async def chat(req: ChatRequest, user: RequestUser = Depends(get_request_user)) -> StreamingResponse:
    store = UserSessionStore(user.access_token, user.user_id)
    memory = ConversationMemory()
    session_id = req.session_id or ""

    if session_id:
        try:
            existing = await asyncio.to_thread(store.load_session, session_id)
        except Exception:
            existing = None
        if existing is not None:
            memory.load_from_session(existing)

    async def ask_callback(event: AskUser) -> str:
        return await _web_ask_user(session_id, event)

    trip_repo = SupabaseRepository(user.access_token)
    agent = SupervisorAgent(
        memory=memory,
        sessions=store,
        ask_user_callback=ask_callback,
        trips=trip_repo,
        active_trip_id=req.trip_id,
    )
    new_session_id = session_id or uuid.uuid4().hex

    async def stream() -> AsyncGenerator[str, None]:
        # First frame tells the client which session this conversation lives in.
        yield f"data: {json.dumps({'type': 'session', 'session_id': new_session_id}, ensure_ascii=False)}\n\n"
        try:
            async for event in agent.chat(req.message):
                payload = json.dumps(serialize_event(event), ensure_ascii=False)
                yield f"data: {payload}\n\n"
        except Exception as exc:  # noqa: BLE001
            yield f"data: {json.dumps({'type': 'error', 'code': 'server_error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    headers = {"X-Session-Id": new_session_id, "Cache-Control": "no-cache"}
    return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)


@router.post("/api/chat/answer")
async def answer(req: AnswerRequest) -> dict[str, Any]:
    futures = _pending_answers.get(req.session_id, {})
    fut = futures.get(req.question_id)
    if fut is None or fut.done():
        raise HTTPException(status_code=404, detail="No pending question with that id")
    fut.set_result(req.answer)
    return {"ok": True}
