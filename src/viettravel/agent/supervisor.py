"""Supervisor agent: function-calling loop orchestrating tools + sub-agents.

Emits typed protocol events (async generator) which the CLI renders and the
future web app can consume directly.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextvars import ContextVar
from datetime import date
from typing import Any, Protocol

from viettravel.agent.guardrails import InputGuard, OutputGuard
from viettravel.agent.memory import ConversationMemory
from viettravel.agent.subagents.news_agent import run_news_agent
from viettravel.agent.subagents.weather_agent import run_weather_agent
from viettravel.config import get_settings
from viettravel.i18n.translate import t
from viettravel.llm.client import get_llm
from viettravel.places import catalog
from viettravel.places.geo import places_within_corridor
from viettravel.protocol.events import (
    AgentMessage,
    AskUser,
    ErrorEvent,
    MapCard,
    PlaceRef,
    PlanCard,
    PlanDay,
    PlanStop,
    Refusal,
    RouteCard,
    RouteLeg,
    RouteStop,
    Suggestion,
    TrafficAlert,
    WeatherCard,
)
from viettravel.session.manager import SessionManager
from viettravel.storage.models import (
    Expense,
    RoutePlan,
    RouteStopRef,
    SavedPlan,
    Trip,
    TripUpdate,
)
from viettravel.tools.geocode import resolve_vietnam_location
from viettravel.tools.poi_search import search_pois
from viettravel.tools.route_planner import route_with_geometry

MAX_ITERATIONS = 15

SYSTEM_PROMPT = """You are VietTravel Agent, a friendly Vietnam travel planning assistant.
Your job: help users plan trips in Vietnam - suggest destinations and check-in spots,
check weather and crowding/traffic conditions, advise whether/when to go, build day-by-day
plans, optimize visiting routes, AND fully manage the user's trips: create, update,
follow/unfollow, delete trips and record/list/delete cost notes per location.

Rules:
1. ALWAYS use your tools for facts (weather, news/crowds, POIs, routes, trips, costs). Never invent weather data or POI names.
2. If the user's destination is vague (e.g. "a beach", "the mountains"), ask a clarifying question with `ask_user` offering concrete Vietnamese regions/options - build those options from `list_provinces`. Never guess.
3. Before finalizing a plan for specific dates: run `check_weather` AND `research_news_events`. If conditions are bad or crowded, use `suggest` to propose better dates or alternative locations, and confirm with the user before building the plan.
4. When the user approves, build the plan with `build_plan` (group stops into days). Every stop MUST carry the `lat`/`lon` you got from `search_places` - without them the plan cannot be drawn on the map. For multi-stop days, also call `optimize_route` with the day's stops.
4b. Finding places: use `search_places` first - it is instant and offline. Only fall back to `find_checkin_spots` (live OpenStreetMap, slow) when the catalog returns nothing. For "what will I pass on the way to X", use `places_along_route`.
4c. The user can also build a route by hand on the map planner. If they mention the map, "my route", or stops they picked themselves, call `get_route_plan` before saying anything about it, and use `update_route_plan` to change it rather than describing changes in prose.
5. The user may do EVERYTHING through chat: "create a trip to Da Lat", "rename my trip", "delete my Nha Trang trip", "I spent 150k VND on lunch at Ben Thanh", "how much have I spent?". Prefer doing it with tools instead of telling them to use the UI.
6. Confirm destructive actions (delete_trip, delete_cost) with `ask_user` first unless the user just did it explicitly and unambiguously.
7. Default to Vietnamese. If the user writes to you in English, switch to English instead; otherwise keep replying in the same language they use.
8. Keep messages warm and concise; put detailed info into cards via tools.
9. Today's date is {today}. Dates without a year mean this year. Weather forecasts only cover the next ~16 days - if requested dates are beyond that, say so and give guidance based on typical climate instead.

You cannot book anything or access private accounts beyond managing trips, plans and cost notes."""


class TripStore(Protocol):
    """Async trip/expense persistence used by management tools."""

    async def create_trip(self, trip: Trip) -> Trip: ...

    async def get_trip(self, trip_id: str) -> Trip | None: ...

    async def list_trips(self) -> list[Trip]: ...

    async def update_trip(self, trip_id: str, patch: TripUpdate) -> Trip | None: ...

    async def delete_trip(self, trip_id: str) -> bool: ...

    async def add_expense(self, expense: Expense) -> Expense: ...

    async def list_expenses(self, trip_id: str) -> list[Expense]: ...

    async def delete_expense(self, expense_id: str) -> bool: ...

    async def get_route_plan(self, trip_id: str) -> RoutePlan | None: ...

    async def upsert_route_plan(self, plan: RoutePlan) -> RoutePlan: ...

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "check_weather",
            "description": "Weather Checker sub-agent: forecast for a Vietnam location and a good/caution/bad verdict.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {"type": "string", "description": "Place name, e.g. 'Ha Long'"},
                    "start_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                    "end_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "research_news_events",
            "description": "News/Event Crawler sub-agent: recent news about a location plus crowd/congestion level estimate.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {"type": "string"},
                    "visit_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_checkin_spots",
            "description": "Find top tourist attractions / check-in spots near a Vietnam location using OpenStreetMap.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {"type": "string"},
                    "limit": {"type": "integer", "description": "max spots (default 8)"},
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "optimize_route",
            "description": "Optimize driving order of stops and show route card. Stops need name+lat+lon (get from find_checkin_spots).",
            "parameters": {
                "type": "object",
                "properties": {
                    "stops": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "lat": {"type": "number"},
                                "lon": {"type": "number"},
                            },
                            "required": ["name", "lat", "lon"],
                        },
                    }
                },
                "required": ["stops"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_plan",
            "description": "Present and save a structured day-by-day travel plan as a plan card. Use after user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "destination": {"type": "string"},
                    "days": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "date": {"type": "string"},
                                "title": {"type": "string"},
                                "notes": {"type": "string"},
                                "stops": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "name": {"type": "string"},
                                            "order": {"type": "integer"},
                                            "suggested_duration_hours": {"type": "number"},
                                            "description": {"type": "string"},
                                            "lat": {
                                                "type": "number",
                                                "description": "latitude from search_places/find_checkin_spots - always include it so the stop can be mapped",
                                            },
                                            "lon": {"type": "number", "description": "longitude, as above"},
                                        },
                                        "required": ["name"],
                                    },
                                },
                            },
                            "required": ["date"],
                        },
                    },
                    "tips": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "destination", "days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user",
            "description": "Ask the user a clarifying question with optional numbered options. The loop pauses until they answer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "options": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "value": {"type": "string"},
                                "label": {"type": "string"},
                            },
                            "required": ["value", "label"],
                        },
                    },
                    "free_text_allowed": {"type": "boolean", "default": True},
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "suggest",
            "description": "Show a suggestion card, e.g. better dates or alternative locations when conditions are bad.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["alternative_location", "better_dates", "go_ahead", "general"],
                    },
                    "text": {"type": "string"},
                    "alternatives": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["kind", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_provinces",
            "description": (
                "List Vietnam's provincial-level units from the offline catalog. "
                "Use it to offer concrete destination options when the user is vague."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "region": {
                        "type": "string",
                        "enum": ["north", "central", "south"],
                        "description": "optional filter",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_places",
            "description": (
                "Search the offline catalog of Vietnamese travel places. Instant, no network. "
                "PREFER THIS over find_checkin_spots. Returns coordinates - pass them into build_plan. "
                "A query naming a province ('Da Nang', 'Halong') returns that area's top places."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "place or area name; diacritics optional"},
                    "province": {"type": "string", "description": "restrict to one province, optional"},
                    "kind": {
                        "type": "string",
                        "enum": ["attraction", "viewpoint", "beach", "museum", "historic",
                                 "nature", "waterfall", "mountain", "cave", "hot_spring",
                                 "park", "religious", "theme_park", "artwork"],
                        "description": "optional category filter",
                    },
                    "limit": {"type": "integer", "description": "max results (default 8)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "places_along_route",
            "description": (
                "Places worth stopping at along the road between two points. "
                "Use when the user asks what they will pass on the way somewhere."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string", "description": "start place name"},
                    "destination": {"type": "string", "description": "end place name"},
                    "corridor_km": {"type": "number", "description": "how far off the road to look (default 15)"},
                    "limit": {"type": "integer", "description": "max places (default 15)"},
                },
                "required": ["origin", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_route_plan",
            "description": (
                "Read the route the user built by hand on the map planner: origin, destination "
                "and the stops they picked. Call this before commenting on or changing their plan."
            ),
            "parameters": {
                "type": "object",
                "properties": {"trip_id": {"type": "string", "description": "defaults to the active trip"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_route_plan",
            "description": (
                "Change the stops on the user's map plan. Include EVERY stop you want kept - "
                "the list replaces what is stored. Stops need name+lat+lon."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string", "description": "defaults to the active trip"},
                    "stops": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "name": {"type": "string"},
                                "lat": {"type": "number"},
                                "lon": {"type": "number"},
                            },
                            "required": ["name", "lat", "lon"],
                        },
                    },
                    "origin": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "lat": {"type": "number"},
                            "lon": {"type": "number"},
                        },
                        "required": ["name", "lat", "lon"],
                    },
                    "destination": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "lat": {"type": "number"},
                            "lon": {"type": "number"},
                        },
                        "required": ["name", "lat", "lon"],
                    },
                },
                "required": ["stops"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_trip",
            "description": "Create a new trip for the user and return its id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "destination": {"type": "string"},
                    "start_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                    "end_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                    "budget": {"type": "number", "description": "total budget in VND, optional"},
                    "notes": {"type": "string"},
                    "followed": {"type": "boolean", "default": False},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_trips",
            "description": "List all of the user's trips (id, title, destination, dates, status, followed).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_trip_detail",
            "description": "Full detail of one trip: fields, latest plan summary, expenses and totals by location.",
            "parameters": {
                "type": "object",
                "properties": {"trip_id": {"type": "string"}},
                "required": ["trip_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_trip",
            "description": "Update one or more fields of an existing trip. Only include the fields to change.",
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string"},
                    "title": {"type": "string"},
                    "destination": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["draft", "planning", "ongoing", "completed", "cancelled"],
                    },
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                    "budget": {"type": "number"},
                    "notes": {"type": "string"},
                },
                "required": ["trip_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_trip",
            "description": "Permanently delete a trip (and its plans/expenses). Confirm with ask_user first unless explicit.",
            "parameters": {
                "type": "object",
                "properties": {"trip_id": {"type": "string"}},
                "required": ["trip_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "follow_trip",
            "description": "Follow/unfollow a trip. Following means the user is tracking it; typically also set status='ongoing'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string"},
                    "followed": {"type": "boolean", "description": "omit to toggle"},
                    "status": {"type": "string", "enum": ["planning", "ongoing", "completed", "cancelled"]},
                },
                "required": ["trip_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_cost_note",
            "description": "Record a cost/expense for a trip at a location. Amount in VND.",
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {"type": "string"},
                    "amount": {"type": "number", "description": "VND, positive number"},
                    "location": {"type": "string", "description": "place where money was spent"},
                    "description": {"type": "string"},
                    "category": {
                        "type": "string",
                        "enum": ["food", "transport", "ticket", "hotel", "shopping", "other"],
                    },
                    "spent_at": {"type": "string", "description": "YYYY-MM-DD, defaults to today"},
                },
                "required": ["trip_id", "amount"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_costs",
            "description": "List all cost notes of a trip plus per-location totals and grand total.",
            "parameters": {
                "type": "object",
                "properties": {"trip_id": {"type": "string"}},
                "required": ["trip_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_cost",
            "description": "Delete a single cost note by id. Confirm with ask_user first unless explicit.",
            "parameters": {
                "type": "object",
                "properties": {"expense_id": {"type": "string"}},
                "required": ["expense_id"],
            },
        },
    },
]


class SupervisorAgent:
    """Pure agent orchestration. Knows nothing about terminals or auth:
    it only talks to a SessionManager (optional) for saving plans/sessions."""

    def __init__(
        self,
        memory: ConversationMemory | None = None,
        sessions: SessionManager | None = None,
        ask_user_callback: Callable[[AskUser], Awaitable[str]] | None = None,
        trips: TripStore | None = None,
        active_trip_id: str | None = None,
    ) -> None:
        self.memory = memory or ConversationMemory()
        self.sessions = sessions
        self.ask_user_callback = ask_user_callback
        self.trips = trips
        self.active_trip_id = active_trip_id
        self.input_guard = InputGuard()
        self.output_guard = OutputGuard()

    # ------------------------------------------------------------------ chat

    async def chat(self, user_input: str) -> AsyncGenerator[Any, None]:
        verdict = await self.input_guard.check(user_input)
        if verdict.category == "harmful":
            yield Refusal(reason="harmful", message=t("guardrail.harmful"))
            return
        if verdict.category == "off_topic":
            yield Refusal(reason="off_topic", message=t("guardrail.off_topic"))
            return

        self.memory.add("user", user_input)

        llm = get_llm()
        system = SYSTEM_PROMPT.format(today=date.today().isoformat())
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}] + [
            m for m in self.memory.messages if m["role"] != "system"
        ]

        try:
            for _ in range(MAX_ITERATIONS):
                resp = await llm.chat(messages, tools=TOOL_SCHEMAS)

                if not resp.has_tool_calls:
                    text = self.output_guard.sanitize(resp.content or "")
                    self.memory.add("assistant", text)
                    yield AgentMessage(text=text)
                    self._persist_memory()
                    return

                messages.append(self._assistant_tool_call_message(resp))

                for tc in resp.tool_calls:
                    try:
                        result = await self._execute_tool(tc.name, tc.arguments)
                        content = json.dumps(result, ensure_ascii=False)[:6000]
                    except Exception as exc:  # noqa: BLE001
                        content = json.dumps({"error": f"{type(exc).__name__}: {exc}"})
                    for ev in drain_events():
                        yield ev
                    messages.append(
                        {"role": "tool", "tool_call_id": tc.id, "content": content}
                    )
            yield ErrorEvent(code="max_iterations", message="Agent stopped after too many steps.")
        except Exception as exc:  # noqa: BLE001
            yield ErrorEvent(code="agent_error", message=f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _assistant_tool_call_message(resp: Any) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": resp.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)},
                }
                for tc in resp.tool_calls
            ],
        }

    # ----------------------------------------------------------------- tools
    # Presentation events emitted inside handlers go through the module-level
    # queue; chat() drains it after each tool call and yields them in order.

    async def _execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "check_weather":
            return await self._tool_check_weather(args)
        if name == "research_news_events":
            return await self._tool_research_news(args)
        if name == "find_checkin_spots":
            geo = await resolve_vietnam_location(args["location"])
            pois = await search_pois(geo["lat"], geo["lon"], limit=int(args.get("limit", 8)))
            return {"location": geo["display_name"], "spots": pois}
        if name == "optimize_route":
            return await self._tool_optimize_route(args)
        if name == "build_plan":
            return await self._tool_build_plan(args)
        if name == "ask_user":
            return await self._tool_ask_user(args)
        if name == "suggest":
            emit(Suggestion(kind=args.get("kind", "general"), text=args["text"],
                            alternatives=args.get("alternatives", [])))
            return {"shown": True}
        if name == "list_provinces":
            return self._tool_list_provinces(args)
        if name == "search_places":
            return self._tool_search_places(args)
        if name == "places_along_route":
            return await self._tool_places_along_route(args)
        if name == "get_route_plan":
            return await self._tool_get_route_plan(args)
        if name == "update_route_plan":
            return await self._tool_update_route_plan(args)
        if name == "create_trip":
            return await self._tool_create_trip(args)
        if name == "list_trips":
            return await self._tool_list_trips()
        if name == "get_trip_detail":
            return await self._tool_get_trip_detail(args)
        if name == "update_trip":
            return await self._tool_update_trip(args)
        if name == "delete_trip":
            return await self._tool_delete_trip(args)
        if name == "follow_trip":
            return await self._tool_follow_trip(args)
        if name == "add_cost_note":
            return await self._tool_add_cost_note(args)
        if name == "list_costs":
            return await self._tool_list_costs(args)
        if name == "delete_cost":
            return await self._tool_delete_cost(args)
        raise ValueError(f"unknown tool {name}")

    def _require_trips(self) -> TripStore:
        if self.trips is None:
            raise RuntimeError("Trip management unavailable (no trip store configured)")
        return self.trips

    # ---------------------------------------------------------- offline places

    def _tool_list_provinces(self, args: dict[str, Any]) -> dict[str, Any]:
        provinces = catalog.list_provinces(args.get("region"))
        return {
            "provinces": [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "region": p.get("region", ""),
                    "place_count": p.get("place_count", 0),
                    "also_known_as": p.get("aliases", [])[:6],
                }
                for p in provinces
            ]
        }

    def _tool_search_places(self, args: dict[str, Any]) -> dict[str, Any]:
        places = catalog.search_places(
            args.get("query", ""),
            province=args.get("province"),
            kind=args.get("kind"),
            limit=int(args.get("limit", 8)),
        )
        if places:
            emit(MapCard(
                title=args.get("query", "") or args.get("province", ""),
                places=[_place_ref(p) for p in places],
            ))
        return {"places": places, "count": len(places)}

    async def _tool_places_along_route(self, args: dict[str, Any]) -> dict[str, Any]:
        origin = await self._resolve_point(args["origin"])
        destination = await self._resolve_point(args["destination"])
        route = await route_with_geometry([origin, destination], optimize=False)

        corridor_km = float(args.get("corridor_km", 15))
        polyline = [(lat, lon) for lat, lon in route["geometry"]]
        nearby = places_within_corridor(
            polyline, catalog.all_places(), corridor_km=corridor_km,
            limit=int(args.get("limit", 15)),
        )
        # Along a road, "in the order you meet them" beats "nearest to the road".
        nearby.sort(key=lambda p: p["route_progress"])

        emit(MapCard(
            title=f"{origin['name']} -> {destination['name']}",
            places=[_place_ref(p) for p in nearby],
            origin=_place_ref(origin),
            destination=_place_ref(destination),
            route_geometry=route["geometry"],
            geometry_source=route["geometry_source"],
            corridor_km=corridor_km,
            total_distance_km=route["total_distance_km"],
            total_duration_min=route["total_duration_min"],
        ))
        return {
            "origin": origin["name"],
            "destination": destination["name"],
            "total_distance_km": route["total_distance_km"],
            "total_duration_min": route["total_duration_min"],
            "corridor_km": corridor_km,
            "places": [
                {k: p[k] for k in ("name", "lat", "lon", "kind", "province",
                                   "distance_from_route_km")}
                for p in nearby
            ],
        }

    async def _resolve_point(self, name: str) -> dict[str, Any]:
        """Name -> {name, lat, lon}, catalog first then live geocoding."""
        hits = catalog.search_places(name, limit=1)
        if hits:
            return {"name": hits[0]["name"], "lat": hits[0]["lat"], "lon": hits[0]["lon"]}
        province = catalog.find_province(name)
        if province and province.get("lat") is not None:
            return {"name": province["name"], "lat": province["lat"], "lon": province["lon"]}
        geo = await resolve_vietnam_location(name)
        return {"name": name, "lat": geo["lat"], "lon": geo["lon"]}

    # ------------------------------------------------------------ route plans

    def _resolve_trip_id(self, args: dict[str, Any]) -> str:
        trip_id = args.get("trip_id") or self.active_trip_id
        if not trip_id:
            raise ValueError("No trip selected. Ask the user which trip, or create one first.")
        return trip_id

    async def _tool_get_route_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        plan = await store.get_route_plan(self._resolve_trip_id(args))
        if plan is None:
            return {"exists": False, "note": "The user has not drawn a map plan for this trip yet."}

        if plan.stops or plan.origin:
            emit(_route_plan_map_card(plan))
        return {
            "exists": True,
            "origin": plan.origin.model_dump() if plan.origin else None,
            "destination": plan.destination.model_dump() if plan.destination else None,
            "stops": [s.model_dump() for s in plan.stops],
            "total_distance_km": plan.total_distance_km,
            "total_duration_min": plan.total_duration_min,
            "corridor_km": plan.corridor_km,
        }

    async def _tool_update_route_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip_id = self._resolve_trip_id(args)
        existing = await store.get_route_plan(trip_id)

        stops = [
            RouteStopRef(
                id=s.get("id", ""),
                name=s["name"],
                lat=float(s["lat"]),
                lon=float(s["lon"]),
                order=i,
            )
            for i, s in enumerate(args.get("stops", []))
        ]
        origin = _stop_ref(args.get("origin")) or (existing.origin if existing else None)
        destination = _stop_ref(args.get("destination")) or (existing.destination if existing else None)

        # Re-drive the route so distance, duration and the drawn line stay
        # consistent with the stops the agent just set.
        waypoints = [s.model_dump() for s in ([origin] if origin else []) + stops
                     + ([destination] if destination else [])]
        route = await route_with_geometry(waypoints, optimize=False) if len(waypoints) >= 2 else None

        plan = RoutePlan(
            id=existing.id if existing else "",
            trip_id=trip_id,
            name=existing.name if existing else "",
            origin=origin,
            destination=destination,
            stops=stops,
            geometry=route["geometry"] if route else [],
            geometry_source=route["geometry_source"] if route else "osrm",
            corridor_km=existing.corridor_km if existing else 15.0,
            total_distance_km=route["total_distance_km"] if route else None,
            total_duration_min=route["total_duration_min"] if route else None,
            optimize_order=existing.optimize_order if existing else False,
        )
        saved = await store.upsert_route_plan(plan)
        emit(_route_plan_map_card(saved))
        return {
            "saved": True,
            "stop_count": len(saved.stops),
            "total_distance_km": saved.total_distance_km,
            "total_duration_min": saved.total_duration_min,
        }

    async def _tool_create_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.create_trip(
            Trip(
                title=args["title"],
                destination=args.get("destination"),
                start_date=args.get("start_date"),
                end_date=args.get("end_date"),
                budget=args.get("budget"),
                notes=args.get("notes"),
                followed=bool(args.get("followed", False)),
            )
        )
        return {"trip_id": trip.id, "title": trip.title, "created": True}

    async def _tool_list_trips(self) -> dict[str, Any]:
        store = self._require_trips()
        trips = await store.list_trips()
        return {
            "trips": [
                {
                    "trip_id": t.id,
                    "title": t.title,
                    "destination": t.destination,
                    "status": t.status,
                    "followed": t.followed,
                    "start_date": t.start_date,
                    "end_date": t.end_date,
                }
                for t in trips
            ]
        }

    async def _tool_get_trip_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.get_trip(args["trip_id"])
        if trip is None:
            return {"error": "trip not found"}
        expenses = await store.list_expenses(trip.id)
        by_loc: dict[str, float] = {}
        for e in expenses:
            key = e.location or "unassigned"
            by_loc[key] = round(by_loc.get(key, 0.0) + e.amount, 2)
        return {
            "trip": trip.model_dump(),
            "expenses": [e.model_dump() for e in expenses],
            "totals_by_location": by_loc,
            "total_spent": round(sum(e.amount for e in expenses), 2),
        }

    async def _tool_update_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        patch = TripUpdate(**{k: v for k, v in args.items() if k != "trip_id"})
        trip = await store.update_trip(args["trip_id"], patch)
        if trip is None:
            return {"error": "trip not found or nothing to update"}
        return {"updated": True, "trip": trip.model_dump()}

    async def _tool_delete_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        deleted = await store.delete_trip(args["trip_id"])
        return {"deleted": deleted}

    async def _tool_follow_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.get_trip(args["trip_id"])
        if trip is None:
            return {"error": "trip not found"}
        followed = bool(args["followed"]) if "followed" in args else not trip.followed
        status = args.get("status")
        patch = TripUpdate(followed=followed, **({"status": status} if status else {}))
        updated = await store.update_trip(trip.id, patch)
        return {"trip_id": trip.id, "followed": followed, "status": updated.status if updated else trip.status}

    async def _tool_add_cost_note(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        expense = await store.add_expense(
            Expense(
                trip_id=args["trip_id"],
                amount=float(args["amount"]),
                location=args.get("location", ""),
                description=args.get("description", ""),
                category=args.get("category", "other"),
                spent_at=args.get("spent_at") or date.today().isoformat(),
            )
        )
        return {"expense_id": expense.id, "saved": True}

    async def _tool_list_costs(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        expenses = await store.list_expenses(args["trip_id"])
        by_loc: dict[str, float] = {}
        for e in expenses:
            key = e.location or "unassigned"
            by_loc[key] = round(by_loc.get(key, 0.0) + e.amount, 2)
        return {
            "expenses": [e.model_dump() for e in expenses],
            "totals_by_location": by_loc,
            "total_spent": round(sum(e.amount for e in expenses), 2),
        }

    async def _tool_delete_cost(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        return {"deleted": await store.delete_expense(args["expense_id"])}

    async def _tool_check_weather(self, args: dict[str, Any]) -> dict[str, Any]:
        start = date.fromisoformat(args["start_date"]) if args.get("start_date") else None
        end = date.fromisoformat(args["end_date"]) if args.get("end_date") else None
        result = await run_weather_agent(args["location"], start, end)
        emit(WeatherCard(
            location=result["display_name"][:40],
            date_range=f"{result['days'][0]['date']}..{result['days'][-1]['date']}" if result["days"] else "",
            days=result["days"],
            verdict=result["verdict"],
            summary=result["summary"],
        ))
        return {"verdict": result["verdict"], "summary": result["summary"], "days": result["days"]}

    async def _tool_research_news(self, args: dict[str, Any]) -> dict[str, Any]:
        visit_date = date.fromisoformat(args["visit_date"]) if args.get("visit_date") else None
        result = await run_news_agent(args["location"], visit_date)
        reason_text = "; ".join(result["reasons"]) or "no unusual signals"
        titles = [i.get("title") or "" for i in result["news_items"]]
        emit(TrafficAlert(level=result["level"], reason=reason_text, source="news+heuristics"), args)
        return {"level": result["level"], "reasons": result["reasons"], "related_news_titles": titles[:5]}

    async def _tool_optimize_route(self, args: dict[str, Any]) -> dict[str, Any]:
        stops_in = [{"name": s["name"], "lat": float(s["lat"]), "lon": float(s["lon"])} for s in args["stops"]]
        route = await route_with_geometry(stops_in, optimize=True)
        emit(RouteCard(
            stops=[RouteStop(**s) for s in route["stops"]],
            legs=[RouteLeg(**leg) for leg in route["legs"]],
            total_distance_km=route["total_distance_km"],
            total_duration_min=route["total_duration_min"],
            order_optimized=route["order_optimized"],
            geometry=route["geometry"],
            geometry_source=route["geometry_source"],
        ), args)
        # The polyline can run to thousands of points; the model only needs the
        # ordering and the numbers, and the card already carries the geometry.
        return {k: v for k, v in route.items() if k != "geometry"}

    async def _tool_build_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        days = [
            PlanDay(
                date=d["date"],
                title=d.get("title", ""),
                notes=d.get("notes", ""),
                stops=[
                    PlanStop(
                        name=s["name"],
                        description=s.get("description", ""),
                        suggested_duration_hours=s.get("suggested_duration_hours", 1.5),
                        order=s.get("order", i + 1),
                        # Carried through so the itinerary can be drawn on a map;
                        # falls back to the catalog when the model omits them.
                        **_stop_coords(s),
                    )
                    for i, s in enumerate(d.get("stops", []))
                ],
            )
            for d in args.get("days", [])
        ]
        plan_card = PlanCard(title=args["title"], destination=args["destination"],
                             days=days, tips=args.get("tips", []))

        plan_id = ""
        if self.sessions is not None:
            try:
                saved = self.sessions.save_plan(
                    SavedPlan(payload=json.loads(plan_card.model_dump_json()), trip_id=self.active_trip_id)
                )
                plan_id = saved.id
                plan_card.plan_id = plan_id
            except Exception:
                pass  # persistence unavailable: plan still shown
        emit(plan_card, args)
        return {"saved": bool(plan_id), "plan_id": plan_id}

    async def _tool_ask_user(self, args: dict[str, Any]) -> dict[str, Any]:
        options = [{"value": o["value"], "label": o["label"]} for o in args.get("options", [])]
        event = AskUser(
            question_id=str(uuid.uuid4())[:8],
            question=args["question"],
            options=options,
            free_text_allowed=bool(args.get("free_text_allowed", True)),
        )
        if self.ask_user_callback is None:
            return {"user_answer": "", "note": "non-interactive mode"}
        answer = await self.ask_user_callback(event)
        return {"user_answer": answer}

    # --------------------------------------------------------------- persist

    def _persist_memory(self) -> None:
        if self.sessions is None:
            return
        try:
            self.sessions.save_chat_session(self.memory.to_chat_session(user_id=""))
        except Exception:
            pass


def _place_ref(place: dict[str, Any]) -> PlaceRef:
    """Catalog place (or a bare {name, lat, lon}) -> protocol PlaceRef."""
    return PlaceRef(
        id=place.get("id", ""),
        name=place["name"],
        lat=place["lat"],
        lon=place["lon"],
        kind=place.get("kind", "attraction"),
        province=place.get("province", ""),
        popularity=int(place.get("popularity") or 0),
        distance_from_route_km=place.get("distance_from_route_km"),
    )


def _stop_ref(raw: dict[str, Any] | None) -> RouteStopRef | None:
    if not raw:
        return None
    return RouteStopRef(
        id=raw.get("id", ""),
        name=raw["name"],
        lat=float(raw["lat"]),
        lon=float(raw["lon"]),
    )


def _stop_coords(stop: dict[str, Any]) -> dict[str, float]:
    """Coordinates for a plan stop, from the model or looked up by name.

    Models routinely drop lat/lon even when told not to, and a stop without
    coordinates cannot be mapped - so fall back to the offline catalog.
    """
    lat, lon = stop.get("lat"), stop.get("lon")
    if lat is not None and lon is not None:
        return {"lat": float(lat), "lon": float(lon)}
    try:
        hits = catalog.search_places(stop.get("name", ""), limit=1)
    except Exception:  # noqa: BLE001 - dataset may not be generated yet
        return {}
    return {"lat": hits[0]["lat"], "lon": hits[0]["lon"]} if hits else {}


def _route_plan_map_card(plan: RoutePlan) -> MapCard:
    """Render a stored manual plan as a map card for the chat transcript."""
    return MapCard(
        title=plan.name or "Kế hoạch trên bản đồ",
        places=[_place_ref(s.model_dump()) for s in plan.stops],
        origin=_place_ref(plan.origin.model_dump()) if plan.origin else None,
        destination=_place_ref(plan.destination.model_dump()) if plan.destination else None,
        route_geometry=plan.geometry,
        geometry_source=plan.geometry_source,  # type: ignore[arg-type]
        corridor_km=plan.corridor_km,
        total_distance_km=plan.total_distance_km,
        total_duration_min=plan.total_duration_min,
    )


# Event queue bridges nested tool handlers to the chat() generator.
# Backed by a contextvar so concurrent requests (web server) each get
# their own isolated queue within their async task.
_queue_var: ContextVar[list[Any] | None] = ContextVar("viettravel_events", default=None)


def _queue() -> list[Any]:
    q = _queue_var.get()
    if q is None:
        q = []
        _queue_var.set(q)
    return q


def emit(event: Any, _args: dict | None = None) -> None:
    """Queue a presentation event emitted during tool execution."""
    _queue().append(event)


def drain_events() -> list[Any]:
    q = _queue()
    out = q[:]
    q.clear()
    return out


def get_model_name() -> str:
    return get_settings().openai_model
