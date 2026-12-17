"""Дополнительные HTTP-тесты исправления BUG-001, BUG-002, BUG-003.

Запуск:
    python -m pytest -v tests/test_bug001_003.py
Тестовый сервер запускается с отдельной временной базой SQLite.
"""
from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401

URL = "/api/v1/characters/"


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def body(name, character_type="player"):
    return {"name": name, "type": character_type, "initiative_modifier": 3, "max_hp": 20}


def new_name():
    return "Герой_" + uuid4().hex[:12]


def create(api, name=None):
    response = api.post(URL, json=body(name or new_name()))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("blank_name", ["", "   ", "\t\n"])
def test_bug002_blank_name_is_rejected_on_create(api, blank_name):
    response = api.post(URL, json=body(blank_name))
    assert response.status_code == 422, response.text


def test_bug002_blank_name_is_rejected_on_update(api):
    character = create(api)
    response = api.patch(URL + character["id"], json={"name": "   "})
    assert response.status_code == 422, response.text
    assert api.get(URL + character["id"]).json()["name"] == character["name"]


def test_bug001_duplicate_name_is_rejected_case_insensitively(api):
    original = new_name()
    create(api, original)
    response = api.post(URL, json=body("  " + original.lower() + "  "))
    assert response.status_code == 409, response.text


def test_bug001_rename_to_existing_name_is_rejected(api):
    first = create(api)
    second = create(api)
    response = api.patch(URL + second["id"], json={"name": first["name"].swapcase()})
    assert response.status_code == 409, response.text
    assert api.get(URL + second["id"]).json()["name"] == second["name"]


def test_bug001_updating_own_name_is_allowed(api):
    character = create(api)
    response = api.patch(URL + character["id"], json={"name": "  " + character["name"] + "  "})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == character["name"]


def test_bug002_create_strips_outer_spaces(api):
    name = new_name()
    response = api.post(URL, json=body("  " + name + "  "))
    assert response.status_code == 201, response.text
    assert response.json()["name"] == name


@pytest.mark.parametrize("invalid_type", ["wizard", "monster", "admin", "npc "])
def test_bug003_unknown_character_type_is_rejected(api, invalid_type):
    response = api.post(URL, json=body(new_name(), invalid_type))
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("valid_type", ["player", "npc"])
def test_bug003_valid_character_type_is_accepted(api, valid_type):
    response = api.post(URL, json=body(new_name(), valid_type))
    assert response.status_code == 201, response.text
    assert response.json()["type"] == valid_type
