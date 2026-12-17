"""Регрессия BUG-008/BUG-009: участники, добавленные в активный бой.

Изолированный настоящий HTTP Backend с временной SQLite-БД (fixture backend_url).
Запуск: python -m pytest -v tests/test_bug008_009.py
"""

from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10, trust_env=False) as client:
        yield client


def battle(api):
    response = api.post("/api/v1/encounters/", json={"title": "late_" + uuid4().hex})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add(api, encounter_id, name, roll=10, modifier=0, npc=False):
    response = api.post(f"/api/v1/encounters/{encounter_id}/combatants", json={
        "name": name,
        "is_npc": npc,
        "max_hp": 20,
        "initiative_roll": roll,
        "initiative_modifier": modifier,
    })
    assert response.status_code == 200, response.text
    return next(c for c in response.json()["combatants"] if c["name"] == name)


def start(api, encounter_id):
    response = api.post(f"/api/v1/combat/{encounter_id}/roll-initiative")
    assert response.status_code == 200, response.text
    return response.json()


def next_turn(api, encounter_id):
    response = api.post(f"/api/v1/combat/{encounter_id}/next-turn")
    assert response.status_code == 200, response.text
    return response.json()


def find(combat, name):
    return next(c for c in combat["combatants"] if c["name"] == name)


def started_two_players(api):
    eid = battle(api)
    high = add(api, eid, "Старый-17", roll=17)
    low = add(api, eid, "Старый-8", roll=8)
    started = start(api, eid)
    assert started["active_combatant_id"] == high["id"]
    return eid, high, low


def test_bug008_player_not_active_in_same_round_and_joins_in_second(api):
    eid, high, low = started_two_players(api)
    newcomer = add(api, eid, "Новый-12", roll=12)
    assert newcomer["initiative_roll"] == 12
    assert newcomer["total_initiative"] == 12
    assert newcomer["turn_order"] is None  # ждёт следующего раунда

    round1 = next_turn(api, eid)
    assert round1["current_round"] == 1
    assert round1["active_combatant_id"] == low["id"]

    round2 = next_turn(api, eid)
    assert round2["current_round"] == 2
    assert round2["active_combatant_id"] == high["id"]
    assert [c["name"] for c in sorted(round2["combatants"], key=lambda c: c["turn_order"])] == [
        "Старый-17", "Новый-12", "Старый-8"
    ]

    second = next_turn(api, eid)
    assert second["active_combatant_id"] == newcomer["id"]
    assert second["current_round"] == 2
    third = next_turn(api, eid)
    assert third["active_combatant_id"] == low["id"]
    assert third["current_round"] == 2
    fourth = next_turn(api, eid)
    assert fourth["active_combatant_id"] == high["id"]
    assert fourth["current_round"] == 3


def test_bug008_highest_newcomer_begins_next_round(api):
    eid, high, low = started_two_players(api)
    newcomer = add(api, eid, "Новый-20", roll=20, modifier=3)
    assert newcomer["total_initiative"] == 23  # 20 (d20) +3
    assert next_turn(api, eid)["active_combatant_id"] == low["id"]
    round2 = next_turn(api, eid)
    assert round2["current_round"] == 2
    assert round2["active_combatant_id"] == newcomer["id"]
    assert next_turn(api, eid)["active_combatant_id"] == high["id"]


def test_bug008_multiple_late_players_join_in_initiative_order(api):
    eid, high, low = started_two_players(api)
    ten = add(api, eid, "Новый-10", roll=10)
    twenty = add(api, eid, "Новый-20", roll=20)
    assert next_turn(api, eid)["active_combatant_id"] == low["id"]
    round2 = next_turn(api, eid)
    assert round2["current_round"] == 2
    assert round2["active_combatant_id"] == twenty["id"]
    assert next_turn(api, eid)["active_combatant_id"] == high["id"]
    assert next_turn(api, eid)["active_combatant_id"] == ten["id"]
    assert next_turn(api, eid)["active_combatant_id"] == low["id"]


def test_bug009_manual_npc_gets_rolled_immediately_but_waits(api):
    eid, high, low = started_two_players(api)
    npc = add(api, eid, "Новый NPC", roll=None, modifier=-2, npc=True)
    assert 1 <= npc["initiative_roll"] <= 20
    assert npc["total_initiative"] == npc["initiative_roll"] - 2
    assert npc["turn_order"] is None
    assert next_turn(api, eid)["active_combatant_id"] == low["id"]

    round2 = next_turn(api, eid)
    assert round2["current_round"] == 2
    assert find(round2, "Новый NPC")["turn_order"] is not None
    assert find(round2, "Новый NPC")["initiative_roll"] == npc["initiative_roll"]
    # За один полный второй раунд NPC должен получить ровно один ход.
    active_ids = [round2["active_combatant_id"]]
    while True:
        data = next_turn(api, eid)
        if data["current_round"] != 2:
            break
        active_ids.append(data["active_combatant_id"])
        assert len(active_ids) <= 3, "во втором раунде не должно быть лишних ходов"
    assert active_ids.count(npc["id"]) == 1


def test_bug009_template_npc_uses_template_modifier_and_rolls_d20(api):
    eid, high, low = started_two_players(api)
    template = api.post("/api/v1/monsters/", json={
        "name": "Тестовый гоблин", "type": "npc", "max_hp": 12,
        "initiative_modifier": 5,
    })
    assert template.status_code == 201, template.text
    response = api.post(f"/api/v1/encounters/{eid}/combatants/monster", json={
        "monster_template_id": template.json()["id"]
    })
    assert response.status_code == 200, response.text
    npc = find(response.json(), "Тестовый гоблин")
    assert npc["monster_template_id"] == template.json()["id"]
    assert 1 <= npc["initiative_roll"] <= 20
    assert npc["total_initiative"] == npc["initiative_roll"] + 5
    assert npc["turn_order"] is None
    assert next_turn(api, eid)["active_combatant_id"] == low["id"]
    round2 = next_turn(api, eid)
    assert round2["current_round"] == 2
    assert find(round2, "Тестовый гоблин")["turn_order"] is not None
    assert find(round2, "Тестовый гоблин")["initiative_roll"] == npc["initiative_roll"]


def test_bug008_character_from_library_roll_and_modifier_at_join(api):
    eid, high, low = started_two_players(api)
    character = api.post("/api/v1/characters/", json={
        "name": "Герой со щитом", "type": "player", "max_hp": 27,
        "initiative_modifier": 3,
    })
    assert character.status_code == 201, character.text
    response = api.post(f"/api/v1/encounters/{eid}/combatants/character", json={
        "character_id": character.json()["id"], "initiative_roll": 20
    })
    assert response.status_code == 200, response.text
    newcomer = find(response.json(), "Герой со щитом")
    assert newcomer["total_initiative"] == 23
    assert newcomer["turn_order"] is None
    assert next_turn(api, eid)["active_combatant_id"] == low["id"]
    new_round = next_turn(api, eid)
    assert new_round["current_round"] == 2
    assert new_round["active_combatant_id"] == newcomer["id"]


def test_bug009_same_monster_template_can_create_multiple_distinct_npcs(api):
    eid = battle(api)
    template = api.post("/api/v1/monsters/", json={
        "name": "Гоблин", "type": "npc", "max_hp": 7,
        "initiative_modifier": 0,
    })
    assert template.status_code == 201, template.text
    ids = []
    seen = set()
    for i in range(3):
        response = api.post(f"/api/v1/encounters/{eid}/combatants/monster", json={
            "monster_template_id": template.json()["id"],
            "custom_name": f"Гоблин {i+1}",
        })
        assert response.status_code == 200, response.text
        matching = [c for c in response.json()["combatants"] if c["monster_template_id"] == template.json()["id"]]
        assert len(matching) == i + 1
        new_ids = {c["id"] for c in matching} - seen
        assert len(new_ids) == 1
        ids.extend(new_ids)
        seen.update(new_ids)
    assert len(set(ids)) == 3


def test_bug008_manual_player_must_supply_roll_when_joining_active_fight(api):
    eid, high, low = started_two_players(api)
    response = api.post(f"/api/v1/encounters/{eid}/combatants", json={
        "name": "Без броска", "is_npc": False,
        "max_hp": 20, "initiative_modifier": 0,
    })
    assert response.status_code == 400, response.text
    current = api.get(f"/api/v1/encounters/{eid}")
    assert current.status_code == 200, current.text
    assert all(c["name"] != "Без броска" for c in current.json()["combatants"])
