"""Supabase-backed repository. All queries run with the user's access token
so RLS enforces multi-tenant isolation server-side."""

from __future__ import annotations

import time

from supabase import Client, create_client

from viettravel.auth import session as auth_session
from viettravel.config import get_settings
from viettravel.storage.base import Repository
from viettravel.storage.models import (
    ChatMessage,
    ChatSession,
    Expense,
    RoutePlan,
    SavedPlan,
    Trip,
    TripUpdate,
)


def _client_for_user(access_token: str | None = None) -> Client:
    s = get_settings()
    if not access_token:
        sess = auth_session.current_session()
        if not sess:
            raise PermissionError("Not logged in")
        access_token = sess.access_token
    client = create_client(s.supabase_url, s.supabase_anon_key)
    client.postgrest.auth(access_token)
    return client


class SupabaseRepository(Repository):
    """Repository bound to one user's access token (RLS-enforced).
    Construct with access_token=None to use the CLI login cache instead."""

    def __init__(self, access_token: str | None = None) -> None:
        self._token = access_token

    def _client(self) -> Client:
        return _client_for_user(self._token)

    async def create_trip(self, trip: Trip) -> Trip:
        c = self._client()
        row = {
            "title": trip.title,
            "destination": trip.destination,
            "status": trip.status,
            "start_date": trip.start_date,
            "end_date": trip.end_date,
            "followed": trip.followed,
            "budget": trip.budget,
            "notes": trip.notes,
        }
        resp = c.table("trips").insert(row).execute()
        data = resp.data[0]
        return Trip(**{**trip.model_dump(), **data})

    async def get_trip(self, trip_id: str) -> Trip | None:
        c = self._client()
        resp = c.table("trips").select("*").eq("id", trip_id).execute()
        return Trip(**resp.data[0]) if resp.data else None

    async def list_trips(self) -> list[Trip]:
        c = self._client()
        resp = c.table("trips").select("*").order("created_at", desc=True).execute()
        return [Trip(**r) for r in resp.data]

    async def update_trip(self, trip_id: str, patch: TripUpdate) -> Trip | None:
        c = self._client()
        row = {k: v for k, v in patch.model_dump().items() if v is not None}
        if not row:
            return await self.get_trip(trip_id)
        resp = c.table("trips").update(row).eq("id", trip_id).execute()
        return Trip(**resp.data[0]) if resp.data else None

    async def delete_trip(self, trip_id: str) -> bool:
        c = self._client()
        resp = c.table("trips").delete().eq("id", trip_id).execute()
        return bool(resp.data)

    # -------------------------------------------------------------- expenses

    async def add_expense(self, expense: Expense) -> Expense:
        c = self._client()
        row = {
            "trip_id": expense.trip_id,
            "location": expense.location,
            "description": expense.description,
            "amount": expense.amount,
            "category": expense.category,
            "spent_at": expense.spent_at,
        }
        data = c.table("expenses").insert(row).execute().data[0]
        return Expense(**data)

    async def list_expenses(self, trip_id: str) -> list[Expense]:
        c = self._client()
        resp = (
            c.table("expenses")
            .select("*")
            .eq("trip_id", trip_id)
            .order("spent_at", desc=False)
            .execute()
        )
        return [Expense(**r) for r in resp.data]

    async def update_expense(self, expense_id: str, patch: dict) -> Expense | None:
        c = self._client()
        allowed = {"location", "description", "amount", "category", "spent_at"}
        row = {k: v for k, v in patch.items() if k in allowed and v is not None}
        if not row:
            return None
        resp = c.table("expenses").update(row).eq("id", expense_id).execute()
        return Expense(**resp.data[0]) if resp.data else None

    async def delete_expense(self, expense_id: str) -> bool:
        c = self._client()
        resp = c.table("expenses").delete().eq("id", expense_id).execute()
        return bool(resp.data)

    @staticmethod
    def _totals(expenses: list[Expense]) -> dict[str, float]:
        by_loc: dict[str, float] = {}
        for e in expenses:
            key = e.location or "unassigned"
            by_loc[key] = round(by_loc.get(key, 0.0) + e.amount, 2)
        return dict(sorted(by_loc.items(), key=lambda kv: -kv[1]))

    # ----------------------------------------------------------- route plans

    @staticmethod
    def _route_plan_row(plan: RoutePlan) -> dict:
        """Columns for an upsert. Nulls are written, not dropped: a saved plan
        is a full replacement, so clearing an origin has to actually clear it."""
        dumped = plan.model_dump(mode="json")
        return {k: v for k, v in dumped.items() if k not in ("id", "user_id", "trip_id")}

    async def get_route_plan(self, trip_id: str) -> RoutePlan | None:
        c = self._client()
        resp = c.table("route_plans").select("*").eq("trip_id", trip_id).limit(1).execute()
        return RoutePlan(**resp.data[0]) if resp.data else None

    async def list_route_plans(self) -> list[RoutePlan]:
        c = self._client()
        resp = (
            c.table("route_plans")
            .select("*")
            .order("updated_at", desc=True)
            .limit(50)
            .execute()
        )
        return [RoutePlan(**r) for r in resp.data]

    async def upsert_route_plan(self, plan: RoutePlan) -> RoutePlan:
        """One route plan per trip: update in place when one already exists."""
        c = self._client()
        row = self._route_plan_row(plan)
        row["trip_id"] = plan.trip_id

        existing = await self.get_route_plan(plan.trip_id) if plan.trip_id else None
        if existing is not None:
            resp = c.table("route_plans").update(row).eq("id", existing.id).execute()
        else:
            resp = c.table("route_plans").insert(row).execute()
        return RoutePlan(**resp.data[0]) if resp.data else plan

    async def delete_route_plan(self, trip_id: str) -> bool:
        c = self._client()
        resp = c.table("route_plans").delete().eq("trip_id", trip_id).execute()
        return bool(resp.data)

    async def save_plan(self, plan: SavedPlan) -> SavedPlan:
        c = self._client()
        row = {
            "trip_id": plan.trip_id,
            "version": plan.version,
            "payload": plan.payload,
        }
        resp = c.table("plans").insert(row).execute()
        data = resp.data[0]
        return SavedPlan(
            id=data["id"],
            trip_id=data.get("trip_id"),
            user_id=data["user_id"],
            version=data["version"],
            payload=data["payload"],
            created_at=time.time(),
        )

    def list_plans(self) -> list[SavedPlan]:
        c = self._client()
        resp = c.table("plans").select("*").order("created_at", desc=True).limit(50).execute()
        return [
            SavedPlan(
                id=r["id"],
                trip_id=r.get("trip_id"),
                user_id=r["user_id"],
                version=r["version"],
                payload=r["payload"],
                created_at=0.0,
            )
            for r in resp.data
        ]

    def get_plan(self, plan_id: str) -> SavedPlan | None:
        c = self._client()
        resp = c.table("plans").select("*").eq("id", plan_id).execute()
        if not resp.data:
            return None
        r = resp.data[0]
        return SavedPlan(
            id=r["id"],
            trip_id=r.get("trip_id"),
            user_id=r["user_id"],
            version=r["version"],
            payload=r["payload"],
            created_at=0.0,
        )

    async def upsert_chat_session(self, session: ChatSession) -> ChatSession:
        c = self._client()
        row = {
            "messages": [m.model_dump() for m in session.messages],
        }
        if session.id:
            c.table("chat_sessions").update(row).eq("id", session.id).execute()
            return session
        resp = c.table("chat_sessions").insert(row).execute()
        data = resp.data[0]
        return ChatSession(id=data["id"], user_id=data["user_id"], messages=session.messages)

    async def get_chat_session(self, session_id: str) -> ChatSession | None:
        c = self._client()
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

