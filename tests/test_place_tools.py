"""The offline-catalog and map-plan tools exposed to the agent."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from viettravel.agent.supervisor import TOOL_SCHEMAS, SupervisorAgent, drain_events
from viettravel.places import catalog
from viettravel.protocol.events import MapCard, PlanCard
from viettravel.storage.models import RoutePlan, Trip

from test_trip_tools import FakeTripStore

PROVINCES = [
    {"id": "quang-ninh", "name": "Quảng Ninh", "name_en": "Quang Ninh", "region": "north",
     "aliases": ["Halong", "Hạ Long"], "lat": 20.95, "lon": 107.07, "place_count": 2},
    {"id": "ninh-binh", "name": "Ninh Bình", "name_en": "Ninh Binh", "region": "north",
     "aliases": ["Tràng An", "Nam Định"], "lat": 20.25, "lon": 105.97, "place_count": 1},
    {"id": "lam-dong", "name": "Lâm Đồng", "name_en": "Lam Dong", "region": "central",
     "aliases": ["Đà Lạt", "Da Lat"], "lat": 11.94, "lon": 108.45, "place_count": 1},
]

# Ninh Bình sits between Hà Nội and Hạ Long only loosely, but Tràng An is
# placed here right beside the mocked route so the corridor test is stable.
PLACES = [
    ("osm:node:1", "Vịnh Hạ Long", "quang-ninh", 20.9101, 107.1839, "attraction", 90),
    ("osm:node:2", "Chùa Ba Vàng", "quang-ninh", 21.05, 106.79, "religious", 40),
    ("osm:node:3", "Tràng An", "ninh-binh", 20.60, 106.50, "nature", 80),
    ("osm:node:4", "Hồ Xuân Hương", "lam-dong", 11.94, 108.44, "nature", 70),
]


@pytest.fixture(autouse=True)
def fixture_catalog(tmp_path, monkeypatch):
    root = tmp_path / "places"
    (root / "provinces").mkdir(parents=True)
    (root / "places.min.json").write_text(
        json.dumps([
            {"id": pid, "n": name, "na": catalog.normalize_text(name), "p": prov,
             "lat": lat, "lon": lon, "k": kind, "s": pop}
            for pid, name, prov, lat, lon, kind, pop in PLACES
        ]),
        encoding="utf-8",
    )
    (root / "index.json").write_text(
        json.dumps({"version": "test", "provinces": PROVINCES,
                    "counts": {"places": len(PLACES)}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("VIETTRAVEL_PLACES_DIR", str(root))
    catalog.reset_cache()
    yield
    catalog.reset_cache()


class FakeRoutePlanStore(FakeTripStore):
    """FakeTripStore plus the route-plan half of the TripStore protocol."""

    def __init__(self) -> None:
        super().__init__()
        self.route_plans: dict[str, RoutePlan] = {}

    async def get_route_plan(self, trip_id: str) -> RoutePlan | None:
        return self.route_plans.get(trip_id)

    async def upsert_route_plan(self, plan: RoutePlan) -> RoutePlan:
        existing = self.route_plans.get(plan.trip_id or "")
        plan.id = existing.id if existing else f"rp{len(self.route_plans) + 1}"
        self.route_plans[plan.trip_id or ""] = plan
        return plan


def mock_osrm() -> None:
    """A Hà Nội -> Hạ Long line that passes close to the fixture's Tràng An."""
    respx.get(url__startswith="https://router.project-osrm.org").mock(
        return_value=httpx.Response(200, json={
            "code": "Ok",
            "routes": [{
                "distance": 170_000,
                "duration": 7_620,
                "geometry": {"coordinates": [
                    [105.8542, 21.0285], [106.50, 20.60], [107.1839, 20.9101],
                ]},
                "legs": [{"distance": 170_000, "duration": 7_620}],
            }],
            "waypoints": [{"waypoint_index": 0}, {"waypoint_index": 1}],
        })
    )


def cards(kind: type) -> list:
    return [e for e in drain_events() if isinstance(e, kind)]


# ------------------------------------------------------------------- schemas


def test_new_tool_schemas_are_registered():
    names = {s["function"]["name"] for s in TOOL_SCHEMAS}
    assert {
        "list_provinces",
        "search_places",
        "places_along_route",
        "get_route_plan",
        "update_route_plan",
    } <= names


def test_build_plan_schema_accepts_coordinates():
    schema = next(s for s in TOOL_SCHEMAS if s["function"]["name"] == "build_plan")
    stop_props = (
        schema["function"]["parameters"]["properties"]["days"]["items"]
        ["properties"]["stops"]["items"]["properties"]
    )
    assert "lat" in stop_props and "lon" in stop_props


# --------------------------------------------------------------------- tools


async def test_list_provinces_and_region_filter():
    agent = SupervisorAgent()
    every = await agent._execute_tool("list_provinces", {})
    assert len(every["provinces"]) == 3

    north = await agent._execute_tool("list_provinces", {"region": "north"})
    assert {p["name"] for p in north["provinces"]} == {"Quảng Ninh", "Ninh Bình"}


async def test_search_places_returns_coordinates_and_emits_a_map_card():
    agent = SupervisorAgent()
    result = await agent._execute_tool("search_places", {"query": "vinh ha long"})

    assert result["count"] == 1
    assert result["places"][0]["lat"] == 20.9101
    assert result["places"][0]["province"] == "Quảng Ninh"

    [card] = cards(MapCard)
    assert [p.name for p in card.places] == ["Vịnh Hạ Long"]


async def test_search_places_honours_province_and_kind():
    agent = SupervisorAgent()
    result = await agent._execute_tool(
        "search_places", {"query": "", "province": "Halong", "kind": "religious"}
    )
    assert [p["name"] for p in result["places"]] == ["Chùa Ba Vàng"]


async def test_search_places_with_no_hits_emits_nothing():
    agent = SupervisorAgent()
    result = await agent._execute_tool("search_places", {"query": "Kyoto"})
    assert result["places"] == []
    assert cards(MapCard) == []


@respx.mock
async def test_places_along_route_orders_by_progress_and_draws_the_road():
    mock_osrm()
    agent = SupervisorAgent()
    result = await agent._execute_tool(
        "places_along_route",
        {"origin": "Chùa Ba Vàng", "destination": "Vịnh Hạ Long", "corridor_km": 30},
    )

    assert result["total_distance_km"] == 170.0
    # Tràng An sits on the mocked line, Hồ Xuân Hương is 900 km away.
    found = [p["name"] for p in result["places"]]
    assert "Tràng An" in found
    assert "Hồ Xuân Hương" not in found

    [card] = cards(MapCard)
    assert card.route_geometry[0] == [21.0285, 105.8542]
    assert card.geometry_source == "osrm"
    assert card.corridor_km == 30


@respx.mock
async def test_widening_the_corridor_admits_places_further_off_the_road():
    """Chùa Ba Vàng sits ~32 km off the mocked line: out at 30 km, in at 45."""
    mock_osrm()
    agent = SupervisorAgent()

    async def names_at(corridor_km: float) -> list[str]:
        result = await agent._execute_tool(
            "places_along_route",
            {"origin": "Tràng An", "destination": "Vịnh Hạ Long", "corridor_km": corridor_km},
        )
        drain_events()
        return [p["name"] for p in result["places"]]

    assert "Chùa Ba Vàng" not in await names_at(30)
    assert "Chùa Ba Vàng" in await names_at(45)


# ---------------------------------------------------------------- route plans


async def test_get_route_plan_when_none_drawn_yet():
    store = FakeRoutePlanStore()
    trip = await store.create_trip(Trip(title="Hạ Long"))
    agent = SupervisorAgent(trips=store, active_trip_id=trip.id)

    result = await agent._execute_tool("get_route_plan", {})
    assert result["exists"] is False
    assert cards(MapCard) == []


@respx.mock
async def test_update_then_read_back_the_map_plan():
    mock_osrm()
    store = FakeRoutePlanStore()
    trip = await store.create_trip(Trip(title="Hạ Long"))
    agent = SupervisorAgent(trips=store, active_trip_id=trip.id)

    saved = await agent._execute_tool("update_route_plan", {
        "origin": {"name": "Hà Nội", "lat": 21.0285, "lon": 105.8542},
        "destination": {"name": "Vịnh Hạ Long", "lat": 20.9101, "lon": 107.1839},
        "stops": [{"name": "Tràng An", "lat": 20.60, "lon": 106.50}],
    })
    assert saved["saved"] is True
    assert saved["stop_count"] == 1
    assert saved["total_distance_km"] == 170.0
    drain_events()

    read = await agent._execute_tool("get_route_plan", {})
    assert read["exists"] is True
    assert read["origin"]["name"] == "Hà Nội"
    assert [s["name"] for s in read["stops"]] == ["Tràng An"]

    [card] = cards(MapCard)
    assert card.origin.name == "Hà Nội"
    assert card.destination.name == "Vịnh Hạ Long"


@respx.mock
async def test_update_route_plan_replaces_the_stop_list():
    mock_osrm()
    store = FakeRoutePlanStore()
    trip = await store.create_trip(Trip(title="Hạ Long"))
    agent = SupervisorAgent(trips=store, active_trip_id=trip.id)

    await agent._execute_tool("update_route_plan", {
        "stops": [
            {"name": "A", "lat": 21.0, "lon": 106.0},
            {"name": "B", "lat": 20.8, "lon": 106.4},
        ],
    })
    await agent._execute_tool("update_route_plan", {"stops": [{"name": "B", "lat": 20.8, "lon": 106.4}]})
    drain_events()

    plan = store.route_plans[trip.id]
    assert [s.name for s in plan.stops] == ["B"]
    assert [s.order for s in plan.stops] == [0]


async def test_route_plan_tools_need_a_trip():
    store = FakeRoutePlanStore()
    agent = SupervisorAgent(trips=store)  # no active trip
    with pytest.raises(ValueError, match="No trip selected"):
        await agent._execute_tool("get_route_plan", {})


# --------------------------------------------------------- build_plan regression


async def test_build_plan_propagates_coordinates_into_plan_stops():
    agent = SupervisorAgent()
    await agent._execute_tool("build_plan", {
        "title": "2 ngày Hạ Long",
        "destination": "Hạ Long",
        "days": [{
            "date": "2026-09-01",
            "stops": [{"name": "Vịnh Hạ Long", "lat": 20.9101, "lon": 107.1839}],
        }],
    })

    [card] = cards(PlanCard)
    stop = card.days[0].stops[0]
    assert (stop.lat, stop.lon) == (20.9101, 107.1839)


async def test_build_plan_backfills_coordinates_from_the_catalog():
    """Models drop lat/lon constantly; an unmappable stop is the bug we fixed."""
    agent = SupervisorAgent()
    await agent._execute_tool("build_plan", {
        "title": "Hạ Long",
        "destination": "Hạ Long",
        "days": [{"date": "2026-09-01", "stops": [{"name": "Vịnh Hạ Long"}]}],
    })

    [card] = cards(PlanCard)
    stop = card.days[0].stops[0]
    assert (stop.lat, stop.lon) == (20.9101, 107.1839)


async def test_build_plan_leaves_unknown_stops_without_coordinates():
    agent = SupervisorAgent()
    await agent._execute_tool("build_plan", {
        "title": "X",
        "destination": "X",
        "days": [{"date": "2026-09-01", "stops": [{"name": "Somewhere Unmapped"}]}],
    })

    [card] = cards(PlanCard)
    assert card.days[0].stops[0].lat is None
