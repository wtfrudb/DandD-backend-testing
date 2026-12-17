"""Интеграционные API-тесты управления боем на изолированной временной SQLite.
Запуск: python -m pytest -v tests/test_combat_api.py

Проверки соответствуют уточнённому ТЗ: лечение не выше максимума HP.
"""
from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def create_battle(api):
    r = api.post("/api/v1/encounters/", json={"title": "Combat test " + uuid4().hex})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add(api, battle_id, name, roll=10, hp=20, npc=False):
    r = api.post(f"/api/v1/encounters/{battle_id}/combatants", json={
        "name": name, "is_npc": npc, "max_hp": hp,
        "initiative_modifier": 0, "initiative_roll": roll,
    })
    assert r.status_code == 200, r.text
    return next(c for c in r.json()["combatants"] if c["name"] == name)


def start(api, battle_id):
    r = api.post(f"/api/v1/combat/{battle_id}/roll-initiative")
    assert r.status_code == 200, r.text
    return r.json()


def read(api, battle_id):
    r = api.get(f"/api/v1/encounters/{battle_id}")
    assert r.status_code == 200, r.text
    return r.json()


def hp(api, battle_id, character_id, amount):
    return api.post(f"/api/v1/combat/{battle_id}/combatants/{character_id}/hp",
                    json={"amount": amount})


def participant(data, name):
    return next(c for c in data["combatants"] if c["name"] == name)


def test_ca01_new_encounter_is_draft_round_one(api):
    encounter = read(api, create_battle(api))
    assert encounter["status"] == "draft"
    assert encounter["current_round"] == 1
    assert encounter["active_combatant_id"] is None


def test_ca02_participants_have_initial_hp(api):
    eid = create_battle(api)
    added = add(api, eid, "Маша", 15, hp=26)
    assert added["current_hp"] == 26
    assert added["is_defeated"] is False


def test_ca03_start_selects_highest_initiative(api):
    eid = create_battle(api)
    add(api, eid, "Маша", 7)
    high = add(api, eid, "Вероника", 18)
    result = start(api, eid)
    assert result["status"] == "in_progress"
    assert result["active_combatant_id"] == high["id"]


def test_ca04_next_turn_moves_to_next_participant(api):
    eid = create_battle(api)
    first = add(api, eid, "Первый", 18)
    second = add(api, eid, "Второй", 10)
    start(api, eid)
    r = api.post(f"/api/v1/combat/{eid}/next-turn")
    assert r.status_code == 200, r.text
    assert r.json()["active_combatant_id"] == second["id"]
    assert r.json()["current_round"] == 1


def test_ca05_next_turn_after_last_increments_round(api):
    eid = create_battle(api)
    first = add(api, eid, "Первый", 18)
    add(api, eid, "Второй", 10)
    start(api, eid)
    a = api.post(f"/api/v1/combat/{eid}/next-turn")
    assert a.status_code == 200, a.text
    b = api.post(f"/api/v1/combat/{eid}/next-turn")
    assert b.status_code == 200, b.text
    assert b.json()["active_combatant_id"] == first["id"]
    assert b.json()["current_round"] == 2


def test_ca06_damage_decreases_hp(api):
    eid = create_battle(api)
    p = add(api, eid, "Маша", 12, hp=20)
    r = hp(api, eid, p["id"], -7)
    assert r.status_code == 200, r.text
    assert participant(r.json(), "Маша")["current_hp"] == 13


def test_ca07_damage_cannot_make_hp_negative(api):
    eid = create_battle(api)
    p = add(api, eid, "Маша", 12, hp=20)
    r = hp(api, eid, p["id"], -100)
    assert r.status_code == 200, r.text
    assert participant(r.json(), "Маша")["current_hp"] == 0
    assert participant(r.json(), "Маша")["is_defeated"] is True


@pytest.mark.parametrize("damage,healing,expected", [
    (0, 1, 20), (0, 15, 20), (7, 3, 16), (7, 30, 20),
])
def test_ca08_healing_capped_at_max_hp(api, damage, healing, expected):
    """CA-08: API применяет лечение, но не увеличивает HP выше максимума."""
    eid = create_battle(api)
    p = add(api, eid, "Маша", 12, hp=20)
    if damage:
        damaged = hp(api, eid, p["id"], -damage)
        assert damaged.status_code == 200, damaged.text
        assert participant(damaged.json(), "Маша")["current_hp"] == 20 - damage
    healed = hp(api, eid, p["id"], healing)
    assert healed.status_code == 200, healed.text
    actual = participant(healed.json(), "Маша")["current_hp"]
    assert actual == expected, (
        f"Лечение после урона {damage} на {healing}: ожидалось {expected}, "
        f"получено {actual}"
    )


def test_ca09_healing_revives_defeated_participant(api):
    eid = create_battle(api)
    player = add(api, eid, "Маша", 13, hp=20)
    add(api, eid, "Гоблин", 8, hp=10, npc=True)
    start(api, eid)
    down = hp(api, eid, player["id"], -20)
    assert down.status_code == 200, down.text
    healed = hp(api, eid, player["id"], 5)
    assert healed.status_code == 200, healed.text
    character = participant(healed.json(), "Маша")
    assert character["current_hp"] == 5 and character["is_defeated"] is False


def test_ca10_new_player_waits_until_next_round_then_takes_turn(api):
    """ТЗ: участник, добавленный в активный бой, ходит со следующего раунда."""
    eid = create_battle(api)
    first = add(api, eid, "Первый", 17)
    add(api, eid, "Второй", 8)
    start(api, eid)
    new = add(api, eid, "Новый игрок", 12)
    # Сейчас идёт первый круг: новый участник не должен получить ход немедленно.
    turn1 = api.post(f"/api/v1/combat/{eid}/next-turn")
    assert turn1.status_code == 200, turn1.text
    assert turn1.json()["current_round"] == 1
    assert turn1.json()["active_combatant_id"] != new["id"]
    # Во втором круге новый участник включается в определённое инициативой место.
    turn2 = api.post(f"/api/v1/combat/{eid}/next-turn")
    assert turn2.status_code == 200, turn2.text
    assert turn2.json()["current_round"] == 2
    turn3 = api.post(f"/api/v1/combat/{eid}/next-turn")
    assert turn3.status_code == 200, turn3.text
    assert turn3.json()["active_combatant_id"] == new["id"], (
        "НАРУШЕНИЕ ТЗ: новый участник не получил ход во втором раунде"
    )


def test_ca11_new_npc_gets_generated_initiative_next_round(api):
    """ТЗ: NPC, добавленный в активный бой, автоматически получает инициативу."""
    eid = create_battle(api)
    add(api, eid, "Первый", 17)
    add(api, eid, "Второй", 8)
    start(api, eid)
    new = add(api, eid, "Новый NPC", roll=None, npc=True)
    data = read(api, eid)
    current = participant(data, "Новый NPC")
    assert current["total_initiative"] is not None, (
        "НАРУШЕНИЕ ТЗ: NPC не получил автоматически сгенерированную инициативу при добавлении"
    )
    assert 1 <= current["total_initiative"] <= 20
    assert data["current_round"] == 1


def test_ca12_manual_finish_persists_status_and_timestamp(api):
    eid = create_battle(api)
    add(api, eid, "Игрок", 9)
    start(api, eid)
    r = api.patch(f"/api/v1/encounters/{eid}/status", json={"status": "completed"})
    assert r.status_code == 200, r.text
    saved = read(api, eid)
    assert saved["status"] == "completed"
    assert saved["finished_at"] is not None
    assert saved["active_combatant_id"] is None


def test_ca13_delete_participant_does_not_delete_library_character(api):
    eid = create_battle(api)
    name = "Hero_" + uuid4().hex
    r = api.post("/api/v1/characters/", json={
        "name": name, "type": "player", "initiative_modifier": 0, "max_hp": 20,
    })
    assert r.status_code == 201, r.text
    char_id = r.json()["id"]
    r = api.post(f"/api/v1/encounters/{eid}/combatants/character", json={
        "character_id": char_id, "initiative_roll": 12,
    })
    assert r.status_code == 200, r.text
    combatant_id = next(c["id"] for c in r.json()["combatants"] if c["name"] == name)
    deleted = api.delete(f"/api/v1/encounters/{eid}/combatants/{combatant_id}")
    assert deleted.status_code == 204, deleted.text
    remaining = api.get(f"/api/v1/characters/{char_id}")
    assert remaining.status_code == 200, remaining.text
    assert remaining.json()["name"] == name


def test_ca14_unknown_combatant_hp_returns_404(api):
    eid = create_battle(api)
    response = hp(api, eid, str(uuid4()), -5)
    assert response.status_code == 404, response.text


def test_ca15_invalid_hp_amount_rejected(api):
    eid = create_battle(api)
    p = add(api, eid, "Игрок", 10)
    r = api.post(f"/api/v1/combat/{eid}/combatants/{p['id']}/hp", json={"amount": "bad"})
    assert r.status_code == 422, r.text
