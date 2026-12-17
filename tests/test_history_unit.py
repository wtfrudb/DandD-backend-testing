"""Unit-тесты формирования JSON истории: без сервера, HTTP и БД.
Запуск: python -m pytest -v tests/test_history_unit.py
"""
from datetime import datetime, timezone
from types import SimpleNamespace as Obj
from uuid import uuid4

from app.models.models import EncounterStatus, EventType
from app.services.export_service import ExportService


def make_encounter(status=EncounterStatus.DRAFT, combatants=None):
    return Obj(id=uuid4(), title="History test", status=status, current_round=2,
               created_at=datetime(2026, 12, 17, tzinfo=timezone.utc),
               finished_at=(datetime(2026, 12, 17, 1, tzinfo=timezone.utc)
                            if status == EncounterStatus.COMPLETED else None),
               combatants=[] if combatants is None else combatants)


def make_combatant():
    return Obj(id=uuid4(), name="Knight", is_npc=False, max_hp=30, current_hp=11,
               total_initiative=17, turn_order=0, is_defeated=False)


def make_event(event_type=EventType.DAMAGE, target=None):
    return Obj(id=uuid4(), round=2, actor_id=None, target_id=target,
               event_type=event_type, payload={"amount": 9, "new_hp": 11},
               created_at=datetime(2026, 12, 17, 0, 30, tzinfo=timezone.utc))


def test_hu01_export_has_three_top_level_sections():
    data = ExportService.encounter_to_json(make_encounter(), [])
    assert set(data) == {"encounter", "combatants", "history_log"}


def test_hu02_completed_encounter_has_status_and_finished_time():
    encounter = make_encounter(EncounterStatus.COMPLETED)
    data = ExportService.encounter_to_json(encounter, [])
    assert data["encounter"]["status"] == "completed"
    assert data["encounter"]["finished_at"] == encounter.finished_at.isoformat()


def test_hu03_combatant_hp_and_initiative_serialized():
    c = make_combatant()
    data = ExportService.encounter_to_json(make_encounter(combatants=[c]), [])
    assert data["combatants"][0]["id"] == str(c.id)
    assert data["combatants"][0]["current_hp"] == 11
    assert data["combatants"][0]["total_initiative"] == 17


def test_hu04_event_type_payload_and_target_serialized():
    c = make_combatant()
    event = make_event(target=c.id)
    data = ExportService.encounter_to_json(make_encounter(), [event])
    e = data["history_log"][0]
    assert e["event_type"] == "damage" and e["payload"]["amount"] == 9
    assert e["target_id"] == str(c.id) and e["created_at"] is not None


def test_hu05_nullable_actor_and_target_are_json_null():
    e = ExportService.encounter_to_json(make_encounter(), [make_event()])["history_log"][0]
    assert e["actor_id"] is None and e["target_id"] is None


def test_hu06_empty_export_contains_empty_lists():
    data = ExportService.encounter_to_json(make_encounter(), [])
    assert data["combatants"] == [] and data["history_log"] == []
