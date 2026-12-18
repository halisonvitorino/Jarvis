"""Controle de mouse, teclado e atalhos (Fase 5), com backend falso."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.automation import input_control
from jarvis.automation.safety import InputDisabled, SafetyPolicy
from jarvis.core.config import load_settings


class _FakePyAutoGUI:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def moveTo(self, x, y, duration=0.0):
        self.calls.append(("moveTo", x, y, duration))

    def click(self, x, y, clicks=1):
        self.calls.append(("click", x, y, clicks))

    def write(self, text, interval=0.0):
        self.calls.append(("write", text, interval))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))

    def scroll(self, amount):
        self.calls.append(("scroll", amount))


def _policy(tmp_path: Path, *, input_enabled: bool = True) -> SafetyPolicy:
    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_input_enabled=input_enabled,
        automation_allowed_dirs=[tmp_path / "auto"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    return SafetyPolicy(settings)


@pytest.fixture
def backend(monkeypatch):
    fake = _FakePyAutoGUI()
    monkeypatch.setattr(input_control, "_backend", lambda: fake)
    return fake


def test_move_clique_texto_e_atalho(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    input_control.move_mouse(10, 20, policy)
    input_control.click(10, 20, policy, clicks=2)
    input_control.type_text("olá", policy)
    input_control.hotkey(["ctrl", "c"], policy)
    input_control.scroll(-3, policy)

    assert backend.calls == [
        ("moveTo", 10, 20, 0.2),
        ("click", 10, 20, 2),
        ("write", "olá", 0.01),
        ("hotkey", ("ctrl", "c")),
        ("scroll", -3),
    ]


def test_controle_de_entrada_desligado(tmp_path: Path) -> None:
    policy = _policy(tmp_path, input_enabled=False)

    with pytest.raises(InputDisabled):
        input_control.move_mouse(1, 1, policy)


def test_coordenadas_invalidas(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        input_control.move_mouse(-1, 0, policy)


def test_tecla_invalida(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        input_control.hotkey(["ctrl; rm"], policy)


def test_dispatch_recusa_click_sem_coordenadas(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        input_control.dispatch("click", {}, policy)

    assert backend.calls == []


def test_texto_vazio_ou_longo(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        input_control.type_text("", policy)
    with pytest.raises(ValueError):
        input_control.type_text("x" * 4001, policy)
    assert backend.calls == []


def test_scroll_fora_do_intervalo(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    for amount in (-101, 101):
        with pytest.raises(ValueError):
            input_control.scroll(amount, policy)
    assert backend.calls == []


def test_cliques_invalidos(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    for clicks in (0, 4):
        with pytest.raises(ValueError):
            input_control.click(10, 20, policy, clicks=clicks)
    assert backend.calls == []


def test_dispatch_recusa_acao_desconhecida(tmp_path: Path, backend) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        input_control.dispatch("explode", {}, policy)
