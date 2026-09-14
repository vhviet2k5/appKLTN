"""SQLite-backed repository: a local file database, user-scoped by query.

Replaces the Supabase/Postgres backend. There is no RLS here - every method
filters by the user_id the repository was constructed with, so one instance
can only ever touch one account's rows. The schema is created automatically
on first use (no migration files, no old data to carry over).
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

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

SCHEMA = """
create table if not exists users (
    id text primary key,
    email text not null unique,
    password_hash text not null,
    is_admin integer not null default 0,
    created_at real not null
);
create table if not exists auth_tokens (
    token text primary key,
    user_id text not null references users(id) on delete cascade,
    created_at real not null,
    expires_at real not null
);
create table if not exists trips (
    id text primary key,
    user_id text not null,
    title text not null,
    destination text,
    status text not null default 'draft',
    start_date text,
    end_date text,
    followed integer not null default 0,
    budget real,
    notes text,
    created_at real not null
);
create index if not exists idx_trips_user on trips(user_id, created_at);
create table if not exists expenses (
    id text primary key,
    user_id text not null,
    trip_id text not null,
    location text not null default '',
    description text not null default '',
    amount real not null,
    category text not null default 'other',
    spent_at text,
    created_at real not null
);
create index if not exists idx_expenses_trip on expenses(user_id, trip_id);
create table if not exists plans (
    id text primary key,
    user_id text not null,
    trip_id text,
    version integer not null default 1,
    payload text not null,
    created_at real not null
);
create table if not exists route_plans (
    id text primary key,
    user_id text not null,
    trip_id text unique,
    name text not null default '',
    origin text,
    destination text,
    stops text not null default '[]',
    geometry text not null default '[]',
    geometry_source text not null default 'osrm',
    corridor_km real not null default 15.0,
    total_distance_km real,
    total_duration_min real,
    optimize_order integer not null default 0,
    updated_at real not null
);
create table if not exists chat_sessions (
    id text primary key,
    user_id text not null,
    trip_id text,
    messages text not null default '[]',
    updated_at real not null
);
create table if not exists tool_idempotency (
    user_id text not null,
    tool text not null,
    key text not null,
    result text not null,
    created_at real not null,
    primary key (user_id, tool, key)
);
create table if not exists approval_log (
    id text primary key,
    user_id text not null,
    session_id text not null,
    turn_id text not null,
    tool text not null,
    args_json text not null default '{}',
    args_hash text not null default '',
    effect text not null default '',
    decision text not null default 'pending',
    feedback text not null default '',
    requested_at real not null,
    decided_at real
);
create index if not exists idx_approvals_session on approval_log(user_id, session_id);
create table if not exists place_meta (
    -- Admin-curated extras for catalog places: images, tags, description.
    -- Global content shared by every account, so unlike the tables above
    -- there is no user_id here.
    place_id text primary key,
    description text not null default '',
    tags text not null default '[]',
    images text not null default '[]',
    updated_at real not null,
    updated_by text not null default ''
);
create table if not exists app_settings (
    -- Admin-controlled runtime settings (see get_setting/set_setting).
    key text primary key,
    value text not null
);
"""

_initialized = False


def _migrate(conn: sqlite3.Connection) -> None:
    """Lightweight migrations for databases created before a column existed.

    `create table if not exists` cannot add columns to an existing table, and
    this project deliberately has no migration files - so new columns land
    here as idempotent ALTERs.
    """
    user_columns = {row["name"] for row in conn.execute("pragma table_info(users)")}
    if "is_admin" not in user_columns:
        conn.execute("alter table users add column is_admin integer not null default 0")


def db_path() -> Path:
    path = Path(get_settings().database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    """Open a connection; the schema is guaranteed (created once per process)."""
    global _initialized
    conn = sqlite3.connect(db_path(), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma journal_mode = wal")
    conn.execute("pragma foreign_keys = on")
    if not _initialized:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()
        _initialized = True
    return conn


def get_setting(key: str, default: str = "") -> str:
    """Read one app-wide setting (table app_settings)."""
    with closing(connect()) as conn:
        row = conn.execute(
            "select value from app_settings where key = ?", (key,)
        ).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with closing(connect()) as conn, conn:
        conn.execute(
            "insert into app_settings (key, value) values (?, ?) "
            "on conflict(key) do update set value = excluded.value",
            (key, value),
        )


def _trip_from_row(r: sqlite3.Row) -> Trip:
    return Trip(
        id=r["id"],
        user_id=r["user_id"],
        title=r["title"],
        destination=r["destination"],
        status=r["status"],
        start_date=r["start_date"],
        end_date=r["end_date"],
        followed=bool(r["followed"]),
        budget=r["budget"],
        notes=r["notes"],
    )


def _expense_from_row(r: sqlite3.Row) -> Expense:
    return Expense(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        location=r["location"],
        description=r["description"],
        amount=r["amount"],
        category=r["category"],
        spent_at=r["spent_at"],
    )


def _plan_from_row(r: sqlite3.Row) -> SavedPlan:
    return SavedPlan(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        version=r["version"],
        payload=json.loads(r["payload"]),
        created_at=r["created_at"],
    )


def _route_plan_from_row(r: sqlite3.Row) -> RoutePlan:
    return RoutePlan(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        name=r["name"],
        origin=json.loads(r["origin"]) if r["origin"] else None,
        destination=json.loads(r["destination"]) if r["destination"] else None,
        stops=json.loads(r["stops"]),
        geometry=json.loads(r["geometry"]),
        geometry_source=r["geometry_source"],
        corridor_km=r["corridor_km"],
        total_distance_km=r["total_distance_km"],
        total_duration_min=r["total_duration_min"],
        optimize_order=bool(r["optimize_order"]),
    )


def _chat_session_from_row(r: sqlite3.Row) -> ChatSession:
    return ChatSession(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        messages=[ChatMessage(**m) for m in json.loads(r["messages"])],
    )


class SQLiteRepository(Repository):
    """Repository scoped to one user's rows (the RLS replacement).
    Every query filters by user_id, so cross-account access is impossible."""

    def __init__(self, user_id: str) -> None:
        if not user_id:
            raise PermissionError("SQLiteRepository requires a user id")
        self._user_id = user_id

    # ---------------------------------------------------------------- trips

    async def create_trip(self, trip: Trip) -> Trip:
        trip_id = uuid.uuid4().hex
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into trips (id, user_id, title, destination, status,
                                   start_date, end_date, followed, budget, notes, created_at)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trip_id,
                    self._user_id,
                    trip.title,
                    trip.destination,
                    trip.status,
                    trip.start_date,
                    trip.end_date,
                    int(trip.followed),
                    trip.budget,
                    trip.notes,
                    time.time(),
                ),
            )
        return trip.model_copy(update={"id": trip_id, "user_id": self._user_id})

    async def get_trip(self, trip_id: str) -> Trip | None:
        with closing(connect()) as conn:
            row = conn.execute(
                "select * from trips where id = ? and user_id = ?",
                (trip_id, self._user_id),
            ).fetchone()
        return _trip_from_row(row) if row else None

    async def list_trips(self) -> list[Trip]:
        with closing(connect()) as conn:
            rows = conn.execute(
                "select * from trips where user_id = ? order by created_at desc",
                (self._user_id,),
            ).fetchall()
        return [_trip_from_row(r) for r in rows]

    async def update_trip(self, trip_id: str, patch: TripUpdate) -> Trip | None:
        fields = {k: v for k, v in patch.model_dump().items() if v is not None}
        if "followed" in fields:
            fields["followed"] = int(fields["followed"])
        if not fields:
            return await self.get_trip(trip_id)
        sets = ", ".join(f"{k} = ?" for k in fields)
        params = [*fields.values(), trip_id, self._user_id]
        with closing(connect()) as conn, conn:
            cur = conn.execute(f"update trips set {sets} where id = ? and user_id = ?", params)
            if cur.rowcount == 0:
                return None
        return await self.get_trip(trip_id)

    async def delete_trip(self, trip_id: str) -> bool:
        with closing(connect()) as conn, conn:
            # The UI's delete confirm promises plans and cost notes go too.
            conn.execute("delete from plans where trip_id = ? and user_id = ?", (trip_id, self._user_id))
            conn.execute("delete from expenses where trip_id = ? and user_id = ?", (trip_id, self._user_id))
            cur = conn.execute(
                "delete from trips where id = ? and user_id = ?", (trip_id, self._user_id)
            )
        return cur.rowcount > 0

    async def backfill_plan_trips(self) -> int:
        """Give every trip-less saved plan its own trip, so plans always show
        up in My Trips. Legacy plans were saved without trips when a chat had
        no trip context. Idempotent: only NULL-trip plans are touched."""
        with closing(connect()) as conn:
            rows = conn.execute(
                "select id, payload, created_at from plans where user_id = ? and trip_id is null",
                (self._user_id,),
            ).fetchall()
        linked = 0
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except (ValueError, TypeError):
                payload = {}
            destination = payload.get("destination") or None
            title = payload.get("title") or (f"Chuyến đi {destination}" if destination else "Kế hoạch từ trợ lý")
            trip_id = uuid.uuid4().hex
            with closing(connect()) as conn, conn:
                conn.execute(
                    """
                    insert into trips (id, user_id, title, destination, status,
                                       start_date, end_date, followed, budget, notes, created_at)
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (trip_id, self._user_id, title, destination, "planning",
                     None, None, 0, None, None, row["created_at"]),
                )
                conn.execute(
                    "update plans set trip_id = ? where id = ? and user_id = ?",
                    (trip_id, row["id"], self._user_id),
                )
            linked += 1
        return linked

    # -------------------------------------------------------------- expenses

    async def add_expense(self, expense: Expense) -> Expense:
        expense_id = uuid.uuid4().hex
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into expenses (id, user_id, trip_id, location, description,
                                      amount, category, spent_at, created_at)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    expense_id,
                    self._user_id,
                    expense.trip_id,
                    expense.location,
                    expense.description,
                    expense.amount,
                    expense.category,
                    expense.spent_at,
                    time.time(),
                ),
            )
        return expense.model_copy(update={"id": expense_id, "user_id": self._user_id})

    async def list_expenses(self, trip_id: str) -> list[Expense]:
        with closing(connect()) as conn:
            rows = conn.execute(
                """
                select * from expenses
                where user_id = ? and trip_id = ?
                order by (spent_at is null), spent_at, created_at
                """,
                (self._user_id, trip_id),
            ).fetchall()
        return [_expense_from_row(r) for r in rows]

    async def update_expense(self, expense_id: str, patch: dict) -> Expense | None:
        allowed = {"location", "description", "amount", "category", "spent_at"}
        fields = {k: v for k, v in patch.items() if k in allowed and v is not None}
        if not fields:
            return None
        sets = ", ".join(f"{k} = ?" for k in fields)
        params = [*fields.values(), expense_id, self._user_id]
        with closing(connect()) as conn, conn:
            cur = conn.execute(
                f"update expenses set {sets} where id = ? and user_id = ?", params
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "select * from expenses where id = ? and user_id = ?",
                (expense_id, self._user_id),
            ).fetchone()
        return _expense_from_row(row) if row else None

    async def delete_expense(self, expense_id: str) -> bool:
        with closing(connect()) as conn, conn:
            cur = conn.execute(
                "delete from expenses where id = ? and user_id = ?",
                (expense_id, self._user_id),
            )
        return cur.rowcount > 0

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
        """JSON columns for an upsert. Nulls are written, not dropped: a saved
        plan is a full replacement, so clearing an origin has to clear it."""
        dumped = plan.model_dump(mode="json")
        for key in ("origin", "destination", "stops", "geometry"):
            dumped[key] = json.dumps(dumped[key])
        dumped["optimize_order"] = int(plan.optimize_order)
        return {k: v for k, v in dumped.items() if k not in ("id", "user_id", "trip_id")}

    async def get_route_plan(self, trip_id: str) -> RoutePlan | None:
        with closing(connect()) as conn:
            row = conn.execute(
                "select * from route_plans where trip_id = ? and user_id = ? limit 1",
                (trip_id, self._user_id),
            ).fetchone()
        return _route_plan_from_row(row) if row else None

    async def list_route_plans(self) -> list[RoutePlan]:
        with closing(connect()) as conn:
            rows = conn.execute(
                """
                select * from route_plans where user_id = ?
                order by updated_at desc limit 50
                """,
                (self._user_id,),
            ).fetchall()
        return [_route_plan_from_row(r) for r in rows]

    async def upsert_route_plan(self, plan: RoutePlan) -> RoutePlan:
        """One route plan per trip: update in place when one already exists."""
        row = self._route_plan_row(plan)
        with closing(connect()) as conn, conn:
            existing = None
            if plan.trip_id:
                existing = conn.execute(
                    "select id from route_plans where trip_id = ? and user_id = ?",
                    (plan.trip_id, self._user_id),
                ).fetchone()
            if existing is not None:
                sets = ", ".join(f"{k} = ?" for k in row)
                conn.execute(
                    f"update route_plans set {sets}, updated_at = ? where id = ?",
                    [*row.values(), time.time(), existing["id"]],
                )
                plan_id = existing["id"]
            else:
                plan_id = uuid.uuid4().hex
                row["updated_at"] = time.time()
                cols = ", ".join(("id", "user_id", "trip_id", *row))
                marks = ", ".join("?" for _ in range(3 + len(row)))
                conn.execute(
                    f"insert into route_plans ({cols}) values ({marks})",
                    [plan_id, self._user_id, plan.trip_id, *row.values()],
                )
            fresh = conn.execute(
                "select * from route_plans where id = ?", (plan_id,)
            ).fetchone()
        return _route_plan_from_row(fresh) if fresh else plan

    async def delete_route_plan(self, trip_id: str) -> bool:
        with closing(connect()) as conn, conn:
            cur = conn.execute(
                "delete from route_plans where trip_id = ? and user_id = ?",
                (trip_id, self._user_id),
            )
        return cur.rowcount > 0

    # ----------------------------------------------------------------- plans

    async def save_plan(self, plan: SavedPlan) -> SavedPlan:
        return self.save_plan_sync(plan)

    def save_plan_sync(self, plan: SavedPlan) -> SavedPlan:
        plan_id = plan.id or uuid.uuid4().hex
        created_at = plan.created_at or time.time()
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into plans (id, user_id, trip_id, version, payload, created_at)
                values (?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id,
                    self._user_id,
                    plan.trip_id,
                    plan.version,
                    json.dumps(plan.payload, ensure_ascii=False),
                    created_at,
                ),
            )
        return plan.model_copy(update={"id": plan_id, "user_id": self._user_id, "created_at": created_at})

    def list_plans(self) -> list[SavedPlan]:
        with closing(connect()) as conn:
            rows = conn.execute(
                "select * from plans where user_id = ? order by created_at desc limit 50",
                (self._user_id,),
            ).fetchall()
        return [_plan_from_row(r) for r in rows]

    def get_plan(self, plan_id: str) -> SavedPlan | None:
        with closing(connect()) as conn:
            row = conn.execute(
                "select * from plans where id = ? and user_id = ?",
                (plan_id, self._user_id),
            ).fetchone()
        return _plan_from_row(row) if row else None

    # ---------------------------------------------------------- chat sessions

    async def upsert_chat_session(self, session: ChatSession) -> ChatSession:
        return self.save_chat_session_sync(session)

    async def get_chat_session(self, session_id: str) -> ChatSession | None:
        return self.load_chat_session_sync(session_id)

    def save_chat_session_sync(self, session: ChatSession) -> ChatSession:
        session_id = session.id or uuid.uuid4().hex
        messages = json.dumps(
            [m.model_dump(mode="json") for m in session.messages], ensure_ascii=False
        )
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into chat_sessions (id, user_id, trip_id, messages, updated_at)
                values (?, ?, ?, ?, ?)
                on conflict(id) do update set
                    trip_id = excluded.trip_id,
                    messages = excluded.messages,
                    updated_at = excluded.updated_at
                """,
                (session_id, self._user_id, session.trip_id, messages, time.time()),
            )
        return session.model_copy(update={"id": session_id, "user_id": self._user_id})

    def load_chat_session_sync(self, session_id: str) -> ChatSession | None:
        with closing(connect()) as conn:
            row = conn.execute(
                "select * from chat_sessions where id = ? and user_id = ?",
                (session_id, self._user_id),
            ).fetchone()
        return _chat_session_from_row(row) if row else None

    def list_chat_sessions_sync(self, limit: int = 50) -> list[dict]:
        """Session metadata, newest first. Title is the first user message."""
        with closing(connect()) as conn:
            rows = conn.execute(
                """
                select id, trip_id, messages, updated_at from chat_sessions
                where user_id = ? order by updated_at desc limit ?
                """,
                (self._user_id, limit),
            ).fetchall()
        out = []
        for r in rows:
            try:
                msgs = json.loads(r["messages"])
            except (ValueError, TypeError):
                msgs = []
            title = next(
                (
                    m.get("content")
                    for m in msgs
                    if m.get("role") == "user" and isinstance(m.get("content"), str) and m["content"].strip()
                ),
                "",
            )
            out.append(
                {
                    "id": r["id"],
                    "trip_id": r["trip_id"],
                    "updated_at": r["updated_at"],
                    "title": title.strip()[:80],
                }
            )
        return out

    async def list_chat_sessions(self, limit: int = 50) -> list[dict]:
        return self.list_chat_sessions_sync(limit)

    # ------------------------------------------------------------ idempotency

    async def get_idempotent_result(self, tool: str, key: str) -> dict | None:
        """Prior result for a (tool, idempotency key) pair, or None (01-tools D10)."""
        with closing(connect()) as conn:
            row = conn.execute(
                "select result from tool_idempotency where user_id = ? and tool = ? and key = ?",
                (self._user_id, tool, key),
            ).fetchone()
        return json.loads(row["result"]) if row else None

    async def save_idempotent_result(self, tool: str, key: str, result: dict) -> None:
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into tool_idempotency (user_id, tool, key, result, created_at)
                values (?, ?, ?, ?, ?)
                on conflict(user_id, tool, key) do nothing
                """,
                (self._user_id, tool, key, json.dumps(result, ensure_ascii=False), time.time()),
            )

    # ------------------------------------------------------- approval ledger

    async def record_approval(self, rec) -> None:
        """Insert, or update by approval id (approval_log is append-only in
        spirit: decisions change the row, rows are never deleted before
        APPROVAL_LOG_DAYS)."""
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into approval_log (id, user_id, session_id, turn_id, tool,
                                          args_json, args_hash, effect, decision,
                                          feedback, requested_at, decided_at)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(id) do update set
                    decision = excluded.decision,
                    feedback = excluded.feedback,
                    decided_at = excluded.decided_at
                """,
                (
                    rec.approval_id, self._user_id, rec.session_id, rec.turn_id,
                    rec.tool, json.dumps(rec.args, ensure_ascii=False), rec.args_hash,
                    rec.effect, rec.decision, rec.feedback, rec.requested_at, rec.decided_at,
                ),
            )

    def _approval_from_row(self, r: sqlite3.Row):
        from viettravel.agent.approvals import ApprovalRecord

        return ApprovalRecord(
            approval_id=r["id"],
            session_id=r["session_id"],
            turn_id=r["turn_id"],
            tool=r["tool"],
            args=json.loads(r["args_json"]),
            args_hash=r["args_hash"],
            effect=r["effect"],
            decision=r["decision"],
            feedback=r["feedback"],
            requested_at=r["requested_at"],
            decided_at=r["decided_at"],
        )

    async def get_approval(self, approval_id: str):
        with closing(connect()) as conn:
            row = conn.execute(
                "select * from approval_log where id = ? and user_id = ?",
                (approval_id, self._user_id),
            ).fetchone()
        return self._approval_from_row(row) if row else None

    async def find_approval_decision(self, session_id: str, turn_id: str, tool: str, hash_: str):
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select * from approval_log
                where user_id = ? and session_id = ? and tool = ? and args_hash = ?
                  and decision != 'pending'
                order by requested_at desc limit 1
                """,
                (self._user_id, session_id, tool, hash_),
            ).fetchone()
        return self._approval_from_row(row) if row else None

    async def count_approval_denials(self, session_id: str, tool: str) -> int:
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select count(*) as n from approval_log
                where user_id = ? and session_id = ? and tool = ?
                  and decision in ('rejected', 'cancelled')
                """,
                (self._user_id, session_id, tool),
            ).fetchone()
        return int(row["n"]) if row else 0

    async def pending_approval_for_session(self, session_id: str):
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select * from approval_log
                where user_id = ? and session_id = ? and decision = 'pending'
                order by requested_at desc limit 1
                """,
                (self._user_id, session_id),
            ).fetchone()
        return self._approval_from_row(row) if row else None

    # ------------------------------------------------------- retention (03-D12)

    async def cleanup_expired(self, session_ttl_days: int, approval_ttl_days: int) -> int:
        """Delete expired chat sessions and old approval records. Returns the
        number of rows removed; runs at server/CLI start."""
        cutoff_sessions = time.time() - session_ttl_days * 86_400
        cutoff_approvals = time.time() - approval_ttl_days * 86_400
        removed = 0
        with closing(connect()) as conn, conn:
            if session_ttl_days > 0:
                cur = conn.execute(
                    "delete from chat_sessions where user_id = ? and updated_at < ?",
                    (self._user_id, cutoff_sessions),
                )
                removed += cur.rowcount
            if approval_ttl_days > 0:
                cur = conn.execute(
                    """
                    delete from approval_log
                    where user_id = ? and decision != 'pending' and requested_at < ?
                    """,
                    (self._user_id, cutoff_approvals),
                )
                removed += cur.rowcount
        return removed

    async def delete_chat_session(self, session_id: str) -> bool:
        """Physical delete of one session (03-D14): the row is the only copy."""
        with closing(connect()) as conn, conn:
            cur = conn.execute(
                "delete from chat_sessions where id = ? and user_id = ?",
                (session_id, self._user_id),
            )
        return cur.rowcount > 0
