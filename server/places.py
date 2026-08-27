"""Places catalog + routing endpoints.

The web app reads the generated dataset straight from `web/public/data/places`,
so these endpoints exist for the parts the browser cannot do itself: routing
through OSRM, and serving the catalog to non-browser clients.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from viettravel.places import catalog
from viettravel.places.geo import places_within_corridor
from viettravel.tools.route_planner import route_with_geometry

from .deps import RequestUser, get_request_user

router = APIRouter(prefix="/api")

# Wide enough to be useful on a long drive, tight enough that the response
# stays small and the client can render every pin.
MAX_CORRIDOR_KM = 100.0


class Waypoint(BaseModel):
    name: str = ""
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RouteRequest(BaseModel):
    stops: list[Waypoint]
    optimize: bool = False


class AlongRouteRequest(BaseModel):
    origin: Waypoint
    destination: Waypoint
    waypoints: list[Waypoint] = Field(default_factory=list)
    corridor_km: float = Field(default=15.0, gt=0, le=MAX_CORRIDOR_KM)
    limit: int = Field(default=40, gt=0, le=200)
    optimize: bool = False


def _require_catalog() -> None:
    if not catalog.catalog_available():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Places dataset not generated. Run scripts/build_places_dataset.py.",
        )


@router.get("/places/manifest")
async def places_manifest(_: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    """Dataset version, counts and the province list."""
    _require_catalog()
    return catalog.load_manifest()


@router.get("/places/search")
async def places_search(
    q: str = Query(default="", max_length=120),
    province: str | None = Query(default=None, max_length=80),
    kind: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=10, gt=0, le=100),
    _: RequestUser = Depends(get_request_user),
) -> dict[str, Any]:
    _require_catalog()
    return {"places": catalog.search_places(q, province=province, kind=kind, limit=limit)}


@router.post("/route")
async def build_route(
    body: RouteRequest, _: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    """Road geometry and leg distances through the given stops."""
    if len(body.stops) < 2:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Need at least two stops")
    if len(body.stops) > 25:
        # OSRM's public /trip service refuses long tours outright.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "At most 25 stops per route")
    stops = [s.model_dump() for s in body.stops]
    return await route_with_geometry(stops, optimize=body.optimize)


@router.post("/places/along-route")
async def places_along_route(
    body: AlongRouteRequest, _: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    """Route from origin to destination plus catalog places near the road."""
    _require_catalog()
    stops = [body.origin.model_dump(), *(w.model_dump() for w in body.waypoints),
             body.destination.model_dump()]
    route = await route_with_geometry(stops, optimize=body.optimize)

    polyline = [(lat, lon) for lat, lon in route["geometry"]]
    nearby = places_within_corridor(
        polyline, catalog.all_places(), corridor_km=body.corridor_km, limit=body.limit
    )
    return {"route": route, "places": nearby, "corridor_km": body.corridor_km}
