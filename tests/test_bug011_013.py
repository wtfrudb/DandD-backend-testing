"""HTTP-регрессия BUG-011/012/013: шаблоны монстров и описание.

Использует тестовый сервер и временную SQLite-базу из test_smoke.py.
"""
from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401

BASE = "/api/v1/monsters/"


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def payload(**overrides):
    data = {
        "name": "Монстр_" + uuid4().hex[:12],
        "type": "npc",
        "max_hp": 15,
        "initiative_modifier": -2,
        "description": "Изначальное описание",
    }
    data.update(overrides)
    return data


def create(api, **overrides):
    response = api.post(BASE, json=payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("name", ["", "   ", "\t\n"])
def test_bug011_blank_monster_name_rejected_on_create(api, name):
    response = api.post(BASE, json=payload(name=name))
    assert response.status_code == 422, response.text


def test_bug011_blank_monster_name_rejected_on_update(api):
    monster = create(api)
    response = api.patch(BASE + monster["id"], json={"name": "   "})
    assert response.status_code == 422, response.text
    assert api.get(BASE + monster["id"]).json()["name"] == monster["name"]


def test_bug011_create_trims_outer_spaces(api):
    name = "Гоблин_" + uuid4().hex[:8]
    monster = create(api, name="   " + name + "   ")
    assert monster["name"] == name


def test_bug011_update_trims_outer_spaces(api):
    monster = create(api)
    name = "Орк_" + uuid4().hex[:8]
    response = api.patch(BASE + monster["id"], json={"name": " " + name + " "})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == name


@pytest.mark.parametrize("type_", ["player", "wizard", "NPC", "npc "])
def test_bug012_invalid_monster_type_rejected(api, type_):
    response = api.post(BASE, json=payload(type=type_))
    assert response.status_code == 422, response.text


def test_bug012_valid_npc_and_default_npc_accepted(api):
    assert create(api, type="npc")["type"] == "npc"
    data = payload()
    data.pop("type")
    response = api.post(BASE, json=data)
    assert response.status_code == 201, response.text
    assert response.json()["type"] == "npc"


def test_bug013_patch_description_alone_saves_and_can_be_read(api):
    monster = create(api)
    response = api.patch(BASE + monster["id"], json={"description": "Новое описание"})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["description"] == "Новое описание"
    assert updated["name"] == monster["name"]
    assert updated["max_hp"] == monster["max_hp"]
    assert api.get(BASE + monster["id"]).json()["description"] == "Новое описание"


def test_bug013_patch_description_can_be_cleared(api):
    monster = create(api)
    response = api.patch(BASE + monster["id"], json={"description": None})
    assert response.status_code == 200, response.text
    assert response.json()["description"] is None
    assert api.get(BASE + monster["id"]).json()["description"] is None


def test_bug013_patch_description_empty_string_allowed(api):
    monster = create(api)
    response = api.patch(BASE + monster["id"], json={"description": ""})
    assert response.status_code == 200, response.text
    assert response.json()["description"] == ""


def test_bug013_empty_patch_is_still_rejected(api):
    monster = create(api)
    response = api.patch(BASE + monster["id"], json={})
    assert response.status_code == 400, response.text


def test_bug013_existing_monster_fields_still_patch(api):
    monster = create(api)
    response = api.patch(BASE + monster["id"], json={"max_hp": 33, "initiative_modifier": 4})
    assert response.status_code == 200, response.text
    assert response.json()["max_hp"] == 33
    assert response.json()["initiative_modifier"] == 4
    assert response.json()["description"] == "Изначальное описание"
