"""D&D Combat Assistant: изолированные автоматические Smoke-тесты.

Запуск из корня проекта: python -m pytest -v tests/test_smoke.py

Тесты самостоятельно:
1) создают ВРЕМЕННУЮ базу SQLite;
2) применяют к ней миграции Alembic;
3) запускают отдельный сервер Uvicorn на свободном порту;
4) выполняют три HTTP-проверки;
5) останавливают сервер и удаляют временные файлы.
Рабочая база данных при этом не используется.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

import httpx
import pytest
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class RetryingTemporaryDirectory(tempfile.TemporaryDirectory):
    """На Windows SQLite иногда освобождает файл не сразу после остановки Uvicorn."""

    def cleanup(self):
        for _ in range(20):
            try:
                super().cleanup()
                return
            except PermissionError:
                time.sleep(0.25)
        warnings.warn(
            "Windows пока блокирует временную тестовую БД: "
            f"{self.name}. Основные тесты завершены; "
            "каталог можно удалить после завершения процессов Python.",
            RuntimeWarning,
        )


def _get_available_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def backend_url():
    """Запустить Backend с отдельной тестовой БД и гарантированно всё убрать."""
    with RetryingTemporaryDirectory(prefix="dnd_smoke_") as tmp_dir:
        temp_dir = Path(tmp_dir)
        db_path = temp_dir / "smoke_test.db"

        # Явно задаём DATABASE_URL: даже если в проекте есть .env,
        # рабочая БД НЕ может быть использована этим тестовым процессом.
        database_url = URL.create(
            "sqlite+aiosqlite", database=db_path.as_posix()
        ).render_as_string(hide_password=False)
        env = os.environ.copy()
        env["DATABASE_URL"] = database_url
        env["LOCALAPPDATA"] = str(temp_dir)

        migrations = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if migrations.returncode != 0:
            pytest.fail(
                "Не удалось подготовить ВРЕМЕННУЮ тестовую базу:\n"
                + migrations.stdout + "\n" + migrations.stderr
            )

        port = _get_available_port()
        base_url = f"http://127.0.0.1:{port}"
        server_log = temp_dir / "uvicorn.log"

        with server_log.open("w", encoding="utf-8") as log:
            # Запускаем Uvicorn через тестовый helper, который можно
            # корректно остановить через stdin (в т.ч. на Windows).
            process = subprocess.Popen(
                [
                    sys.executable, "-u",
                    str(PROJECT_ROOT / "tests" / "coverage_server.py"),
                    str(port),
                ],
                cwd=PROJECT_ROOT,
                env=env,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
            )
            try:
                # Ожидание готовности реального HTTP-сервера.
                ready = False
                with httpx.Client(timeout=1.0, trust_env=False) as client:
                    for _ in range(80):
                        if process.poll() is not None:
                            break
                        try:
                            response = client.get(base_url + "/openapi.json")
                            if response.status_code == 200:
                                ready = True
                                break
                        except httpx.RequestError:
                            pass
                        time.sleep(0.25)

                if not ready:
                    log.flush()
                    pytest.fail(
                        "Тестовый Backend не запустился. Лог сервера:\n"
                        + server_log.read_text(encoding="utf-8", errors="replace")
                    )

                yield base_url
            finally:
                if process.poll() is None:
                    try:
                        # В отличие от terminate() на Windows, STOP
                        # даёт приложению и coverage.py завершиться штатно.
                        if process.stdin is not None:
                            process.stdin.write("STOP\n")
                            process.stdin.flush()
                        process.wait(timeout=20)
                    except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                        # Только аварийный запасной вариант.
                        if process.poll() is None:
                            process.terminate()
                            try:
                                process.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait(timeout=5)
                if process.stdin is not None:
                    process.stdin.close()


def test_sm01_backend_starts(backend_url):
    """SM-01: отдельный процесс Backend успешно запущен и отвечает."""
    with httpx.Client(trust_env=False, timeout=5.0) as client:
        response = client.get(backend_url + "/openapi.json")
    assert response.status_code == 200, response.text
    schema = response.json()
    assert schema.get("info", {}).get("title") == "D&D Initiative"
    assert "/api/v1/characters/" in schema.get("paths", {})


def test_sm02_swagger_docs_available(backend_url):
    """SM-02: Swagger UI открывается через HTTP."""
    with httpx.Client(trust_env=False, timeout=5.0) as client:
        response = client.get(backend_url + "/docs")
    assert response.status_code == 200, response.text
    assert "Swagger UI" in response.text


def test_sm03_empty_character_list(backend_url):
    """SM-03: на новой тестовой БД список персонажей пуст и запрос успешен."""
    with httpx.Client(trust_env=False, timeout=5.0) as client:
        response = client.get(backend_url + "/api/v1/characters/")
    assert response.status_code == 200, response.text
    assert response.json() == []
