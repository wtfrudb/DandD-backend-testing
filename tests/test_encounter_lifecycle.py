"""Integration tests: encounter deletion, history cleanup, removing combatants.

Uses a private temporary SQLite database, never the application's real DB.
Run in DandD-main: python -m pytest -v tests/test_encounter_lifecycle.py
"""
from __future__ import annotations

import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base, get_async_session
from app.main import app


def run_case(tmp_path, scenario):
    async def work():
        engine = create_async_engine('sqlite+aiosqlite:///' + str(tmp_path / 'sandbox.db'))

        @event.listens_for(engine.sync_engine, 'connect')
        def enable_foreign_keys(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute('PRAGMA foreign_keys=ON')
            cursor.close()

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        async def override_session():
            async with sessions() as session:
                yield session

        app.dependency_overrides[get_async_session] = override_session
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
                await scenario(client)
        finally:
            app.dependency_overrides.pop(get_async_session, None)
            await engine.dispose()

    asyncio.run(work())


async def create_battle(client, title='Бой'):
    response = await client.post('/api/v1/encounters/', json={'title': title})
    assert response.status_code == 201, response.text
    return response.json()


async def create_player(client, name='Герой'):
    response = await client.post('/api/v1/characters/', json={
        'name': f'{name}_{uuid.uuid4().hex[:6]}',
        'type': 'player', 'initiative_modifier': 0, 'max_hp': 20,
    })
    assert response.status_code == 201, response.text
    return response.json()


async def add_player(client, encounter, player, roll):
    response = await client.post(f"/api/v1/encounters/{encounter['id']}/combatants/character",
                                 json={'character_id': player['id'], 'initiative_roll': roll})
    assert response.status_code == 200, response.text
    return response.json()


async def start_battle(client, encounter):
    response = await client.post(f"/api/v1/combat/{encounter['id']}/roll-initiative")
    assert response.status_code == 200, response.text
    return response.json()


def test_el01_delete_completed_battle_only(tmp_path):
    async def scenario(c):
        finished = await create_battle(c, 'Удаляемый')
        ongoing = await create_battle(c, 'Оставить')
        status = await c.patch(f"/api/v1/encounters/{finished['id']}/status",
                               json={'status': 'completed'})
        assert status.status_code == 200
        response = await c.delete(f"/api/v1/encounters/{finished['id']}")
        assert response.status_code == 204, response.text
        assert (await c.get(f"/api/v1/encounters/{finished['id']}")).status_code == 404
        assert (await c.get(f"/api/v1/encounters/{ongoing['id']}")).status_code == 200
    run_case(tmp_path, scenario)


def test_el02_clear_only_completed_records_and_keep_active(tmp_path):
    async def scenario(c):
        completed1 = await create_battle(c, 'История 1')
        completed2 = await create_battle(c, 'История 2')
        unfinished = await create_battle(c, 'Не завершён')
        for entry in (completed1, completed2):
            r = await c.patch(f"/api/v1/encounters/{entry['id']}/status", json={'status': 'completed'})
            assert r.status_code == 200
        r = await c.patch(f"/api/v1/encounters/{unfinished['id']}/status", json={'status': 'in_progress'})
        assert r.status_code == 200
        cleared = await c.delete('/api/v1/encounters/history')
        assert cleared.status_code == 200, cleared.text
        assert cleared.json() == {'deleted': 2}
        remaining = (await c.get('/api/v1/encounters/')).json()
        assert [e['id'] for e in remaining] == [unfinished['id']]
        assert remaining[0]['status'] == 'in_progress'
    run_case(tmp_path, scenario)


def test_el03_clearing_empty_history_is_idempotent(tmp_path):
    async def scenario(c):
        r = await c.delete('/api/v1/encounters/history')
        assert r.status_code == 200 and r.json()['deleted'] == 0
    run_case(tmp_path, scenario)


def test_el04_missing_battle_returns_404(tmp_path):
    async def scenario(c):
        r = await c.delete('/api/v1/encounters/' + str(uuid.uuid4()))
        assert r.status_code == 404
    run_case(tmp_path, scenario)


def test_el05_discarding_ongoing_battle_preserves_library(tmp_path):
    async def scenario(c):
        battle = await create_battle(c)
        hero = await create_player(c)
        await add_player(c, battle, hero, 12)
        await start_battle(c, battle)
        assert (await c.delete(f"/api/v1/encounters/{battle['id']}")).status_code == 204
        assert (await c.get(f"/api/v1/encounters/{battle['id']}")).status_code == 404
        assert (await c.get(f"/api/v1/characters/{hero['id']}")).status_code == 200
    run_case(tmp_path, scenario)


def test_el06_removing_player_does_not_change_other_hp_or_library(tmp_path):
    async def scenario(c):
        battle = await create_battle(c)
        hero1, hero2 = await create_player(c, 'Один'), await create_player(c, 'Два')
        e = await add_player(c, battle, hero1, 20)
        e = await add_player(c, battle, hero2, 12)
        e = await start_battle(c, battle)
        victim = next(x for x in e['combatants'] if x['character_id'] == hero2['id'])
        response = await c.delete(f"/api/v1/encounters/{battle['id']}/combatants/{victim['id']}")
        assert response.status_code == 204
        state = (await c.get(f"/api/v1/encounters/{battle['id']}")).json()
        assert len(state['combatants']) == 1
        assert state['combatants'][0]['current_hp'] == 20
        assert state['combatants'][0]['is_defeated'] is False
        assert (await c.get(f"/api/v1/characters/{hero2['id']}")).status_code == 200
    run_case(tmp_path, scenario)


def test_el07_removing_current_actor_moves_to_actual_next(tmp_path):
    async def scenario(c):
        battle = await create_battle(c)
        members = [await create_player(c, f'Персонаж{i}') for i in range(3)]
        for hero, roll in zip(members, [20, 15, 10]):
            await add_player(c, battle, hero, roll)
        state = await start_battle(c, battle)
        ordered = sorted(state['combatants'], key=lambda x: x['turn_order'])
        assert state['active_combatant_id'] == ordered[0]['id']
        r = await c.delete(f"/api/v1/encounters/{battle['id']}/combatants/{ordered[0]['id']}")
        assert r.status_code == 204
        state = (await c.get(f"/api/v1/encounters/{battle['id']}")).json()
        assert state['active_combatant_id'] == ordered[1]['id']
        assert state['current_round'] == 1
        assert sorted(x['turn_order'] for x in state['combatants']) == [1, 2]
    run_case(tmp_path, scenario)


def test_el08_removing_last_actor_advances_round(tmp_path):
    async def scenario(c):
        battle = await create_battle(c)
        heroes = [await create_player(c, f'Последний{i}') for i in range(3)]
        for hero, roll in zip(heroes, [20, 15, 10]):
            await add_player(c, battle, hero, roll)
        state = await start_battle(c, battle)
        state = (await c.post(f"/api/v1/combat/{battle['id']}/next-turn")).json()
        state = (await c.post(f"/api/v1/combat/{battle['id']}/next-turn")).json()
        assert state['current_round'] == 1
        last = state['active_combatant_id']
        ordered = sorted(state['combatants'], key=lambda x: x['turn_order'])
        assert last == ordered[-1]['id']
        assert (await c.delete(f"/api/v1/encounters/{battle['id']}/combatants/{last}")).status_code == 204
        result = (await c.get(f"/api/v1/encounters/{battle['id']}")).json()
        assert result['active_combatant_id'] == ordered[0]['id']
        assert result['current_round'] == 2
    run_case(tmp_path, scenario)


def test_el09_removing_waiting_reinforcement_preserves_current_turn(tmp_path):
    async def scenario(c):
        battle = await create_battle(c)
        main = await create_player(c, 'Стартовый')
        new = await create_player(c, 'Запасной')
        await add_player(c, battle, main, 12)
        state = await start_battle(c, battle)
        before_active = state['active_combatant_id']
        state = await add_player(c, battle, new, 20)
        reinforcement = next(x for x in state['combatants'] if x['character_id'] == new['id'])
        assert reinforcement['turn_order'] is None
        assert (await c.delete(f"/api/v1/encounters/{battle['id']}/combatants/{reinforcement['id']}")).status_code == 204
        current = (await c.get(f"/api/v1/encounters/{battle['id']}")).json()
        assert current['active_combatant_id'] == before_active
        assert current['current_round'] == 1
    run_case(tmp_path, scenario)
