"""Регрессионные тесты BUG-010: POST должен вернуть актуальных участников.

Используется временная тестовая база из test_smoke.py, рабочие данные не затрагиваются.
Запуск: python -m pytest -v tests/test_bug010.py
"""

from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401


@pytest.mark.parametrize("kind", ["manual", "character", "monster"])
def test_bug010_add_combatant_post_returns_new_member(backend_url, kind):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as api:
        name = f"BUG010_{kind}_{uuid4().hex[:8]}"
        created = api.post("/api/v1/encounters/", json={"title": name})
        assert created.status_code == 201, created.text
        encounter_id = created.json()["id"]

        if kind == "manual":
            added = api.post(f"/api/v1/encounters/{encounter_id}/combatants", json={
                "name": name, "is_npc": False, "max_hp": 20,
                "initiative_modifier": 0, "initiative_roll": 10,
            })
        elif kind == "character":
            catalog = api.post("/api/v1/characters/", json={
                "name": name, "type": "player", "max_hp": 20,
                "initiative_modifier": 1,
            })
            assert catalog.status_code == 201, catalog.text
            added = api.post(f"/api/v1/encounters/{encounter_id}/combatants/character", json={
                "character_id": catalog.json()["id"], "initiative_roll": 10,
            })
        else:
            catalog = api.post("/api/v1/monsters/", json={
                "name": name, "type": "npc", "max_hp": 12,
                "initiative_modifier": -1,
            })
            assert catalog.status_code == 201, catalog.text
            added = api.post(f"/api/v1/encounters/{encounter_id}/combatants/monster", json={
                "monster_template_id": catalog.json()["id"],
            })

        assert added.status_code == 200, added.text
        response_members = added.json()["combatants"]
        assert len(response_members) == 1, (
            f"BUG-010 ({kind}): POST должен вернуть нового участника, "
            f"а вернул {response_members!r}"
        )
        assert response_members[0]["name"] == name

        loaded = api.get(f"/api/v1/encounters/{encounter_id}")
        assert loaded.status_code == 200, loaded.text
        assert [c["id"] for c in loaded.json()["combatants"]] == [
            c["id"] for c in response_members
        ]
