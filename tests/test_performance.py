"""Небольшой автоматизированный замер отклика и устойчивости локального D&D API.

Запуск из корня проекта:
    python -m pytest -v -s tests/test_performance.py

Работает с изолированной временной SQLite и тестовым сервером из test_smoke.py.
Не является стресс-тестом и НЕ устанавливает нормативы времени ответа.
"""

import csv
import math
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from test_smoke import backend_url  # noqa: F401 — импорт pytest-фикстуры

REPORT_PATH = Path(__file__).resolve().parents[1] / "performance_results.csv"


def percentile(values, percent):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * percent / 100) - 1)]


def timed_request(client, method, path, *, json=None, expected=200):
    started = time.perf_counter()
    response = client.request(method, path, json=json)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert response.status_code == expected, (
        f"{method} {path}: ожидался HTTP {expected}, "
        f"получен {response.status_code}; {response.text[:400]}"
    )
    return elapsed_ms, response


@pytest.fixture(scope="module")
def results():
    rows = []
    yield rows
    with REPORT_PATH.open("w", encoding="utf-8-sig", newline="") as report:
        writer = csv.DictWriter(report, fieldnames=[
            "scenario", "requests", "mean_ms", "median_ms", "p95_ms", "max_ms"
        ])
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nРезультаты измерений сохранены: {REPORT_PATH}")


def record(rows, scenario, timings):
    row = {
        "scenario": scenario,
        "requests": len(timings),
        "mean_ms": round(statistics.mean(timings), 2),
        "median_ms": round(statistics.median(timings), 2),
        "p95_ms": round(percentile(timings, 95), 2),
        "max_ms": round(max(timings), 2),
    }
    rows.append(row)
    print(f"\n{scenario}: {row['requests']} запросов; "
          f"медиана {row['median_ms']} мс; "
          f"p95 {row['p95_ms']} мс; "
          f"максимум {row['max_ms']} мс")


@pytest.fixture(scope="module")
def api(backend_url):
    with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
        yield client


def test_p01_character_list_30_reads(api, results):
    timings = []
    for _ in range(30):
        ms, response = timed_request(api, "GET", "/api/v1/characters/")
        assert isinstance(response.json(), list)
        timings.append(ms)
    record(results, "P01_GET_characters_30", timings)


def test_p02_encounter_list_30_reads(api, results):
    timings = []
    for _ in range(30):
        ms, response = timed_request(api, "GET", "/api/v1/encounters/")
        assert isinstance(response.json(), list)
        timings.append(ms)
    record(results, "P02_GET_encounters_30", timings)


def test_p03_monster_list_30_reads(api, results):
    timings = []
    for _ in range(30):
        ms, response = timed_request(api, "GET", "/api/v1/monsters/")
        assert isinstance(response.json(), list)
        timings.append(ms)
    record(results, "P03_GET_monsters_30", timings)


def test_p04_create_and_read_15_characters(api, results):
    timings = []
    for _ in range(15):
        ms, response = timed_request(
            api, "POST", "/api/v1/characters/",
            json={
                "name": "Perf_" + uuid4().hex,
                "type": "player", "initiative_modifier": 0, "max_hp": 20,
            },
            expected=201,
        )
        timings.append(ms)
        character_id = response.json()["id"]
        ms, retrieved = timed_request(api, "GET", f"/api/v1/characters/{character_id}")
        assert retrieved.json()["id"] == character_id
        timings.append(ms)
    record(results, "P04_POST_and_GET_characters_30", timings)


def test_p05_eight_clients_read_in_parallel(backend_url, results):
    """8 параллельных клиентов, по 5 GET: лёгкий тест устойчивости, НЕ стресс-тест."""

    def worker(_):
        latencies = []
        with httpx.Client(base_url=backend_url, timeout=10.0, trust_env=False) as client:
            for _ in range(5):
                ms, response = timed_request(client, "GET", "/api/v1/characters/")
                assert isinstance(response.json(), list)
                latencies.append(ms)
        return latencies

    with ThreadPoolExecutor(max_workers=8) as executor:
        groups = list(executor.map(worker, range(8)))
    timings = [elapsed for group in groups for elapsed in group]
    assert len(timings) == 40
    record(results, "P05_8_parallel_clients_40_GET", timings)
