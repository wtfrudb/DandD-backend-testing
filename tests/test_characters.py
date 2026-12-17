"""Автотесты API библиотеки персонажей D&D Combat Assistant.

Запуск из корня DandD-main:
    python -m pytest -v tests/test_characters.py

Используется fixture backend_url из уже существующего tests/test_smoke.py.
Она создаёт временную базу, накатывает миграции, запускает тестовый Uvicorn
на отдельном порту и удаляет всё после тестов.

Тесты проверяют согласованные функциональные требования.
Если тест падает, необходимо сравнить требования с фактическим поведением API.
"""

from uuid import uuid4

import httpx
import pytest

# Повторно используем изолированную инфраструктуру первого набора Smoke-тестов.
from test_smoke import backend_url  # noqa: F401


CHARACTERS = "/api/v1/characters/"


def unique_name(prefix="Герой"):
    return f"{prefix}_{uuid4().hex[:12]}"


def payload(name=None, *, char_type="player", modifier=0, hp=20):
    return {
        "name": name if name is not None else unique_name(),
        "type": char_type,
        "initiative_modifier": modifier,
        "max_hp": hp,
    }


@pytest.fixture
def api(backend_url):
    """HTTP-клиент реального тестового сервера с временной SQLite."""
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def create(api, *, name=None, char_type="player", modifier=0, hp=20):
    body = payload(name, char_type=char_type, modifier=modifier, hp=hp)
    response = api.post(CHARACTERS, json=body)
    assert response.status_code == 201, (
        f"Не удалось подготовить тестового персонажа: {response.status_code} {response.text}"
    )
    return response.json()


def test_b01_create_and_read_back(api):
    """B-01: создание персонажа; ответ 201 и сохранение в SQLite."""
    body = payload(modifier=3, hp=20)
    response = api.post(CHARACTERS, json=body)
    assert response.status_code == 201, response.text
    created = response.json()
    for field, value in body.items():
        assert created[field] == value
    assert created.get("id"), created
    assert created.get("created_at"), created

    fetched = api.get(CHARACTERS + created["id"])
    assert fetched.status_code == 200, fetched.text
    for field, value in body.items():
        assert fetched.json()[field] == value


def test_b02_duplicate_name_must_be_rejected(api):
    """B-02: имя персонажа в библиотеке должно быть уникальным (ТЗ)."""
    name = unique_name("Дубликат")
    create(api, name=name)
    response = api.post(CHARACTERS, json=payload(name))
    assert response.status_code in (400, 409, 422), (
        "НАРУШЕНИЕ ТЗ: создан второй персонаж с тем же именем: "
        f"HTTP {response.status_code}, ответ {response.text}"
    )


def test_b03_missing_name_rejected(api):
    """B-03a: обязательное имя отсутствует."""
    body = payload()
    body.pop("name")
    response = api.post(CHARACTERS, json=body)
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("bad_name", ["", "   "])
def test_b03_blank_name_rejected(api, bad_name):
    """B-03b: пустое имя и имя из одних пробелов запрещены."""
    response = api.post(CHARACTERS, json=payload(bad_name))
    assert response.status_code == 422, (
        f"НАРУШЕНИЕ ТЗ: пустое имя принято, HTTP {response.status_code}, {response.text}"
    )


@pytest.mark.parametrize("modifier", [-7, 0, 5])
def test_b04_modifier_may_be_negative_zero_or_positive(api, modifier):
    """B-04: модификатор инициативы — целое, включая отрицательные числа."""
    character = create(api, modifier=modifier)
    assert character["initiative_modifier"] == modifier


@pytest.mark.parametrize("char_type", ["player", "npc"])
def test_b05_player_and_npc_types(api, char_type):
    """B-05: тип игрок/NPC хранится без искажения."""
    character = create(api, char_type=char_type)
    assert character["type"] == char_type


def test_b06_update_existing_character(api):
    """B-06: PATCH меняет имя, HP и модификатор; результат сохраняется."""
    old = create(api, modifier=-2, hp=15)
    updated_name = unique_name("Исправленный")
    changes = {"name": updated_name, "max_hp": 33, "initiative_modifier": 4}
    response = api.patch(CHARACTERS + old["id"], json=changes)
    assert response.status_code == 200, response.text
    for field, value in changes.items():
        assert response.json()[field] == value
    fetched = api.get(CHARACTERS + old["id"])
    assert fetched.status_code == 200, fetched.text
    for field, value in changes.items():
        assert fetched.json()[field] == value


def test_b07_delete_character(api):
    """B-07: DELETE удаляет запись библиотеки, повторное GET даёт 404."""
    character = create(api)
    response = api.delete(CHARACTERS + character["id"])
    assert response.status_code == 204, response.text
    fetched = api.get(CHARACTERS + character["id"])
    assert fetched.status_code == 404, fetched.text


def test_b08_list_characters_sorted_by_name(api):
    """B-08: GET /characters возвращает список, отсортированный по имени."""
    create(api, name=unique_name("Альфа"))
    create(api, name=unique_name("Янтарь"))
    response = api.get(CHARACTERS)
    assert response.status_code == 200, response.text
    items = response.json()
    assert isinstance(items, list)
    names = [item["name"] for item in items]
    assert names == sorted(names), "Список персонажей не отсортирован по имени"


def test_b09_get_unknown_character_returns_404(api):
    """B-09: получение несуществующего UUID."""
    response = api.get(CHARACTERS + str(uuid4()))
    assert response.status_code == 404, response.text


def test_b10_update_unknown_character_returns_404(api):
    """B-10: изменение несуществующего персонажа."""
    response = api.patch(CHARACTERS + str(uuid4()), json={"max_hp": 30})
    assert response.status_code == 404, response.text


def test_b11_delete_unknown_character_returns_404(api):
    """B-11: удаление несуществующего персонажа."""
    response = api.delete(CHARACTERS + str(uuid4()))
    assert response.status_code == 404, response.text


def test_b12_empty_patch_rejected(api):
    """B-12: PATCH без изменений отклоняется."""
    character = create(api)
    response = api.patch(CHARACTERS + character["id"], json={})
    assert response.status_code == 400, response.text


@pytest.mark.parametrize("bad_hp", [0, -1])
def test_b13_create_with_nonpositive_hp_rejected(api, bad_hp):
    """B-13: начальное максимальное HP должно быть положительным."""
    response = api.post(CHARACTERS, json=payload(hp=bad_hp))
    assert response.status_code == 422, response.text


def test_b14_patch_with_zero_hp_rejected(api):
    """B-14: обновление max_hp=0 должно отклоняться."""
    character = create(api)
    response = api.patch(CHARACTERS + character["id"], json={"max_hp": 0})
    assert response.status_code == 422, response.text


def test_b15_name_longer_than_100_characters_rejected(api):
    """B-15: превышение длины имени."""
    response = api.post(CHARACTERS, json=payload("X" * 101))
    assert response.status_code == 422, response.text


def test_b16_noninteger_modifier_rejected(api):
    """B-16: вместо числа передана строка."""
    body = payload()
    body["initiative_modifier"] = "не число"
    response = api.post(CHARACTERS, json=body)
    assert response.status_code == 422, response.text


def test_b17_unsupported_character_type_rejected(api):
    """B-17: тип должен быть player или npc по согласованному ТЗ."""
    response = api.post(CHARACTERS, json=payload(char_type="wizard"))
    assert response.status_code == 422, (
        f"НАРУШЕНИЕ ТЗ: произвольный type принят, HTTP {response.status_code}, {response.text}"
    )


def test_b18_rename_to_existing_name_rejected(api):
    """B-18: редактирование тоже не должно создавать дубликат имени."""
    existing = create(api, name=unique_name("Первый"))
    another = create(api, name=unique_name("Второй"))
    response = api.patch(CHARACTERS + another["id"], json={"name": existing["name"]})
    assert response.status_code in (400, 409, 422), (
        "НАРУШЕНИЕ ТЗ: переименование создало дубликат имени: "
        f"HTTP {response.status_code}, ответ {response.text}"
    )


def test_b19_invalid_character_id_rejected(api):
    """B-19: API не принимает вместо UUID произвольный текст."""
    response = api.get(CHARACTERS + "incorrect-uuid")
    assert response.status_code == 422, response.text


def test_b20_missing_max_hp_rejected(api):
    """B-20: максимальное HP обязательно для создания персонажа."""
    body = payload()
    del body["max_hp"]
    response = api.post(CHARACTERS, json=body)
    assert response.status_code == 422, response.text
