"""Unit-тесты фабрики участников на основе шаблона монстра."""
from uuid import uuid4

import pytest

from app.models.models import MonsterTemplate
from app.services.monster_service import CombatantFactory


def template(*, name="Гоблин", hp=13, modifier=-2):
    return MonsterTemplate(
        id=uuid4(), name=name, type="npc", max_hp=hp,
        initiative_modifier=modifier, description="Тестовый монстр",
    )


def create(t, *, custom_name=None):
    encounter_id = uuid4()
    c = CombatantFactory.create_from_monster_template(t, encounter_id, custom_name=custom_name)
    return c, encounter_id


def test_mu01_default_name_from_template():
    t = template(name="Скелет")
    c, _ = create(t)
    assert c.name == "Скелет"


def test_mu02_custom_combatant_name():
    t = template(name="Скелет")
    c, _ = create(t, custom_name="Скелет-капитан")
    assert c.name == "Скелет-капитан"
    assert t.name == "Скелет", "Индивидуальное имя не должно менять шаблон"


@pytest.mark.parametrize("hp", [1, 20, 200])
def test_mu03_initial_and_max_hp_match_template(hp):
    t = template(hp=hp)
    c, _ = create(t)
    assert c.max_hp == hp and c.current_hp == hp


@pytest.mark.parametrize("modifier", [-5, 0, 7])
def test_mu04_initiative_modifier_is_copied(modifier):
    t = template(modifier=modifier)
    c, _ = create(t)
    assert c.initiative_modifier == modifier


def test_mu05_new_monster_is_npc_and_roll_pending():
    c, _ = create(template())
    assert c.is_npc is True
    assert c.initiative_roll is None, "До броска инициатива должна быть не задана"


def test_mu06_factory_links_correct_template_and_encounter():
    t = template()
    c, encounter_id = create(t)
    assert c.monster_template_id == t.id
    assert c.encounter_id == encounter_id
    assert c.character_id is None


def test_mu07_combatant_snapshot_independent_of_template_edits():
    t = template(name="Гоблин", hp=20, modifier=2)
    c, _ = create(t)
    t.name, t.max_hp, t.initiative_modifier = "Орк", 45, 10
    assert (c.name, c.max_hp, c.current_hp, c.initiative_modifier) == ("Гоблин", 20, 20, 2)
