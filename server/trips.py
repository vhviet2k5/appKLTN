"""Trip + expense REST endpoints (token-authed, user-scoped)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from viettravel.storage.models import Expense, Trip, TripUpdate
from viettravel.storage.sqlite_repo import SQLiteRepository

from .deps import RequestUser, get_request_user

router = APIRouter(prefix="/api")


def _repo(user: RequestUser) -> SQLiteRepository:
    return SQLiteRepository(user.user_id)


async def _trip_or_404(repo: SQLiteRepository, trip_id: str) -> Trip:
    trip = await repo.get_trip(trip_id)
    if trip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trip not found")
    return trip


class TripCreate(BaseModel):
    title: str
    destination: str | None = None
    status: str = "draft"
    start_date: str | None = None
    end_date: str | None = None
    budget: float | None = None
    notes: str | None = None


class TripPatch(BaseModel):
    title: str | None = None
    destination: str | None = None
    status: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    followed: bool | None = None
    budget: float | None = None
    notes: str | None = None


class ExpenseCreate(BaseModel):
    location: str = ""
    description: str = ""
    amount: float = Field(gt=0)
    category: str = "other"
    spent_at: str | None = None


class ExpensePatch(BaseModel):
    location: str | None = None
    description: str | None = None
    amount: float | None = Field(default=None, gt=0)
    category: str | None = None
    spent_at: str | None = None


@router.get("/trips")
async def list_trips(user: RequestUser = Depends(get_request_user)) -> list[dict[str, Any]]:
    repo = _repo(user)
    # Legacy orphan plans get a trip so My Trips is the single source of truth.
    await repo.backfill_plan_trips()
    trips = await repo.list_trips()
    return [t.model_dump() for t in trips]


@router.post("/trips", status_code=201)
async def create_trip(body: TripCreate, user: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    trip = await _repo(user).create_trip(
        Trip(
            title=body.title,
            destination=body.destination,
            status=body.status,
            start_date=body.start_date,
            end_date=body.end_date,
            budget=body.budget,
            notes=body.notes,
        )
    )
    return trip.model_dump()


@router.get("/trips/{trip_id}")
async def get_trip(trip_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    repo = _repo(user)
    trip = await _trip_or_404(repo, trip_id)
    expenses = await repo.list_expenses(trip_id)
    plans = [p for p in repo.list_plans() if p.trip_id == trip_id]
    latest_plan = plans[0].payload if plans else None
    totals = SQLiteRepository._totals(expenses)  # noqa: SLF001
    return {
        "trip": trip.model_dump(),
        "latest_plan": latest_plan,
        "expenses": [e.model_dump() for e in expenses],
        "totals_by_location": totals,
        "total_spent": round(sum(e.amount for e in expenses), 2),
    }


@router.patch("/trips/{trip_id}")
async def update_trip(
    trip_id: str, body: TripPatch, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    patch = TripUpdate(**body.model_dump(exclude_unset=True))
    trip = await repo.update_trip(trip_id, patch)
    if trip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trip not found")
    return trip.model_dump()


@router.delete("/trips/{trip_id}")
async def delete_trip(trip_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, bool]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    return {"deleted": await repo.delete_trip(trip_id)}


@router.post("/trips/{trip_id}/follow")
async def toggle_follow(trip_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    repo = _repo(user)
    trip = await _trip_or_404(repo, trip_id)
    updated = await repo.update_trip(trip_id, TripUpdate(followed=not trip.followed))
    return {"followed": bool(updated and updated.followed)}


@router.post("/trips/{trip_id}/expenses", status_code=201)
async def add_expense(
    trip_id: str, body: ExpenseCreate, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    expense = await repo.add_expense(Expense(trip_id=trip_id, **body.model_dump()))
    return expense.model_dump()


@router.get("/trips/{trip_id}/expenses")
async def list_expenses(trip_id: str, user: RequestUser = Depends(get_request_user)) -> list[dict[str, Any]]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    expenses = await repo.list_expenses(trip_id)
    return [e.model_dump() for e in expenses]


@router.patch("/expenses/{expense_id}")
async def update_expense(
    expense_id: str, body: ExpensePatch, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    patch = body.model_dump(exclude_unset=True)
    expense = await _repo(user).update_expense(expense_id, patch)
    if expense is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Expense not found")
    return expense.model_dump()


@router.delete("/expenses/{expense_id}")
async def delete_expense(expense_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, bool]:
    return {"deleted": await _repo(user).delete_expense(expense_id)}


@router.get("/plans")
async def list_plans(user: RequestUser = Depends(get_request_user)) -> list[dict[str, Any]]:
    """Saved agent itineraries, newest first."""
    plans = _repo(user).list_plans()
    out = []
    for p in plans:
        row = p.model_dump(mode="json")
        row["created_at"] = (
            datetime.fromtimestamp(p.created_at, tz=timezone.utc).isoformat()
            if p.created_at
            else None
        )
        out.append(row)
    return out
