"""Интеграционные тесты инициативы через настоящий FastAPI и временную SQLite.

Используем готовую fixture backend_url из test_smoke.py.
Запуск: python -m pytest -v tests/test_initiative_api.py
"""
from uuid import uuid4

import httpx
import pytest

from test_smoke import backend_url  # noqa: F401


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10, trust_env=False) as client:
        yield client


def create_battle(api):
    response = api.post("/api/v1/encounters/", json={"title": "Тест инициативы " + uuid4().hex})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add(api, encounter_id, name, *, roll=None, modifier=0, npc=False):
    body = {
        "name": name, "is_npc": npc, "max_hp": 20,
        "initiative_modifier": modifier, "initiative_roll": roll,
    }
    response = api.post(f"/api/v1/encounters/{encounter_id}/combatants", json=body)
    assert response.status_code == 200, response.text
    return next(c for c in response.json()["combatants"] if c["name"] == name)


def sorted_names(response):
    assert response.status_code == 200, response.text
    return [c["name"] for c in response.json()["combatants"]]


def test_ia01_roll_initiative_sorts_players_by_final_values(api):
    """IA-01: API сортирует игроков по убыванию рассчитанной инициативы."""
    battle = create_battle(api)
    add(api, battle, "Низкий", roll=3)
    add(api, battle, "Высокий", roll=16)
    add(api, battle, "Средний", roll=9)
    response = api.post(f"/api/v1/combat/{battle}/roll-initiative")
    assert sorted_names(response) == ["Высокий", "Средний", "Низкий"]
    assert response.json()["status"] == "in_progress"


def test_ia02_player_d20_roll_plus_modifier(api):
    """IA-02: игрок сообщает бросок 15, программа прибавляет +3 = 18."""
    battle = create_battle(api)
    add(api, battle, "Игрок", roll=15, modifier=3)
    response = api.post(f"/api/v1/combat/{battle}/roll-initiative")
    assert response.status_code == 200, response.text
    player = next(c for c in response.json()["combatants"] if c["name"] == "Игрок")
    assert player["initiative_roll"] == 15
    assert player["total_initiative"] == 18


def test_ia03_final_initiative_can_exceed_twenty_with_valid_roll(api):
    """IA-03: передаём d20=20, модификатор +5, получаем итог 25."""
    battle = create_battle(api)
    created = api.post("/api/v1/characters/", json={
        "name": "Игрок_" + uuid4().hex,
        "type": "player", "initiative_modifier": 5, "max_hp": 20,
    })
    assert created.status_code == 201, created.text
    response = api.post(f"/api/v1/encounters/{battle}/combatants/character", json={
        "character_id": created.json()["id"], "initiative_roll": 20,
    })
    assert response.status_code == 200, response.text
    started = api.post(f"/api/v1/combat/{battle}/roll-initiative")
    assert started.status_code == 200, started.text
    player = next(c for c in started.json()["combatants"]
                  if c["character_id"] == created.json()["id"])
    assert player["initiative_roll"] == 20
    assert player["total_initiative"] == 25


def test_ia03_raw_d20_outside_range_is_rejected(api):
    """IA-03: в поле броска кубика нельзя передавать итоговое значение 23."""
    battle = create_battle(api)
    created = api.post("/api/v1/characters/", json={
        "name": "Игрок_" + uuid4().hex,
        "type": "player", "initiative_modifier": 3, "max_hp": 20,
    })
    assert created.status_code == 201, created.text
    response = api.post(f"/api/v1/encounters/{battle}/combatants/character", json={
        "character_id": created.json()["id"], "initiative_roll": 23,
    })
    assert response.status_code == 422, response.text


def test_ia04_api_tie_breaker_for_two_players(api):
    """IA-04: API разрешает спорную инициативу, не меняя исходные значения."""
    battle = create_battle(api)
    a = add(api, battle, "Маша", roll=10)
    b = add(api, battle, "Вероника", roll=10)
    rolled = api.post(f"/api/v1/combat/{battle}/roll-initiative")
    assert rolled.status_code == 200, rolled.text
    assert len(rolled.json()["initiative_ties"]) == 1
    response = api.post(f"/api/v1/combat/{battle}/resolve-ties", json={
        "player_rolls": {a["id"]: 2, b["id"]: 7}
    })
    assert sorted_names(response) == ["Вероника", "Маша"]
    assert response.json()["initiative_ties"] == []
    assert [x["total_initiative"] for x in response.json()["combatants"]] == [10, 10]


def test_ia05_api_repeated_tie_breaker(api):
    """IA-05: ничья повторяется до появления разных бросков."""
    battle = create_battle(api)
    a = add(api, battle, "А", roll=10)
    b = add(api, battle, "Б", roll=10)
    rolled = api.post(f"/api/v1/combat/{battle}/roll-initiative")
    assert rolled.status_code == 200, rolled.text
    first = api.post(f"/api/v1/combat/{battle}/resolve-ties", json={
        "player_rolls": {a["id"]: 5, b["id"]: 5}
    })
    assert first.status_code == 200, first.text
    assert len(first.json()["initiative_ties"]) == 1
    second = api.post(f"/api/v1/combat/{battle}/resolve-ties", json={
        "player_rolls": {a["id"]: 2, b["id"]: 7}
    })
    assert sorted_names(second) == ["Б", "А"]
    assert second.json()["initiative_ties"] == []


def test_ia06_api_rejects_out_of_range_tie_roll(api):
    """IA-06: API валидирует неправильный результат переброса."""
    battle = create_battle(api)
    a = add(api, battle, "А", roll=10)
    b = add(api, battle, "Б", roll=10)
    rolled = api.post(f"/api/v1/combat/{battle}/roll-initiative")
    assert rolled.status_code == 200, rolled.text
    response = api.post(f"/api/v1/combat/{battle}/resolve-ties", json={
        "player_rolls": {a["id"]: 21, b["id"]: 3}
    })
    assert response.status_code == 422, response.text
