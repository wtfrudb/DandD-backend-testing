"""Unit tests инициативы для D&D Combat Assistant.

Тестируем настоящий InitiativeService, без сети и базы данных.
Ничего в исходном коде Backend не изменяем.

Запуск: python -m pytest -v tests/test_initiative_unit.py
"""
from uuid import uuid4
from unittest.mock import patch

import pytest

from app.models.models import Combatant
from app.services.initiative import InitiativeService


def fighter(name, *, npc=False, roll=None, modifier=0, total=None, order=None):
    """Минимальный экземпляр модели участника без записи в БД."""
    return Combatant(
        id=uuid4(), encounter_id=uuid4(), name=name,
        is_npc=npc, max_hp=20, current_hp=20,
        initiative_modifier=modifier, initiative_roll=roll,
        total_initiative=total, turn_order=order,
        tie_break_roll=None, tie_break_total=None,
        tie_break_resolved=False, is_defeated=False,
    )


def tied_pair(*, a_mod=0, b_mod=0):
    return [
        fighter("Маша", roll=10, modifier=a_mod, total=10, order=1),
        fighter("Гоблин", npc=True, roll=10, modifier=b_mod, total=10, order=2),
    ]


@pytest.mark.parametrize("roll", [1, 20])
def test_i01_d20_inclusive_bounds(roll):
    """I-01: границы генератора d20 включаются."""
    with patch("app.services.initiative.random.randint", return_value=roll) as rng:
        assert InitiativeService.roll_d20() == roll
    rng.assert_called_once_with(1, 20)


@pytest.mark.parametrize("modifier,expected", [(4, 7), (-3, 0)])
def test_i02_npc_initial_roll_with_modifier(monkeypatch, modifier, expected):
    """I-02: для NPC первичная инициатива = d20 + модификатор."""
    monkeypatch.setattr(InitiativeService, "roll_d20", staticmethod(lambda: 3))
    npc = fighter("NPC", npc=True, roll=None, modifier=modifier)
    InitiativeService.calculate_and_sort([npc])
    assert npc.initiative_roll == 3
    assert npc.total_initiative == expected
    assert npc.turn_order == 1


def test_i03_npc_existing_initial_roll_not_replaced(monkeypatch):
    """I-03: если NPC уже имеет первичный бросок, заново его не генерируем."""
    monkeypatch.setattr(
        InitiativeService, "roll_d20",
        staticmethod(lambda: pytest.fail("Лишняя генерация броска NPC")),
    )
    npc = fighter("NPC", npc=True, roll=6, modifier=2)
    InitiativeService.calculate_and_sort([npc])
    assert npc.initiative_roll == 6
    assert npc.total_initiative == 8


@pytest.mark.parametrize("roll,modifier,expected", [
    (13, -4, 9), (13, 0, 13), (13, 5, 18),
    (20, 5, 25), (1, -4, -3),
])
def test_i04_player_roll_plus_modifier(roll, modifier, expected):
    """I-04: игрок вводит бросок d20, Backend прибавляет модификатор.

    Итоговая инициатива может быть больше 20 или отрицательной.
    """
    player = fighter("Игрок", npc=False, roll=roll, modifier=modifier)
    InitiativeService.calculate_and_sort([player])
    assert player.initiative_roll == roll
    assert player.total_initiative == expected, (
        f"Бросок {roll}, модификатор {modifier}: ожидалось {expected}, "
        f"получено {player.total_initiative}"
    )


def test_i05_player_requires_initiative():
    """I-05: для игрока требуется ручная инициатива."""
    player = fighter("Игрок", npc=False, roll=None)
    with pytest.raises(ValueError, match="Не задан бросок"):
        InitiativeService.calculate_and_sort([player])


def test_i06_descending_initial_order():
    """I-06: убывающая сортировка и последовательные номера ходов."""
    low = fighter("Низкий", roll=3)
    high = fighter("Высокий", roll=16)
    middle = fighter("Средний", roll=9)
    ordered = InitiativeService.calculate_and_sort([low, high, middle])
    assert [c.name for c in ordered] == ["Высокий", "Средний", "Низкий"]
    assert [c.turn_order for c in ordered] == [1, 2, 3]


def test_i07_initial_equal_initiatives_detected():
    """I-07: совпадение исходных инициатив обнаружено."""
    pair = tied_pair()
    groups = InitiativeService.find_ties(pair)
    assert len(groups) == 1
    assert {c.id for c in groups[0]} == {c.id for c in pair}


def test_i08_no_ties_when_initiatives_differ():
    """I-08: разные значения не должны запускать Tie-Breaker."""
    a = fighter("А", total=12, order=1)
    b = fighter("Б", total=8, order=2)
    assert InitiativeService.find_ties([a, b]) == []


def test_i09_independent_tie_groups():
    """I-09: несколько независимых групп с одинаковой инициативой."""
    people = [
        fighter("A", total=20, order=1), fighter("B", total=20, order=2),
        fighter("C", total=5, order=3), fighter("D", total=5, order=4),
    ]
    groups = InitiativeService.find_ties(people)
    assert {frozenset(c.name for c in group) for group in groups} == {
        frozenset(["A", "B"]), frozenset(["C", "D"])
    }


def test_i10_player_tie_breaker_orders_by_raw_d20():
    """I-10: среди игроков Tie-Breaker упорядочивает по чистому d20."""
    a = fighter("Маша", roll=10, total=10, order=1)
    b = fighter("Вероника", roll=10, total=10, order=2)
    ordered = InitiativeService.resolve_ties([a, b], {a.id: 2, b.id: 7})
    assert [c.name for c in ordered] == ["Вероника", "Маша"]
    assert InitiativeService.find_ties([a, b]) == []


def test_i11_tie_breaker_never_adds_modifier_to_d20(monkeypatch):
    """I-11: 2 против 7: NPC побеждает, даже если модификаторы противоположны."""
    a, b = tied_pair(a_mod=5, b_mod=-2)
    monkeypatch.setattr(InitiativeService, "roll_d20", staticmethod(lambda: 7))
    ordered = InitiativeService.resolve_ties([a, b], {a.id: 2})
    assert [c.name for c in ordered] == ["Гоблин", "Маша"], (
        "НАРУШЕНИЕ ТЗ: при Tie-Breaker используются модификаторы вместо чистого d20"
    )
    assert a.tie_break_total == 2
    assert b.tie_break_total == 7


def test_i12_primary_totals_unchanged_after_tie_breaker(monkeypatch):
    """I-12: результат Tie-Breaker меняет порядок, а не исходную инициативу."""
    a, b = tied_pair()
    monkeypatch.setattr(InitiativeService, "roll_d20", staticmethod(lambda: 17))
    InitiativeService.resolve_ties([a, b], {a.id: 2})
    assert (a.total_initiative, b.total_initiative) == (10, 10)
    assert (a.initiative_roll, b.initiative_roll) == (10, 10)


def test_i13_repeated_ties_require_another_reroll():
    """I-13: одинаковые результаты требуют повторного раунда Tie-Breaker."""
    a = fighter("А", total=10, order=1)
    b = fighter("Б", total=10, order=2)
    InitiativeService.resolve_ties([a, b], {a.id: 5, b.id: 5})
    assert len(InitiativeService.find_ties([a, b])) == 1, (
        "НАРУШЕНИЕ ТЗ: повторное равенство не было сохранено как спорное"
    )
    ordered = InitiativeService.resolve_ties([a, b], {a.id: 2, b.id: 7})
    assert [c.name for c in ordered] == ["Б", "А"]
    assert InitiativeService.find_ties([a, b]) == []


def test_i14_only_remaining_tied_members_are_rerolled():
    """I-14: при ничьей из трёх повторяют бросок только оставшиеся двое."""
    a = fighter("А", total=10, order=1)
    b = fighter("Б", total=10, order=2)
    c = fighter("В", total=10, order=3)
    InitiativeService.resolve_ties([a, b, c], {a.id: 9, b.id: 5, c.id: 5})
    assert a.tie_break_resolved is True
    remaining = InitiativeService.find_ties([a, b, c])
    assert len(remaining) == 1
    assert {x.id for x in remaining[0]} == {b.id, c.id}
    InitiativeService.resolve_ties([a, b, c], {b.id: 3, c.id: 7})
    assert InitiativeService.find_ties([a, b, c]) == []
    assert a.turn_order == 1
    assert [x.name for x in sorted([a, b, c], key=lambda x: x.turn_order)] == ["А", "В", "Б"]


def test_i15_unrelated_participants_keep_positions():
    """I-15: перестановка связанной пары не сдвигает другие инициативы."""
    high = fighter("Высокий", total=15, order=1)
    a = fighter("А", total=10, order=2)
    b = fighter("Б", total=10, order=3)
    low = fighter("Низкий", total=7, order=4)
    ordered = InitiativeService.resolve_ties(
        [high, a, b, low], {a.id: 2, b.id: 7}
    )
    assert [c.name for c in ordered] == ["Высокий", "Б", "А", "Низкий"]
    assert [c.total_initiative for c in ordered] == [15, 10, 10, 7]


@pytest.mark.parametrize("bad_roll", [0, 21, -1])
def test_i16_tie_break_roll_out_of_range_rejected(bad_roll):
    """I-16: допустимы только значения d20 от 1 до 20."""
    a = fighter("А", total=10, order=1)
    b = fighter("Б", total=10, order=2)
    with pytest.raises(ValueError, match="от 1 до 20"):
        InitiativeService.resolve_ties([a, b], {a.id: bad_roll, b.id: 3})


def test_i17_missing_player_roll_rejected():
    """I-17: нельзя пропускать обязательный бросок одного из игроков."""
    a = fighter("А", total=10, order=1)
    b = fighter("Б", total=10, order=2)
    with pytest.raises(ValueError, match="всех игроков"):
        InitiativeService.resolve_ties([a, b], {a.id: 5})


def test_i18_extra_player_roll_rejected():
    """I-18: нельзя передавать результаты постороннего участника."""
    a = fighter("А", total=10, order=1)
    b = fighter("Б", total=10, order=2)
    with pytest.raises(ValueError, match="всех игроков"):
        InitiativeService.resolve_ties(
            [a, b], {a.id: 5, b.id: 6, uuid4(): 9}
        )


def test_i19_no_unresolved_ties_rejected():
    """I-19: при отсутствии спорной инициативы переброс недоступен."""
    a = fighter("А", total=11, order=1)
    b = fighter("Б", total=8, order=2)
    with pytest.raises(ValueError, match="Нет неразрешённых ничьих"):
        InitiativeService.resolve_ties([a, b], {})


def test_i20_npc_only_tie_uses_generated_d20(monkeypatch):
    """I-20: при равенстве двух NPC броски генерируются автоматически."""
    a = fighter("Гоблин 1", npc=True, total=10, order=1)
    b = fighter("Гоблин 2", npc=True, total=10, order=2)
    rolls = iter([2, 14])
    monkeypatch.setattr(InitiativeService, "roll_d20", staticmethod(lambda: next(rolls)))
    ordered = InitiativeService.resolve_ties([a, b], {})
    assert [c.name for c in ordered] == ["Гоблин 2", "Гоблин 1"]
    assert InitiativeService.find_ties([a, b]) == []
