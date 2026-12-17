from typing import Optional, Tuple
from app.models.models import Combatant, Encounter, EncounterStatus
import datetime


class CombatService:
    @staticmethod
    def apply_hp_change(combatant: Combatant, amount: int) -> Tuple[int, bool]:
        """
        Изменяет HP участника:
        amount < 0 — урон
        amount > 0 — лечение
        Возвращает (новое_hp, статус_повержен)
        """
        combatant.current_hp += amount
        if combatant.current_hp > combatant.max_hp:
            combatant.current_hp = combatant.max_hp
        if combatant.current_hp <= 0:
            combatant.current_hp = 0
            combatant.is_defeated = True
        else:
            combatant.is_defeated = False

        return combatant.current_hp, combatant.is_defeated


    @staticmethod
    def activate_waiting_combatants(encounter: Encounter) -> bool:
        """Включает поздно добавленных участников при переходе к новому раунду.

        До этого момента их turn_order=None. При равной инициативе ранее
        установленный порядок существующих участников сохраняется; новички
        занимают позиции после них до возможного Tie-Breaker.
        """
        waiting = [
            c for c in encounter.combatants
            if c.turn_order is None and c.total_initiative is not None
        ]
        if not waiting:
            return False

        ordered = [
            c for c in encounter.combatants
            if c.turn_order is not None or c in waiting
        ]
        ordered.sort(key=lambda c: (
            -(c.total_initiative if c.total_initiative is not None else -10**9),
            c.turn_order is None,
            c.turn_order if c.turn_order is not None else 10**9,
            str(c.id),
        ))
        for index, combatant in enumerate(ordered, start=1):
            combatant.turn_order = index
        return True

    @staticmethod
    def get_next_active_combatant(
        encounter: Encounter
    ) -> Tuple[Optional[Combatant], int]:
        """Передаёт ход по инициативе, не пропуская текущий раунд.

        Участники с turn_order=None ждут следующего раунда и поэтому не
        вклиниваются в текущую последовательность. При переходе к новому
        раунду они получают место по рассчитанной инициативе.
        """
        ordered = sorted(
            (c for c in encounter.combatants if c.turn_order is not None),
            key=lambda c: c.turn_order
        )
        if not ordered:
            return None, encounter.current_round

        current_idx = next(
            (i for i, c in enumerate(ordered)
             if c.id == encounter.active_combatant_id),
            None
        )
        if current_idx is None:
            first = next((c for c in ordered if not c.is_defeated), None)
            return first, encounter.current_round

        for step in range(1, len(ordered) + 1):
            next_idx = (current_idx + step) % len(ordered)
            candidate = ordered[next_idx]
            if candidate.is_defeated:
                continue
            if next_idx > current_idx:
                return candidate, encounter.current_round

            # Старые участники завершили круг. На этом переходе все
            # ожидающие новички входят в порядок инициативы.
            if CombatService.activate_waiting_combatants(encounter):
                first_alive = next(
                    (c for c in sorted(encounter.combatants,
                                       key=lambda c: c.turn_order)
                     if not c.is_defeated),
                    None
                )
                return first_alive, encounter.current_round + 1
            return candidate, encounter.current_round + 1

        # Все участники старой очереди повержены; если есть новые,
        # их очередь наступает со следующего раунда.
        if CombatService.activate_waiting_combatants(encounter):
            first_alive = next(
                (c for c in sorted(encounter.combatants,
                                   key=lambda c: c.turn_order)
                 if not c.is_defeated),
                None
            )
            if first_alive is not None:
                return first_alive, encounter.current_round + 1
        return None, encounter.current_round

    @staticmethod
    def check_and_finish_encounter(encounter: Encounter) -> bool:
        """
        Проверяет, завершён ли бой.
        Бой автоматически завершается, если:
        - все NPC повержены;
        - все персонажи игроков повержены
        Автоматическая проверка выполняется только для боя
        со статусом IN_PROGRESS.
        Возвращает True, если бой завершён, иначе False.
        """

        if encounter.status == EncounterStatus.COMPLETED:
            return True
        if encounter.status != EncounterStatus.IN_PROGRESS:
            return False
        monsters = [c for c in encounter.combatants if c.is_npc]
        players = [c for c in encounter.combatants if not c.is_npc]
        all_monsters_defeated = (
            bool(monsters) and all(m.is_defeated for m in monsters)
        )
        all_players_defeated = (
            bool(players) and all(p.is_defeated for p in players)
        )
        if all_monsters_defeated or all_players_defeated:
            encounter.status = EncounterStatus.COMPLETED
            encounter.finished_at = datetime.datetime.now(
                datetime.timezone.utc
            )
            encounter.active_combatant_id = None
            return True
        return False
