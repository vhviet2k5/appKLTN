"""Conversation memory: message history + optional Supabase persistence."""

from __future__ import annotations

import uuid
from typing import Any

from viettravel.storage.models import ChatMessage, ChatSession


class ConversationMemory:
    def __init__(self, session_id: str | None = None, max_messages: int = 60) -> None:
        self.session_id = session_id or str(uuid.uuid4())
        self._messages: list[dict[str, Any]] = []
        self.max_messages = max_messages

    @property
    def messages(self) -> list[dict[str, Any]]:
        return self._messages

    def add(self, role: str, content: Any) -> None:
        self._messages.append({"role": role, "content": content})
        # keep system-free window bounded (trim oldest non-system pairs)
        while len(self._messages) > self.max_messages:
            if self._messages and self._messages[0]["role"] == "system":
                self._messages.pop(1)
            elif self._messages:
                self._messages.pop(0)

    def load_from_session(self, session: ChatSession) -> None:
        self.session_id = session.id or self.session_id
        self._messages = [m.model_dump() for m in session.messages]

    def to_chat_session(self, user_id: str) -> ChatSession:
        return ChatSession(
            id=self.session_id,
            user_id=user_id,
            messages=[ChatMessage(**m) for m in self._messages],
        )
