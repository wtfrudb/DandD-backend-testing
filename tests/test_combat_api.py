"""Интеграционные API-тесты управления боем на изолированной временной SQLite.
Запуск: python -m pytest -v tests/test_combat_api.py

Часть кейсов проверяет согласованное ТЗ, а не текущее ошибочное поведение MVP.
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


@pytest.mark.parametrize("healing, expected", [(1, 21), (15, 35)])
def test_ca08_healing_not_capped_at_original_hp(api, healing, expected):
    """ТЗ: верхнего ограничения лечения нет."""
    eid = create_battle(api)
    p = add(api, eid, "Маша", 12, hp=20)
    r = hp(api, eid, p["id"], healing)
    assert r.status_code == 200, r.text
    actual = participant(r.json(), "Маша")["current_hp"]
    assert actual == expected, (
        "НАРУШЕНИЕ ТЗ: лечение ограничено исходными HP; "
        f"получено {actual}, ожидалось {expected}"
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
    """CA-13: удаление участника из боя не удаляет его из библиотеки.

    Сведения об участнике получаем отдельным GET, чтобы проверка не
    зависела от возможного устаревшего списка в ответе POST.
    """
    eid = create_battle(api)
    name = "Hero_" + uuid4().hex
    created = api.post("/api/v1/characters/", json={
        "name": name, "type": "player", "initiative_modifier": 0, "max_hp": 20,
    })
    assert created.status_code == 201, created.text
    char_id = created.json()["id"]

    added = api.post(f"/api/v1/encounters/{eid}/combatants/character", json={
        "character_id": char_id, "initiative_roll": 12,
    })
    assert added.status_code == 200, added.text

    # Проверяем реально сохранённое состояние новым запросом GET.
    saved = read(api, eid)
    matching = [c for c in saved["combatants"] if c["character_id"] == char_id]
    assert len(matching) == 1, (
        "Добавленный из библиотеки персонаж не найден при GET боя: "
        f"character_id={char_id}, участники={saved['combatants']}"
    )
    combatant_id = matching[0]["id"]

    deleted = api.delete(f"/api/v1/encounters/{eid}/combatants/{combatant_id}")
    assert deleted.status_code == 204, deleted.text

    after_delete = read(api, eid)
    assert not any(c["id"] == combatant_id for c in after_delete["combatants"]), (
        "Удалённый участник всё ещё присутствует в бою"
    )

    library_character = api.get(f"/api/v1/characters/{char_id}")
    assert library_character.status_code == 200, library_character.text
    assert library_character.json()["name"] == name


def test_ca16_add_character_response_contains_new_participant(api):
    """CA-16: POST добавления персонажа должен вернуть его в списке участников.

    GET выполняется отдельно для диагностики: если GET видит персонажа,
    а POST нет, вероятно, POST возвращает устаревшее состояние боя.
    """
    eid = create_battle(api)
    name = "ResponseCheck_" + uuid4().hex
    created = api.post("/api/v1/characters/", json={
        "name": name, "type": "player", "initiative_modifier": 0, "max_hp": 20,
    })
    assert created.status_code == 201, created.text
    char_id = created.json()["id"]

    added = api.post(f"/api/v1/encounters/{eid}/combatants/character", json={
        "character_id": char_id, "initiative_roll": 12,
    })
    assert added.status_code == 200, added.text
    post_characters = [c for c in added.json()["combatants"] if c["character_id"] == char_id]
    refreshed = read(api, eid)
    get_characters = [c for c in refreshed["combatants"] if c["character_id"] == char_id]
    assert len(get_characters) == 1, (
        "Новый персонаж отсутствует и после отдельного GET: "
        f"участники={refreshed['combatants']}"
    )
    assert len(post_characters) == 1, (
        "POST вернул устаревший список участников: GET уже видит "
        f"персонажа {char_id}, а POST ответ={added.json()['combatants']}"
    )


def test_ca14_unknown_combatant_hp_returns_404(api):
    eid = create_battle(api)
    response = hp(api, eid, str(uuid4()), -5)
    assert response.status_code == 404, response.text


def test_ca15_invalid_hp_amount_rejected(api):
    eid = create_battle(api)
    p = add(api, eid, "Игрок", 10)
    r = api.post(f"/api/v1/combat/{eid}/combatants/{p['id']}/hp", json={"amount": "bad"})
    assert r.status_code == 422, r.text
