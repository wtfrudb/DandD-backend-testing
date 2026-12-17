"""API serialization of real tie-breaker rolls (no DB migration needed)."""
from types import SimpleNamespace
from uuid import uuid4
import pytest
from app.schemas.schemas import CombatantRead


def unit(*, roll, total, resolved):
    return SimpleNamespace(
        id=uuid4(), encounter_id=uuid4(), character_id=None,
        monster_template_id=None, name='Гоблин', is_npc=True, max_hp=12,
        current_hp=12, initiative_modifier=-2, initiative_roll=15,
        total_initiative=13, turn_order=1, is_defeated=False,
        tie_break_roll=roll, tie_break_total=total,
        tie_break_resolved=resolved,
    )


def test_tv01_pending_tie_has_null_roll():
    data = CombatantRead.model_validate(unit(roll=None, total=None, resolved=False)).model_dump()
    assert data['tie_break_roll'] is None
    assert data['tie_break_total'] is None
    assert data['tie_break_resolved'] is False


def test_tv02_resolved_npc_exposes_exact_d20():
    data = CombatantRead.model_validate(unit(roll=18, total=18, resolved=True)).model_dump()
    assert data['tie_break_roll'] == 18
    assert data['tie_break_total'] == 18
    assert data['tie_break_resolved'] is True
    assert data['total_initiative'] == 13  # Original value unchanged


def test_tv03_repeated_tie_remains_unresolved():
    data = CombatantRead.model_validate(unit(roll=7, total=7, resolved=False)).model_dump()
    assert data['tie_break_roll'] == 7
    assert data['tie_break_resolved'] is False


@pytest.mark.parametrize('roll', [1, 10, 20])
def test_tv04_valid_roll_range_serializes(roll):
    assert CombatantRead.model_validate(unit(roll=roll, total=roll, resolved=True)).tie_break_roll == roll
