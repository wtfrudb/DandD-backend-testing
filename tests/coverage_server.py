"""Тестовый Uvicorn, завершаемый командой STOP без принудительного убийства.

Используется только автоматическими тестами. Рабочий Backend не изменяет.
"""

import sys
import threading
from pathlib import Path

# При запуске как файла Python добавляет tests/ в sys.path,
# но приложение находится уровнем выше.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn


def main():
    port = int(sys.argv[1])
    app_path = sys.argv[2] if len(sys.argv) > 2 else "app.main:app"
    server = uvicorn.Server(uvicorn.Config(
        app_path, host="127.0.0.1", port=port, log_level="info"
    ))

    def read_stop_command():
        # stdin подключён через PIPE к родительскому процессу pytest.
        try:
            for command in sys.stdin:
                if command.strip().upper() == "STOP":
                    break
        finally:
            # Uvicorn нормально выполнит shutdown и закроет SQLite.
            # После этого coverage.py успеет записать статистику.
            server.should_exit = True

    threading.Thread(target=read_stop_command, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
