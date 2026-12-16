"""Listagem, foco e movimentação de janelas com backend falso."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.automation import windows
from jarvis.automation.safety import SafetyPolicy
from jarvis.core.config import load_settings


class _FakeBackend:
    def __init__(self) -> None:
        self.focused: list[int] = []
        self.moved: list[tuple] = []

    def list_windows(self) -> list[dict[str, Any]]:
        return [{"id": 10, "title": "Bloco de notas"}]

    def focus(self, window_id: int) -> None:
        self.focused.append(window_id)

    def move(self, window_id: int, x: int, y: int, width: int, height: int) -> None:
        self.moved.append((window_id, x, y, width, height))


def _policy(tmp_path: Path) -> SafetyPolicy:
    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    return SafetyPolicy(settings)


@pytest.fixture
def backend():
    fake = _FakeBackend()
    windows.set_backend(fake)
    yield fake
    windows.set_backend(None)


def test_lista_janelas(tmp_path: Path, backend) -> None:
    result = windows.list_windows(_policy(tmp_path))

    assert result == {"windows": [{"id": 10, "title": "Bloco de notas"}]}


def test_foca_e_move_janela(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    windows.focus_window(10, policy)
    windows.move_window(10, 0, 0, 800, 600, policy)

    assert backend.focused == [10]
    assert backend.moved == [(10, 0, 0, 800, 600)]


def test_recusa_identificador_invalido(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        windows.focus_window(0, policy)


def test_recusa_tamanho_invalido(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        windows.move_window(10, 0, 0, 0, 600, policy)
