"""Tests of the optional description for players and character-library NPCs.

Run from DandD-main:
    python -m pytest -v tests/test_character_description.py

The HTTP tests use the temporary SQLite DB from test_smoke.py.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.engine import URL
from test_smoke import backend_url  # noqa: F401

BASE = "/api/v1/characters/"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def data(kind="player", **changes):
    result = {
        "name": "Герой_" + uuid4().hex[:10],
        "type": kind,
        "max_hp": 24,
        "initiative_modifier": 3,
    }
    result.update(changes)
    return result


def created(api, kind="player", **changes):
    response = api.post(BASE, json=data(kind, **changes))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("kind", ["player", "npc"])
def test_cd01_description_created_and_read_for_both_character_types(api, kind):
    description = "Высший эльф, следопыт. История и способности персонажа."
    character = created(api, kind, description=description)
    assert character["description"] == description
    assert api.get(BASE + character["id"]).json()["description"] == description
    assert any(
        c["id"] == character["id"] and c["description"] == description
        for c in api.get(BASE).json()
    )


def test_cd02_old_client_without_description_is_supported(api):
    character = created(api)
    assert character["description"] is None
    assert api.get(BASE + character["id"]).json()["description"] is None


def test_cd03_patch_description_only_keeps_other_fields(api):
    character = created(api, description="Старое описание")
    response = api.patch(BASE + character["id"], json={"description": "Новое описание"})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["description"] == "Новое описание"
    for field in ("name", "type", "max_hp", "initiative_modifier"):
        assert updated[field] == character[field]
    assert api.get(BASE + character["id"]).json()["description"] == "Новое описание"


def test_cd04_description_can_be_cleared_with_null(api):
    character = created(api, description="Было описание")
    response = api.patch(BASE + character["id"], json={"description": None})
    assert response.status_code == 200, response.text
    assert response.json()["description"] is None
    assert api.get(BASE + character["id"]).json()["description"] is None


def test_cd05_empty_description_is_allowed(api):
    character = created(api, description="Что-то")
    response = api.patch(BASE + character["id"], json={"description": ""})
    assert response.status_code == 200, response.text
    assert response.json()["description"] == ""


def test_cd06_empty_patch_still_rejected(api):
    character = created(api)
    response = api.patch(BASE + character["id"], json={})
    assert response.status_code == 400, response.text


def test_cd07_other_updates_preserve_description(api):
    character = created(api, description="Не менять")
    response = api.patch(BASE + character["id"], json={"max_hp": 35})
    assert response.status_code == 200, response.text
    assert response.json()["max_hp"] == 35
    assert response.json()["description"] == "Не менять"


def test_cd08_null_on_non_description_field_keeps_old_behavior(api):
    character = created(api, description="Сохранится")
    response = api.patch(BASE + character["id"], json={"name": None})
    assert response.status_code == 400, response.text
    assert api.get(BASE + character["id"]).json()["name"] == character["name"]


def test_cd09_description_supports_multiline_and_unicode(api):
    description = "Рост: 180\nРаса: эльф 🧝\nОсобенности: скрытный"
    character = created(api, description=description)
    assert character["description"] == description
    assert api.get(BASE + character["id"]).json()["description"] == description


def test_cd10_migration_preserves_existing_character_records():
    """Upgrade an already-populated pre-description SQLite DB, not an empty one."""
    with tempfile.TemporaryDirectory(prefix="dnd_description_migration_") as td:
        db_path = Path(td) / "migration_test.db"
        url = URL.create("sqlite+aiosqlite", database=db_path.as_posix()).render_as_string(hide_password=False)
        env = os.environ.copy()
        env["DATABASE_URL"] = url
        env["LOCALAPPDATA"] = td

        def migrate(target):
            completed = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", target],
                cwd=ROOT, env=env, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            assert completed.returncode == 0, completed.stdout + "\n" + completed.stderr

        migrate("43146525fa99")
        character_id = uuid4().hex
        with closing(sqlite3.connect(db_path)) as con, con:
            con.execute(
                "INSERT INTO characters (id, name, type, initiative_modifier, max_hp) VALUES (?, ?, ?, ?, ?)",
                (character_id, "Старый персонаж", "player", 2, 15),
            )
            con.commit()

        migrate("head")
        with closing(sqlite3.connect(db_path)) as con, con:
            row = con.execute(
                "SELECT name, type, initiative_modifier, max_hp, description "
                "FROM characters WHERE id = ?", (character_id,),
            ).fetchone()
            assert row == ("Старый персонаж", "player", 2, 15, None)
            con.execute(
                "UPDATE characters SET description = ? WHERE id = ?",
                ("Новое описание", character_id),
            )
            assert con.execute(
                "SELECT description FROM characters WHERE id = ?", (character_id,),
            ).fetchone()[0] == "Новое описание"
