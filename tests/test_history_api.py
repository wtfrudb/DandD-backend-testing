"""D&D Combat Assistant — API / интеграционные тесты истории боёв.

Каждый тест создаёт собственные сущности. Все запросы выполняются только против
временного тестового Backend из test_smoke.backend_url.
Запуск: python -m pytest -v tests/test_history_api.py
"""
from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401 — fixture из уже существующего набора


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def checked(response, status=200):
    assert response.status_code == status, (response.status_code, response.text)
    return response.json() if status != 204 else None


def create_battle(api, title=None):
    name = title or "History_" + uuid4().hex
    return checked(api.post("/api/v1/encounters/", json={"title": name}), 201)


def read_battle(api, battle_id):
    return checked(api.get(f"/api/v1/encounters/{battle_id}"))


def export_battle(api, battle_id):
    return checked(api.get(f"/api/v1/encounters/{battle_id}/export"))


def finish_battle(api, battle_id):
    return checked(api.patch(f"/api/v1/encounters/{battle_id}/status", json={"status": "completed"}))


def add_direct(api, battle_id, name, *, hp=20, roll=12, npc=False):
    checked(api.post(f"/api/v1/encounters/{battle_id}/combatants", json={
        "name": name, "is_npc": npc, "max_hp": hp,
        "initiative_modifier": 0, "initiative_roll": roll,
    }))
    return next(c for c in read_battle(api, battle_id)["combatants"] if c["name"] == name)


def hp(api, battle_id, participant_id, amount):
    return checked(api.post(
        f"/api/v1/combat/{battle_id}/combatants/{participant_id}/hp", json={"amount": amount}
    ))


def start(api, battle_id):
    return checked(api.post(f"/api/v1/combat/{battle_id}/roll-initiative"))


def create_library_character(api, name=None):
    return checked(api.post("/api/v1/characters/", json={
        "name": name or "HistoricalHero_" + uuid4().hex,
        "type": "player", "max_hp": 30, "initiative_modifier": 0,
    }), 201)


def create_monster_template(api, name=None):
    return checked(api.post("/api/v1/monsters/", json={
        "name": name or "Monster_" + uuid4().hex,
        "type": "npc", "max_hp": 17, "initiative_modifier": 1,
        "description": "Историческая проверка",
    }), 201)


def test_h01_created_battle_can_be_read_by_id(api):
    battle = create_battle(api)
    result = read_battle(api, battle["id"])
    assert result["id"] == battle["id"] and result["title"] == battle["title"]


def test_h02_created_battle_appears_in_list(api):
    battle = create_battle(api)
    all_battles = checked(api.get("/api/v1/encounters/"))
    assert any(c["id"] == battle["id"] for c in all_battles)


def test_h03_completed_status_and_timestamp_survive_get(api):
    battle = create_battle(api)
    finish_battle(api, battle["id"])
    saved = read_battle(api, battle["id"])
    assert saved["status"] == "completed" and saved["finished_at"] is not None


def test_h04_completed_battle_is_available_in_list(api):
    battle = create_battle(api)
    finish_battle(api, battle["id"])
    result = checked(api.get("/api/v1/encounters/"))
    item = next(c for c in result if c["id"] == battle["id"])
    assert item["status"] == "completed" and item["finished_at"] is not None


def test_h05_repeated_finish_preserves_original_finish_time(api):
    battle = create_battle(api)
    first = finish_battle(api, battle["id"])
    second = finish_battle(api, battle["id"])
    # SQLite может вернуть один и тот же момент как UTC с Z или без него.
    # Проверяем неизменность даты и времени, а не буквальный формат ответа.
    assert second["finished_at"].removesuffix("Z") == first["finished_at"].removesuffix("Z")


def test_h06_finishing_battle_clears_active_participant(api):
    battle = create_battle(api)
    add_direct(api, battle["id"], "First", roll=15)
    start(api, battle["id"])
    finished = finish_battle(api, battle["id"])
    assert finished["active_combatant_id"] is None
    assert read_battle(api, battle["id"])["active_combatant_id"] is None


def test_h07_export_of_draft_is_valid_json_structure(api):
    battle = create_battle(api)
    data = export_battle(api, battle["id"])
    assert set(("encounter", "combatants", "history_log")).issubset(data)
    assert data["encounter"]["id"] == battle["id"]
    assert data["encounter"]["status"] == "draft"


def test_h08_export_contains_completed_status_and_timestamp(api):
    battle = create_battle(api)
    finish_battle(api, battle["id"])
    data = export_battle(api, battle["id"])
    assert data["encounter"]["status"] == "completed"
    assert data["encounter"]["finished_at"] is not None


def test_h09_export_preserves_participants_snapshot(api):
    battle = create_battle(api)
    a = add_direct(api, battle["id"], "Knight", hp=28)
    b = add_direct(api, battle["id"], "Goblin", hp=9, npc=True)
    finish_battle(api, battle["id"])
    participants = {c["id"]: c for c in export_battle(api, battle["id"])["combatants"]}
    assert participants[a["id"]]["name"] == "Knight"
    assert participants[a["id"]]["max_hp"] == 28
    assert participants[b["id"]]["name"] == "Goblin"
    assert participants[b["id"]]["is_npc"] is True


def test_h10_export_saves_latest_hp_and_defeated_flag(api):
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Wounded", hp=12)
    hp(api, battle["id"], p["id"], -20)
    finish_battle(api, battle["id"])
    entry = next(c for c in export_battle(api, battle["id"])["combatants"] if c["id"] == p["id"])
    assert entry["current_hp"] == 0 and entry["is_defeated"] is True


def test_h11_damage_event_is_in_history_with_amount_and_target(api):
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Target")
    hp(api, battle["id"], p["id"], -7)
    events = export_battle(api, battle["id"])["history_log"]
    assert any(e["event_type"] == "damage" and e["target_id"] == p["id"]
               and e["payload"].get("amount") == 7 and e["payload"].get("new_hp") == 13
               for e in events)


def test_h12_heal_event_is_in_history_with_amount(api):
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Patient")
    hp(api, battle["id"], p["id"], -7)
    hp(api, battle["id"], p["id"], 4)
    events = export_battle(api, battle["id"])["history_log"]
    assert any(e["event_type"] == "heal" and e["target_id"] == p["id"]
               and e["payload"].get("amount") == 4 and e["payload"].get("new_hp") == 17
               for e in events)


def test_h13_turn_change_saved_with_new_round(api):
    battle = create_battle(api)
    add_direct(api, battle["id"], "One", roll=15)
    add_direct(api, battle["id"], "Two", roll=7)
    start(api, battle["id"])
    next_state = checked(api.post(f"/api/v1/combat/{battle['id']}/next-turn"))
    events = export_battle(api, battle["id"])["history_log"]
    assert any(e["event_type"] == "turn_change"
               and e["payload"].get("next_round") == next_state["current_round"]
               for e in events)


def test_h14_combat_events_still_present_after_completion(api):
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Survivor")
    hp(api, battle["id"], p["id"], -3)
    before = export_battle(api, battle["id"])["history_log"]
    finish_battle(api, battle["id"])
    after = export_battle(api, battle["id"])["history_log"]
    assert len(after) == len(before) and len(after) > 0
    assert {e["id"] for e in after} == {e["id"] for e in before}


def test_h15_deleted_library_character_keeps_historical_snapshot(api):
    """Ключевое ТЗ: удаление персонажа из библиотеки не стирает прошлый бой."""
    battle = create_battle(api)
    hero = create_library_character(api)
    checked(api.post(f"/api/v1/encounters/{battle['id']}/combatants/character", json={
        "character_id": hero["id"], "initiative_roll": 12,
    }))
    # Отдельный GET: POST добавления персонажа известен как BUG-010.
    combatant = next(c for c in read_battle(api, battle["id"])["combatants"]
                    if c["character_id"] == hero["id"])
    finish_battle(api, battle["id"])
    assert api.delete(f"/api/v1/characters/{hero['id']}").status_code == 204
    assert api.get(f"/api/v1/characters/{hero['id']}").status_code == 404
    old_battle = read_battle(api, battle["id"])
    assert old_battle["status"] == "completed"
    assert any(c["id"] == combatant["id"] and c["name"] == hero["name"]
               for c in old_battle["combatants"]), (
        "НАРУШЕНИЕ ТЗ: исчез исторический участник после удаления из библиотеки"
    )
    exported = export_battle(api, battle["id"])
    assert any(c["id"] == combatant["id"] and c["name"] == hero["name"]
               for c in exported["combatants"])


def test_h16_battles_have_independent_identifiers_and_exports(api):
    a = create_battle(api)
    b = create_battle(api)
    add_direct(api, a["id"], "Only_in_A")
    finish_battle(api, a["id"])
    finish_battle(api, b["id"])
    assert a["id"] != b["id"]
    assert len(export_battle(api, a["id"])["combatants"]) == 1
    assert export_battle(api, b["id"])["combatants"] == []


def test_h17_older_completed_battle_survives_new_encounter(api):
    old = create_battle(api)
    finish_battle(api, old["id"])
    create_battle(api)
    assert read_battle(api, old["id"])["status"] == "completed"


def test_h18_unknown_battle_get_returns_404(api):
    assert api.get(f"/api/v1/encounters/{uuid4()}").status_code == 404


def test_h19_unknown_battle_export_returns_404(api):
    assert api.get(f"/api/v1/encounters/{uuid4()}/export").status_code == 404


def test_h20_invalid_id_returns_422(api):
    assert api.get("/api/v1/encounters/not-a-uuid").status_code == 422


def test_h21_invalid_encounter_status_is_rejected(api):
    battle = create_battle(api)
    assert api.patch(f"/api/v1/encounters/{battle['id']}/status",
                     json={"status": "archived-not-valid"}).status_code == 422
    assert read_battle(api, battle["id"])["status"] == "draft"


def test_h22_unknown_battle_status_update_returns_404(api):
    assert api.patch(f"/api/v1/encounters/{uuid4()}/status",
                     json={"status": "completed"}).status_code == 404


def test_h23_export_history_stays_after_removing_target_from_battle(api):
    """Записи событий должны сохраняться даже после удаления участника из боя."""
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Removed")
    hp(api, battle["id"], p["id"], -5)
    before = export_battle(api, battle["id"])["history_log"]
    assert len(before) == 1
    assert api.delete(f"/api/v1/encounters/{battle['id']}/combatants/{p['id']}").status_code == 204
    after = export_battle(api, battle["id"])["history_log"]
    assert len(after) == 1 and after[0]["id"] == before[0]["id"]
    assert after[0]["payload"] == before[0]["payload"]


def test_h24_monster_template_deletion_preserves_completed_battle(api):
    battle = create_battle(api)
    monster = create_monster_template(api)
    checked(api.post(f"/api/v1/encounters/{battle['id']}/combatants/monster", json={
        "monster_template_id": monster["id"],
    }))
    # По BUG-010 ориентируемся на отдельный GET, не на ответ POST.
    participants = read_battle(api, battle["id"])["combatants"]
    assert any(c["name"] == monster["name"] for c in participants)
    finish_battle(api, battle["id"])
    assert api.delete(f"/api/v1/monsters/{monster['id']}").status_code == 204
    data = export_battle(api, battle["id"])
    assert any(c["name"] == monster["name"] for c in data["combatants"]), (
        "История потеряла монстра после удаления шаблона"
    )


def test_h25_autofinished_encounter_is_exported_as_completed(api):
    battle = create_battle(api)
    add_direct(api, battle["id"], "Hero", npc=False, roll=18)
    enemy = add_direct(api, battle["id"], "Enemy", npc=True, roll=7, hp=6)
    start(api, battle["id"])
    result = hp(api, battle["id"], enemy["id"], -6)
    assert result["status"] == "completed", (
        "Ожидалось автоматическое завершение после поражения всех NPC"
    )
    data = export_battle(api, battle["id"])
    assert data["encounter"]["status"] == "completed"
    assert data["encounter"]["finished_at"] is not None
    assert any(e["event_type"] == "damage" for e in data["history_log"])


def test_h26_fresh_battle_has_no_fictitious_history_events(api):
    battle = create_battle(api)
    assert export_battle(api, battle["id"])["history_log"] == []


def test_h27_failed_hp_request_does_not_create_history_event(api):
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Target")
    r = api.post(f"/api/v1/combat/{battle['id']}/combatants/{p['id']}/hp",
                 json={"amount": "not-a-number"})
    assert r.status_code == 422, r.text
    assert export_battle(api, battle["id"])["history_log"] == []


def test_h28_two_hp_events_both_recorded_once(api):
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Target")
    hp(api, battle["id"], p["id"], -5)
    hp(api, battle["id"], p["id"], 3)
    events = export_battle(api, battle["id"])["history_log"]
    assert len(events) == 2
    assert {e["event_type"] for e in events} == {"damage", "heal"}
    assert len({e["id"] for e in events}) == 2


def test_h29_export_history_events_have_essential_metadata(api):
    battle = create_battle(api)
    p = add_direct(api, battle["id"], "Target")
    hp(api, battle["id"], p["id"], -1)
    e = export_battle(api, battle["id"])["history_log"][0]
    assert e["round"] == 1 and e["created_at"] is not None
    assert e["id"] and e["payload"] == {"amount": 1, "new_hp": 19}
