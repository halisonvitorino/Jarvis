"""O servidor Uvicorn encerra quando recebe ``should_exit``."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from pathlib import Path

import pytest

from jarvis.core.config import load_settings
from jarvis.ui.api import create_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _settings(tmp_path: Path):
    return load_settings(
        _env_file=None,
        automation_enabled=False,
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
    )


def test_servidor_encerra_com_should_exit(tmp_path: Path) -> None:
    uvicorn = pytest.importorskip("uvicorn")

    app = create_app(manager=object(), settings=_settings(tmp_path), load_tts=False)
    config = uvicorn.Config(app, host="127.0.0.1", port=_free_port(), log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True)
    thread.start()

    deadline = time.monotonic() + 60
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert server.started, "o servidor não iniciou"

    server.should_exit = True
    thread.join(timeout=30)

    assert not thread.is_alive(), "o servidor não encerrou depois de should_exit"
