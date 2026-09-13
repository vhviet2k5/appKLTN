# Unify "Saved Plans" into "My Trips" — every agent plan becomes a Trip

Today, agent itineraries ("Saved Plans", the `plans` table) and user trips ("My Trips", the `trips` table) are separate concepts: plans created outside a trip-scoped chat are saved with `trip_id = NULL` and only appear as inert cards in a HomePage "Saved plans" section. We unify them so **every saved plan belongs to a trip** and trips are the single list in the UI.

## Backend

1. **Auto-create a trip when saving a plan without one** — `src/viettravel/agent/supervisor.py` (`_tool_build_plan`, ~line 1128):
   - If `self.active_trip_id` is `None` and the trips repo is available, create a `Trip` from the plan payload (`title` = plan title, `destination` = plan destination, `status="planning"`) via `repo.create_trip`, then save the `SavedPlan` with that `trip_id`.
   - Set `plan_card.trip_id` on the emitted card so the UI can deep-link.
   - Guarded: when no trips repo (e.g. CLI/tests), behavior is unchanged.

2. **Add `trip_id` to the PlanCard protocol** — `src/viettravel/protocol/events.py` `PlanCard` gets `trip_id: str | None = None` (already omitted from SSE when `None` due to `exclude_none` in `serialize_event`).

3. **Backfill orphan plans** — `src/viettravel/storage/sqlite_repo.py`: new `backfill_plan_trips()` that finds plans with `trip_id IS NULL`, creates a trip per plan (title/destination from payload, status `"planning"`, created_at preserved), and links it. Called from `GET /api/trips` in `server/trips.py` so legacy unlinked plans surface as trips automatically on first load.

4. **Delete cascade** — `sqlite_repo.delete_trip` also deletes the trip's plan rows, matching the existing UI confirm text ("This also removes its plans...").

## Frontend

5. **`web/src/lib/types.ts`** — `PlanCardEvent` gets `trip_id?: string | null`.

6. **`PlanCardView.tsx`** — when `event.trip_id` is present, add a "Xem chuyến đi" button that navigates to `/trips/{trip_id}` (the chat card becomes the bridge into the trip page).

7. **`HomePage.tsx`** — remove the separate "Saved plans" section and the `listPlans()` usage; the trips list is now the single home surface. Keep `GET /api/plans` on the server (API stability), just unused by the UI.

## Tests

- Extend the supervisor tests (mirroring `tests/test_supervisor_loop.py` style): `_tool_build_plan` with a trips repo creates + links a trip and sets `plan_card.trip_id`; without a repo, unchanged.
- Repo test: backfill converts orphan plans into linked trips exactly once; `delete_trip` removes its plans.

No DB migration needed: backfill is runtime, and `plans.trip_id` already exists.