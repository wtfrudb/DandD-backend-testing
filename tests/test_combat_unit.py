"""Автоматические Unit-тесты поведения боя по требованиям D&D Combat Assistant.
Запуск: python -m pytest -v tests/test_combat_unit.py

Здесь проверяются именно методы CombatService, без HTTP и без БД.
Лечение ограничено максимальным HP согласно уточнённому ТЗ.
"""
from uuid import uuid4
import pytest

from app.models.models import Combatant, Encounter, EncounterStatus
from app.services.combat_service import CombatService


def member(name, order=1, hp=20, max_hp=20, npc=False, defeated=False):
    return Combatant(
        id=uuid4(), encounter_id=uuid4(), name=name, is_npc=npc,
        max_hp=max_hp, current_hp=hp, initiative_modifier=0,
        initiative_roll=10, total_initiative=10, turn_order=order,
        is_defeated=defeated,
    )


def battle(*players, active=None, round_no=1, status=EncounterStatus.IN_PROGRESS):
    e = Encounter(
        id=uuid4(), title="Unit combat", status=status,
        current_round=round_no,
        active_combatant_id=active.id if active is not None else None,
    )
    e.combatants = list(players)
    return e


@pytest.mark.parametrize("damage, expected", [(5, 15), (19, 1), (20, 0), (35, 0)])
def test_cu01_damage_never_makes_hp_negative(damage, expected):
    character = member("Игрок", hp=20)
    remaining, _ = CombatService.apply_hp_change(character, -damage)
    assert remaining == expected
    assert character.current_hp == expected


@pytest.mark.parametrize("initial_hp,healing,expected", [
    (20, 1, 20), (20, 30, 20), (15, 3, 18), (15, 50, 20),
])
def test_cu02_healing_capped_at_maximum(initial_hp, healing, expected):
    """CU-02: лечение увеличивает HP, но не выше max_hp=20."""
    character = member("Игрок", hp=initial_hp, max_hp=20)
    new_hp, defeated = CombatService.apply_hp_change(character, healing)
    assert new_hp == expected
    assert character.current_hp == expected
    assert defeated is False


def test_cu03_zero_hp_marks_character_defeated():
    character = member("Игрок", hp=4)
    new_hp, defeated = CombatService.apply_hp_change(character, -4)
    assert new_hp == 0 and defeated is True and character.is_defeated is True


def test_cu04_healing_zero_hp_restores_character():
    character = member("Игрок", hp=0, defeated=True)
    new_hp, defeated = CombatService.apply_hp_change(character, 5)
    assert new_hp == 5 and defeated is False and character.is_defeated is False


def test_cu05_next_turn_follows_order():
    a, b, c = member("A", 1), member("B", 2), member("C", 3)
    encounter = battle(a, b, c, active=a)
    nxt, rnd = CombatService.get_next_active_combatant(encounter)
    assert nxt.id == b.id and rnd == 1


def test_cu06_round_increments_after_last_turn():
    a, b = member("A", 1), member("B", 2)
    encounter = battle(a, b, active=b, round_no=4)
    nxt, rnd = CombatService.get_next_active_combatant(encounter)
    assert nxt.id == a.id and rnd == 5


def test_cu07_defeated_participant_is_skipped():
    a, b, c = member("A", 1), member("B", 2, hp=0, defeated=True), member("C", 3)
    nxt, rnd = CombatService.get_next_active_combatant(battle(a, b, c, active=a))
    assert nxt.id == c.id and rnd == 1


def test_cu08_no_active_participant_selects_first_alive():
    a, b = member("A", 1, hp=0, defeated=True), member("B", 2)
    nxt, rnd = CombatService.get_next_active_combatant(battle(a, b))
    assert nxt.id == b.id and rnd == 1


def test_cu09_all_defeated_no_next_turn():
    a, b = member("A", 1, hp=0, defeated=True), member("B", 2, hp=0, defeated=True)
    nxt, rnd = CombatService.get_next_active_combatant(battle(a, b, active=a))
    assert nxt is None and rnd == 1


def test_cu10_no_initiative_order_no_next_turn():
    a = member("Новый", order=None)
    nxt, rnd = CombatService.get_next_active_combatant(battle(a, active=a))
    assert nxt is None and rnd == 1


def test_cu11_out_of_order_list_follows_turn_order():
    a, b, c = member("A", 1), member("B", 2), member("C", 3)
    nxt, rnd = CombatService.get_next_active_combatant(battle(c, a, b, active=a))
    assert nxt.id == b.id and rnd == 1


def test_cu12_skip_defeated_at_end_increases_round():
    a, b, c = member("A", 1), member("B", 2), member("C", 3, hp=0, defeated=True)
    nxt, rnd = CombatService.get_next_active_combatant(battle(a, b, c, active=b))
    assert nxt.id == a.id and rnd == 2


def test_cu13_draft_not_finished_automatically():
    a = member("Игрок", 1, hp=0, defeated=True)
    encounter = battle(a, active=a, status=EncounterStatus.DRAFT)
    assert CombatService.check_and_finish_encounter(encounter) is False
    assert encounter.status == EncounterStatus.DRAFT


def test_cu14_no_auto_finish_when_sides_alive():
    a = member("Игрок", 1, npc=False)
    b = member("Гоблин", 2, npc=True)
    encounter = battle(a, b, active=a)
    assert CombatService.check_and_finish_encounter(encounter) is False
    assert encounter.status == EncounterStatus.IN_PROGRESS


def test_cu15_round_not_incremented_mid_cycle():
    a, b = member("A", 1), member("B", 2)
    nxt, rnd = CombatService.get_next_active_combatant(battle(a, b, active=a, round_no=12))
    assert nxt.id == b.id and rnd == 12
