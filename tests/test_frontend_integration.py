"""D&D: real HTTP integration of the frontend ApiClient with the actual Backend.

Copy this file to DandD-main/tests and run from DandD-main:
    python -m pytest -v tests/test_frontend_integration.py

Imports backend_url from existing test_smoke.py, so the real Backend is started
with a temporary SQLite DB. It does NOT use your working database.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
from test_smoke import backend_url  # noqa: F401 - pytest fixture

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _get_front_api_module():
    candidates = []
    if os.environ.get("DND_FRONTEND_DIR"):
        candidates.append(Path(os.environ["DND_FRONTEND_DIR"]))
    candidates += [
        BACKEND_ROOT.parent / "FrontDD-main",
        BACKEND_ROOT / "FrontDD-main",
    ]
    for folder in candidates:
        if (folder / "api.py").is_file():
            spec = importlib.util.spec_from_file_location("dnd_frontend_api_integration", folder / "api.py")
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            return module
    pytest.fail(
        "Не найден FrontDD-main/api.py. Распакуйте FrontDD-main РЯДОМ с DandD-main "
        "или укажите в PowerShell: $env:DND_FRONTEND_DIR = 'C:\\путь\\FrontDD-main'"
    )


@pytest.fixture(scope="module")
def front_module():
    return _get_front_api_module()


@pytest.fixture(scope="module")
def front(front_module, backend_url):
    return front_module.ApiClient(backend_url)


def unique(prefix):
    return prefix + "_" + uuid4().hex[:12]


def player(front, name=None, hp=20, modifier=0):
    return front.create_character({
        "name": name or unique("ИнтИгрок"),
        "type": "player", "initiative_modifier": modifier, "max_hp": hp,
    })


def monster(front, name=None, hp=14, modifier=0):
    return front.create_monster({
        "name": name or unique("ИнтМонстр"),
        "type": "npc", "initiative_modifier": modifier, "max_hp": hp,
        "description": "Монстр интеграционного теста",
    })


def encounter(front):
    return front.create_encounter(unique("Интеграционный бой"))


def add_two(front):
    e = encounter(front)
    p = player(front)
    m = monster(front)
    front.add_character(e["id"], p["id"], 16)
    front.add_monster(e["id"], m["id"])
    return e, p, m


def by_id(items, id_):
    return next(i for i in items if i["id"] == id_)


def test_fi01_client_loads_three_catalogs(front):
    """Frontend can load all three top-level sections through real HTTP."""
    assert isinstance(front.characters(), list)
    assert isinstance(front.monsters(), list)
    assert isinstance(front.encounters(), list)


def test_fi02_create_player_visible_in_catalog(front):
    p = player(front, modifier=3)
    saved = by_id(front.characters(), p["id"])
    assert saved["name"] == p["name"]
    assert saved["initiative_modifier"] == 3
    assert saved["type"] == "player"


def test_fi03_create_monster_visible_in_catalog(front):
    m = monster(front)
    saved = by_id(front.monsters(), m["id"])
    assert saved["type"] == "npc"
    assert saved["description"] == "Монстр интеграционного теста"


def test_fi04_frontend_updates_player(front):
    p = player(front)
    new_name = unique("НовыйИгрок")
    updated = front.update_character(p["id"], {"name": new_name, "max_hp": 33})
    assert updated["name"] == new_name
    assert by_id(front.characters(), p["id"])["max_hp"] == 33


def test_fi05_frontend_updates_monster_hp(front):
    m = monster(front)
    updated = front.update_monster(m["id"], {"max_hp": 42})
    assert updated["max_hp"] == 42
    assert by_id(front.monsters(), m["id"])["max_hp"] == 42


def test_fi06_frontend_deletes_player(front):
    p = player(front)
    assert front.delete_character(p["id"]) is None
    assert all(c["id"] != p["id"] for c in front.characters())


def test_fi07_frontend_deletes_monster(front):
    m = monster(front)
    assert front.delete_monster(m["id"]) is None
    assert all(c["id"] != m["id"] for c in front.monsters())


def test_fi08_create_encounter_draft(front):
    e = encounter(front)
    refreshed = front.encounter(e["id"])
    assert refreshed["status"] == "draft"
    assert refreshed["current_round"] == 1


def test_fi09_add_both_kinds_of_participants_persists(front):
    e, p, m = add_two(front)
    combatants = front.encounter(e["id"])["combatants"]
    assert any(c["character_id"] == p["id"] and not c["is_npc"] for c in combatants)
    assert any(c["monster_template_id"] == m["id"] and c["is_npc"] for c in combatants)


def test_fi10_initiative_started_from_frontend(front):
    e, p, m = add_two(front)
    launched = front.roll_initiative(e["id"])
    assert launched["status"] == "in_progress"
    assert launched["active_combatant_id"] is not None
    assert len(launched["combatants"]) == 2
    assert all(c["total_initiative"] is not None for c in launched["combatants"])


def test_fi11_frontend_damage_decreases_hp(front):
    e, p, m = add_two(front)
    started = front.roll_initiative(e["id"])
    target = next(c for c in started["combatants"] if c["character_id"] == p["id"])
    changed = front.update_hp(e["id"], target["id"], -4)
    assert by_id(changed["combatants"], target["id"])["current_hp"] == 16


def test_fi12_next_turn_is_available_from_frontend(front):
    e, p, m = add_two(front)
    started = front.roll_initiative(e["id"])
    first_id = started["active_combatant_id"]
    nxt = front.next_turn(e["id"])
    assert nxt["status"] == "in_progress"
    assert nxt["active_combatant_id"] != first_id


def test_fi13_finish_visible_in_history_and_export(front):
    e, p, m = add_two(front)
    front.roll_initiative(e["id"])
    finished = front.finish_encounter(e["id"])
    assert finished["status"] == "completed"
    assert finished["finished_at"] is not None
    assert by_id(front.encounters(), e["id"])["status"] == "completed"
    exported = front.export_encounter(e["id"])
    assert exported["encounter"]["status"] == "completed"
    assert len(exported["combatants"]) == 2
    assert isinstance(exported["history_log"], list)


def test_fi14_api_404_is_converted_to_readable_frontend_error(front, front_module):
    with pytest.raises(front_module.ApiError, match=r"404"):
        front.encounter(str(uuid4()))


def test_fi15_invalid_health_type_is_a_readable_frontend_error(front, front_module):
    e, p, m = add_two(front)
    front.roll_initiative(e["id"])
    target = front.encounter(e["id"])["combatants"][0]
    with pytest.raises(front_module.ApiError, match=r"422"):
        front.update_hp(e["id"], target["id"], "invalid-amount")


def test_fi16_new_frontend_client_reads_persisted_history(front, front_module, backend_url):
    e = encounter(front)
    front.finish_encounter(e["id"])
    another_client = front_module.ApiClient(backend_url)
    assert by_id(another_client.encounters(), e["id"])["status"] == "completed"


def test_fi17_add_character_response_contains_new_member(front):
    """Known BUG-010: POST response should show newly added member, like GET."""
    e = encounter(front)
    p = player(front)
    added_response = front.add_character(e["id"], p["id"], 11)
    assert any(c["character_id"] == p["id"] for c in front.encounter(e["id"])["combatants"])
    assert any(c["character_id"] == p["id"] for c in added_response["combatants"]), (
        "BUG-010: POST возвращает устаревший список участников (GET уже показывает персонажа)"
    )


def test_fi18_frontend_client_can_edit_only_monster_description(front):
    """Known BUG-013: monster description-only PATCH must be accepted by Backend."""
    m = monster(front)
    changed = front.update_monster(m["id"], {"description": "Новое описание"})
    assert changed["description"] == "Новое описание"
    assert by_id(front.monsters(), m["id"])["description"] == "Новое описание"
