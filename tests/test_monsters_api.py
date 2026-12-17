"""API-тесты бестиария и его связи с боями.

Используется тот же временный сервер и отдельная тестовая БД, что и для Smoke.
"""
from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401

MONSTERS = "/api/v1/monsters/"


@pytest.fixture
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def unique(prefix="Монстр"):
    return f"{prefix}_{uuid4().hex}"


def monster_payload(name=None, *, hp=20, modifier=2, description="Тестовое описание", type_="npc"):
    return {
        "name": name if name is not None else unique(),
        "type": type_,
        "initiative_modifier": modifier,
        "max_hp": hp,
        "description": description,
    }


def created(api, data=None):
    response = api.post(MONSTERS, json=data or monster_payload())
    assert response.status_code == 201, (response.status_code, response.text)
    return response.json()


def checked(response, code=200):
    assert response.status_code == code, (response.status_code, response.text)
    return response.json() if code != 204 else None


def battle(api):
    return checked(api.post("/api/v1/encounters/", json={"title": unique("Бой")}), 201)["id"]


def participants(api, battle_id):
    return checked(api.get(f"/api/v1/encounters/{battle_id}"))["combatants"]


def add_monster(api, battle_id, monster_id, custom_name=None):
    body = {"monster_template_id": monster_id}
    if custom_name is not None:
        body["custom_name"] = custom_name
    checked(api.post(f"/api/v1/encounters/{battle_id}/combatants/monster", json=body))
    # Известное расхождение BUG-010: POST иногда отдаёт старый список, читаем свежий GET.
    matches = [c for c in participants(api, battle_id) if c["monster_template_id"] == monster_id]
    assert matches, "Шаблон не добавлен в бой даже после отдельного GET"
    return matches[-1]


def test_ma01_create_monster_fields_and_id(api):
    data = monster_payload(name=unique("Создан"), hp=27, modifier=-4)
    result = created(api, data)
    for k in ("name", "type", "max_hp", "initiative_modifier", "description"):
        assert result[k] == data[k]
    assert result["id"] and result["created_at"]


def test_ma02_get_monster_by_id(api):
    t = created(api)
    result = checked(api.get(MONSTERS + t["id"]))
    assert result["id"] == t["id"] and result["name"] == t["name"]


def test_ma03_list_contains_created_monster(api):
    t = created(api)
    found = checked(api.get(MONSTERS))
    assert any(m["id"] == t["id"] for m in found)


def test_ma04_list_sorted_by_name(api):
    name_b = unique("ZZZ")
    name_a = unique("AAA")
    created(api, monster_payload(name=name_b))
    created(api, monster_payload(name=name_a))
    names = [m["name"] for m in checked(api.get(MONSTERS))]
    assert names == sorted(names)


def test_ma05_default_npc_type(api):
    data = {"name": unique(), "max_hp": 10}
    result = created(api, data)
    assert result["type"] == "npc"


def test_ma06_create_missing_name_rejected(api):
    response = api.post(MONSTERS, json={"max_hp": 10})
    assert response.status_code == 422


@pytest.mark.parametrize("name", ["", "   "])
def test_ma07_blank_monster_name_rejected(api, name):
    response = api.post(MONSTERS, json=monster_payload(name=name))
    assert response.status_code == 422, ("Пустое имя монстра принято", response.text)


@pytest.mark.parametrize("hp", [0, -5])
def test_ma08_nonpositive_hp_rejected(api, hp):
    response = api.post(MONSTERS, json=monster_payload(hp=hp))
    assert response.status_code == 422, ("Некорректный HP принят", response.text)


def test_ma09_name_longer_than_100_rejected(api):
    response = api.post(MONSTERS, json=monster_payload(name="A" * 101))
    assert response.status_code == 422


def test_ma10_noninteger_modifier_rejected(api):
    response = api.post(MONSTERS, json=monster_payload(modifier="abc"))
    assert response.status_code == 422


def test_ma11_monster_type_must_be_npc(api):
    response = api.post(MONSTERS, json=monster_payload(type_="player"))
    assert response.status_code == 422, ("Шаблон монстра принят как player", response.text)


def test_ma12_patch_name(api):
    t = created(api)
    new_name = unique("Переименован")
    updated = checked(api.patch(MONSTERS + t["id"], json={"name": new_name}))
    assert updated["name"] == new_name
    assert checked(api.get(MONSTERS + t["id"]))["name"] == new_name


def test_ma13_patch_hp(api):
    t = created(api)
    updated = checked(api.patch(MONSTERS + t["id"], json={"max_hp": 40}))
    assert updated["max_hp"] == 40


def test_ma14_patch_modifier(api):
    t = created(api)
    updated = checked(api.patch(MONSTERS + t["id"], json={"initiative_modifier": -6}))
    assert updated["initiative_modifier"] == -6


def test_ma15_patch_description(api):
    """Описание монстра — редактируемое поле шаблона."""
    t = created(api)
    updated = checked(api.patch(MONSTERS + t["id"], json={"description": "Исправленное описание"}))
    assert updated["description"] == "Исправленное описание"


def test_ma16_patch_empty_rejected(api):
    t = created(api)
    response = api.patch(MONSTERS + t["id"], json={})
    assert response.status_code == 400


def test_ma17_patch_invalid_hp_rejected(api):
    t = created(api)
    response = api.patch(MONSTERS + t["id"], json={"max_hp": 0})
    assert response.status_code == 422


def test_ma18_get_unknown_returns_404(api):
    assert api.get(MONSTERS + str(uuid4())).status_code == 404


def test_ma19_patch_unknown_returns_404(api):
    assert api.patch(MONSTERS + str(uuid4()), json={"name": "X"}).status_code == 404


def test_ma20_delete_monster_then_get_404(api):
    t = created(api)
    assert api.delete(MONSTERS + t["id"]).status_code == 204
    assert api.get(MONSTERS + t["id"]).status_code == 404


def test_ma21_delete_unknown_returns_404(api):
    assert api.delete(MONSTERS + str(uuid4())).status_code == 404


def test_ma22_add_monster_to_battle_copies_snapshot(api):
    t = created(api, monster_payload(name=unique("Гоблин"), hp=37, modifier=4))
    eid = battle(api)
    c = add_monster(api, eid, t["id"])
    assert c["name"] == t["name"]
    assert c["is_npc"] is True
    assert c["max_hp"] == c["current_hp"] == 37
    assert c["initiative_modifier"] == 4


def test_ma23_custom_name_in_battle_does_not_rename_template(api):
    t = created(api)
    eid = battle(api)
    c = add_monster(api, eid, t["id"], custom_name="Особенный гоблин")
    assert c["name"] == "Особенный гоблин"
    assert checked(api.get(MONSTERS + t["id"]))["name"] == t["name"]


def test_ma24_template_update_does_not_change_existing_combatant(api):
    t = created(api, monster_payload(hp=23, modifier=2))
    eid = battle(api)
    c = add_monster(api, eid, t["id"])
    checked(api.patch(MONSTERS + t["id"], json={"name": unique("Обновлен"), "max_hp": 99, "initiative_modifier": 9}))
    after = next(x for x in participants(api, eid) if x["id"] == c["id"])
    assert (after["name"], after["max_hp"], after["initiative_modifier"]) == (t["name"], 23, 2)


def test_ma25_deleted_template_does_not_erase_completed_encounter(api):
    t = created(api, monster_payload(hp=17))
    eid = battle(api)
    c = add_monster(api, eid, t["id"])
    checked(api.patch(f"/api/v1/encounters/{eid}/status", json={"status": "completed"}))
    assert api.delete(MONSTERS + t["id"]).status_code == 204
    after = participants(api, eid)
    assert any(x["id"] == c["id"] and x["name"] == t["name"] for x in after)


def test_ma26_delete_combatant_keeps_monster_template(api):
    t = created(api)
    eid = battle(api)
    c = add_monster(api, eid, t["id"])
    response = api.delete(f"/api/v1/encounters/{eid}/combatants/{c['id']}")
    assert response.status_code == 204
    assert checked(api.get(MONSTERS + t["id"]))["id"] == t["id"]


def test_ma27_unknown_monster_cannot_be_added(api):
    eid = battle(api)
    response = api.post(f"/api/v1/encounters/{eid}/combatants/monster", json={"monster_template_id": str(uuid4())})
    assert response.status_code == 404


def test_ma28_unknown_battle_cannot_receive_monster(api):
    t = created(api)
    response = api.post(f"/api/v1/encounters/{uuid4()}/combatants/monster", json={"monster_template_id": t["id"]})
    assert response.status_code == 404


def test_ma29_invalid_monster_uuid_rejected(api):
    assert api.get(MONSTERS + "not-a-uuid").status_code == 422
