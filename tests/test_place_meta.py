"""Admin place metadata: the SQLite store, admin gating, public read paths.

Uses a hand-written fixture dataset and a throwaway database, like the other
test modules, so nothing here depends on the generated dataset or on state
left in the developer's data/ directory.
"""

import json

import pytest
from fastapi.testclient import TestClient

from viettravel.auth import service
from viettravel.places import catalog, meta_store
from viettravel.storage import sqlite_repo

PROVINCES = [
    {"id": "quang-ninh", "name": "Quảng Ninh", "name_en": "Quang Ninh",
     "region": "north", "aliases": [], "lat": 20.95, "lon": 107.07, "place_count": 2},
    {"id": "lam-dong", "name": "Lâm Đồng", "name_en": "Lam Dong",
     "region": "central", "aliases": [], "lat": 11.94, "lon": 108.0, "place_count": 1},
]

PLACES = [
    # (id, name, province, lat, lon, kind, popularity, dataset image)
    ("osm:node:1", "Vịnh Hạ Long", "quang-ninh", 20.91, 107.07, "attraction", 80, ""),
    ("osm:node:2", "Ga Cát Bà", "quang-ninh", 20.86, 107.0, "transport", 20, ""),
    ("osm:node:3", "Đồi cát bay Mũi Né", "lam-dong", 10.93, 108.28, "nature", 85,
     "https://cdn.example/muine.jpg"),
]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Throwaway catalog dataset + empty database for the whole test."""
    root = tmp_path / "places"
    (root / "provinces").mkdir(parents=True)
    compact = [
        {"id": pid, "n": name, "na": catalog.normalize_text(name), "p": prov,
         "lat": lat, "lon": lon, "k": kind, "s": pop}
        for pid, name, prov, lat, lon, kind, pop, _img in PLACES
    ]
    (root / "places.min.json").write_text(json.dumps(compact), encoding="utf-8")
    (root / "index.json").write_text(
        json.dumps({"version": "test", "provinces": PROVINCES,
                    "counts": {"places": len(PLACES)}}),
        encoding="utf-8",
    )
    for province in PROVINCES:
        full = [
            {"id": pid, "name": name, "province_id": prov, "lat": lat, "lon": lon,
             "kind": kind, "popularity": pop, "description": "", "image": img,
             "website": "", "categories": []}
            for pid, name, prov, lat, lon, kind, pop, img in PLACES
            if prov == province["id"]
        ]
        (root / "provinces" / f"{province['id']}.json").write_text(
            json.dumps(full), encoding="utf-8"
        )
    monkeypatch.setenv("VIETTRAVEL_PLACES_DIR", str(root))
    monkeypatch.setattr(sqlite_repo.get_settings(), "database_path", str(tmp_path / "meta.db"))
    sqlite_repo._initialized = False
    catalog.reset_cache()
    yield
    catalog.reset_cache()


def _client() -> TestClient:
    from server.main import create_app

    return TestClient(create_app())


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _admin_and_user(env) -> tuple[str, str]:
    """(admin token, regular token) - first registration owns the admin flag."""
    _, admin_token = service.register("admin@test.local", "secret7")
    _, user_token = service.register("user@test.local", "secret7")
    return admin_token, user_token


# ------------------------------------------------------------------ meta store


def test_upsert_and_get_roundtrip(env):
    meta = meta_store.upsert_meta(
        "osm:node:1",
        description="Vịnh nổi tiếng thế giới.",
        tags=["Biển", "Thiên nhiên"],
        images=["https://example.com/halong.jpg"],
    )
    assert meta["tags"] == ["Biển", "Thiên nhiên"]

    stored = meta_store.get_meta(["osm:node:1", "osm:node:2"])
    assert stored["osm:node:1"]["description"].startswith("Vịnh")
    assert stored["osm:node:1"]["images"] == ["https://example.com/halong.jpg"]
    assert "osm:node:2" not in stored  # no row -> absent, client uses defaults


def test_all_empty_fields_delete_the_row(env):
    meta_store.upsert_meta("osm:node:1", description="x", tags=["t"])
    meta_store.upsert_meta("osm:node:1")
    assert meta_store.get_meta(["osm:node:1"]) == {}
    assert meta_store.tag_counts() == []


def test_tag_counts_and_ids_with_tag(env):
    meta_store.upsert_meta("osm:node:1", tags=["Biển"])
    meta_store.upsert_meta("osm:node:3", tags=["biển", "Thiên nhiên"])

    counts = {row["tag"]: row["count"] for row in meta_store.tag_counts()}
    assert counts == {"Biển": 2, "Thiên nhiên": 1}
    # Case-insensitive lookup, newest-touched first.
    assert set(meta_store.place_ids_with_tag("BIỂN")) == {"osm:node:1", "osm:node:3"}


def test_validation_rejects_bad_input(env):
    with pytest.raises(meta_store.MetaValidationError):
        meta_store.upsert_meta("osm:node:1", images=["ftp://nope.jpg"])
    with pytest.raises(meta_store.MetaValidationError):
        meta_store.upsert_meta("osm:node:1", tags=[f"tag{i}" for i in range(9)])
    with pytest.raises(meta_store.MetaValidationError):
        meta_store.upsert_meta("osm:node:1", description="x" * 2001)
    # Duplicates (case-insensitive) collapse instead of raising.
    meta = meta_store.upsert_meta("osm:node:1", tags=["Biển", "biển"])
    assert meta["tags"] == ["Biển"]


# ------------------------------------------------------------------ admin role


def test_first_registered_account_becomes_admin(env):
    first, _ = service.register("a@test.local", "secret7")
    second, _ = service.register("b@test.local", "secret7")
    assert first.is_admin is True
    assert second.is_admin is False


def test_admin_emails_promote_existing_accounts(env, monkeypatch):
    admin, _ = service.register("admin0@test.local", "secret7")
    late, _ = service.register("late@test.local", "secret7")
    assert admin.is_admin is True
    assert late.is_admin is False

    monkeypatch.setattr(
        sqlite_repo.get_settings(), "admin_emails", "Late@Test.local, listed@test.local"
    )
    # An existing account listed in ADMIN_EMAILS gains admin on its next
    # token check, without re-registering.
    _, token = service.login("late@test.local", "secret7")
    resolved = service.user_for_token(token)
    assert resolved is not None and resolved.is_admin is True
    # A new registration on the list is admin even though an admin exists...
    listed, _ = service.register("listed@test.local", "secret7")
    assert listed.is_admin is True
    # ...and one off the list stays regular.
    other, _ = service.register("other@test.local", "secret7")
    assert other.is_admin is False


# ----------------------------------------------------------------- endpoints


def test_admin_endpoints_reject_non_admins(env):
    admin_token, user_token = _admin_and_user(env)
    client = _client()

    assert client.get("/api/admin/places", headers=_auth_headers(user_token)).status_code == 403
    assert client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(user_token), json={"description": "hack"},
    ).status_code == 403
    # Anonymous requests fail as unauthenticated, not forbidden.
    assert client.get("/api/admin/places").status_code == 401
    assert _auth_headers(admin_token) is not None


def test_admin_can_save_and_everyone_can_read(env):
    admin_token, user_token = _admin_and_user(env)
    client = _client()

    resp = client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(admin_token),
        json={"description": "Di sản thế giới.",
              "tags": ["Biển"], "images": ["https://img.example/halong.jpg"]},
    )
    assert resp.status_code == 200
    assert resp.json()["meta"]["tags"] == ["Biển"]

    # Public read paths work for any signed-in account.
    meta = client.get(
        "/api/places/meta", headers=_auth_headers(user_token), params={"ids": "osm:node:1"}
    ).json()["meta"]
    assert meta["osm:node:1"]["description"] == "Di sản thế giới."
    tags = client.get("/api/places/tags", headers=_auth_headers(user_token)).json()["tags"]
    assert tags == [{"tag": "Biển", "count": 1}]
    by_tag = client.get(
        "/api/places/by-tag", headers=_auth_headers(user_token), params={"tag": "biển"}
    ).json()["places"]
    assert [p["id"] for p in by_tag] == ["osm:node:1"]


def test_admin_write_validates_place_and_payload(env):
    admin_token, _ = _admin_and_user(env)
    client = _client()

    assert client.put(
        "/api/admin/places/osm:none/meta",
        headers=_auth_headers(admin_token), json={"description": "x"},
    ).status_code == 404
    assert client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(admin_token), json={"images": ["notaurl"]},
    ).status_code == 422


def test_admin_list_merges_meta_and_filters_by_tag(env):
    admin_token, _ = _admin_and_user(env)
    client = _client()
    client.put(
        "/api/admin/places/osm:node:3/meta",
        headers=_auth_headers(admin_token), json={"tags": ["Đồi cát"], "images": ["https://i.example/1.jpg"]},
    )

    listed = client.get(
        "/api/admin/places", headers=_auth_headers(admin_token), params={"tag": "đồi cát"}
    ).json()
    assert listed["count"] == 1
    row = listed["places"][0]
    assert row["id"] == "osm:node:3"
    assert row["province"] == "Lâm Đồng"
    assert row["meta"]["tags"] == ["Đồi cát"]

    unfiltered = client.get(
        "/api/admin/places", headers=_auth_headers(admin_token)
    ).json()["places"]
    rows = {p["id"]: p for p in unfiltered}
    assert set(rows) == {"osm:node:1", "osm:node:2", "osm:node:3"}
    assert rows["osm:node:1"]["meta"] == {"description": "", "tags": [], "images": []}
    assert rows["osm:node:3"]["meta"]["tags"] == ["Đồi cát"]


# ------------------------------------------------------- image-only policy


def test_image_policy_store_and_with_images(env):
    assert meta_store.require_images_enabled() is False
    meta_store.set_require_images(True)
    assert meta_store.require_images_enabled() is True
    meta_store.set_require_images(False)
    assert meta_store.require_images_enabled() is False

    # "Has an image" = the dataset's own image field or an admin-curated one.
    meta_store.upsert_meta("osm:node:1", images=["https://img.example/halong.jpg"])
    # A row with tags but no images must not count as imaged.
    meta_store.upsert_meta("osm:node:2", tags=["Ga"])
    imaged = meta_store.ids_with_images()
    assert imaged == {"osm:node:1", "osm:node:3"}


def test_image_only_setting_gates_public_paths(env):
    admin_token, user_token = _admin_and_user(env)
    client = _client()
    client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(admin_token),
        json={"tags": ["Biển"], "images": ["https://img.example/halong.jpg"]},
    )
    # Tagged but imageless: hidden once the policy is on.
    client.put(
        "/api/admin/places/osm:node:2/meta",
        headers=_auth_headers(admin_token),
        json={"tags": ["Biển"]},
    )

    # Only admins may flip the switch.
    assert client.put(
        "/api/admin/settings", headers=_auth_headers(user_token),
        json={"require_images": True},
    ).status_code == 403
    assert client.put("/api/admin/settings", json={"require_images": True}).status_code == 401

    resp = client.put(
        "/api/admin/settings", headers=_auth_headers(admin_token),
        json={"require_images": True},
    )
    assert resp.status_code == 200 and resp.json() == {"require_images": True}
    settings = client.get("/api/places/settings", headers=_auth_headers(user_token)).json()
    assert settings == {"require_images": True}

    # The id list covers both curated and dataset images...
    ids = set(client.get(
        "/api/places/with-images", headers=_auth_headers(user_token)
    ).json()["ids"])
    assert ids == {"osm:node:1", "osm:node:3"}

    # ...and the public tag listing hides tagged-but-imageless places.
    by_tag = client.get(
        "/api/places/by-tag", headers=_auth_headers(user_token), params={"tag": "biển"}
    ).json()["places"]
    assert [p["id"] for p in by_tag] == ["osm:node:1"]

    # Turning it off brings them back.
    client.put(
        "/api/admin/settings", headers=_auth_headers(admin_token),
        json={"require_images": False},
    )
    by_tag = client.get(
        "/api/places/by-tag", headers=_auth_headers(user_token), params={"tag": "biển"}
    ).json()["places"]
    assert {p["id"] for p in by_tag} == {"osm:node:1", "osm:node:2"}


def test_admin_list_ignores_image_policy(env):
    """The admin page must still list imageless places - that is where the
    images get added."""
    admin_token, _ = _admin_and_user(env)
    client = _client()
    client.put(
        "/api/admin/settings", headers=_auth_headers(admin_token),
        json={"require_images": True},
    )
    listed = client.get(
        "/api/admin/places", headers=_auth_headers(admin_token)
    ).json()["places"]
    assert {p["id"] for p in listed} == {"osm:node:1", "osm:node:2", "osm:node:3"}
