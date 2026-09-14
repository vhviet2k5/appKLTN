"""Admin endpoints for destination images and metadata.

Every route here requires an admin bearer token (see `get_admin_user`);
regular accounts read the same data through the public endpoints in
`server/places.py` but can never write it.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from viettravel.places import catalog
from viettravel.places.geo import normalize_text
from viettravel.places import meta_store
from viettravel.places.meta_store import (
    MetaValidationError,
    get_meta,
    place_ids_with_tag,
    upsert_meta,
)

from .deps import RequestUser, get_admin_user

router = APIRouter(prefix="/api/admin", dependencies=[Depends(get_admin_user)])

MAX_LIST = 100


class PlaceMetaUpdate(BaseModel):
    description: str = ""
    tags: list[str] = Field(default_factory=list, max_length=16)
    images: list[str] = Field(default_factory=list, max_length=16)


class PlaceSettingsUpdate(BaseModel):
    require_images: bool


def _require_catalog() -> None:
    if not catalog.catalog_available():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Places dataset not generated. Run scripts/build_places_dataset.py.",
        )


EMPTY_META = {"description": "", "tags": [], "images": []}


def _place_row(place: dict[str, Any], metas: dict[str, dict[str, Any]]) -> dict[str, Any]:
    province = catalog.get_province(place["province_id"])
    return {
        "id": place["id"],
        "name": place["name"],
        "name_en": place.get("name_en", ""),
        "lat": place["lat"],
        "lon": place["lon"],
        "kind": place["kind"],
        "popularity": place["popularity"],
        "province": province["name"] if province else place.get("province", place["province_id"]),
        "meta": metas.get(place["id"], dict(EMPTY_META)),
        # What the dataset already knows (OSM/wikidata): shown in the admin
        # editor as context and usable to prefill images and description.
        "catalog_description": place.get("description", ""),
        "catalog_image": place.get("image", ""),
        "website": place.get("website", ""),
    }


def _tag_filtered_places(
    tag: str,
    q: str,
    province: str | None,
    kind: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Places carrying `tag`, ranked by popularity.

    Starts from the tagged ids rather than post-filtering a ranked search -
    a tagged place buried at popularity rank 400 must still be findable.
    """
    province_id: str | None = None
    if province:
        resolved = catalog.find_province(province)
        province_id = resolved["id"] if resolved else "no-such-province"
    needle = normalize_text(q)

    by_id = {p["id"]: p for p in catalog.all_places()}
    matches: list[dict[str, Any]] = []
    for place_id in place_ids_with_tag(tag, limit=500):
        place = by_id.get(place_id)
        if place is None:
            continue
        if kind and place["kind"] != kind:
            continue
        if province_id and place["province_id"] != province_id:
            continue
        if needle and needle not in normalize_text(place["name"]):
            continue
        matches.append(place)
    matches.sort(key=lambda p: -p["popularity"])
    return matches[:limit]


@router.get("/places")
def admin_list_places(
    q: str = Query(default="", max_length=120),
    province: str | None = Query(default=None, max_length=80),
    kind: str | None = Query(default=None, max_length=40),
    tag: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, gt=0, le=MAX_LIST),
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Catalog places matching the filters, each merged with its metadata."""
    _require_catalog()
    if tag:
        places = _tag_filtered_places(tag, q, province, kind, limit)
    else:
        places = catalog.search_places(q, province=province, kind=kind, limit=limit)
    metas = get_meta([p["id"] for p in places])
    return {"places": [_place_row(p, metas) for p in places], "count": len(places)}


@router.get("/places/{place_id}/meta")
def admin_get_place_meta(
    place_id: str,
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """One place with its metadata - the editor's initial state."""
    _require_catalog()
    place = catalog.get_place(place_id)
    if place is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown place id")
    metas = get_meta([place_id])
    return _place_row(place, metas)


@router.put("/places/{place_id}/meta")
def admin_put_place_meta(
    place_id: str,
    body: PlaceMetaUpdate,
    user: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Create or replace the metadata (images, tags, description) of a place."""
    _require_catalog()
    place = catalog.get_place(place_id)
    if place is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown place id")
    try:
        meta = upsert_meta(
            place_id,
            description=body.description,
            tags=body.tags,
            images=body.images,
            updated_by=user.user_id,
        )
    except MetaValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return {"place_id": place_id, "name": place["name"], "meta": meta}


@router.put("/settings")
def admin_put_place_settings(
    body: PlaceSettingsUpdate,
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Toggle app-wide place policy, e.g. "only use destinations with images"."""
    meta_store.set_require_images(body.require_images)
    return {"require_images": body.require_images}
