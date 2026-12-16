"""Apelidos de programas em português (Fase 5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.automation.safety import PROGRAM_ALIASES, ProgramNotAllowed, SafetyPolicy
from jarvis.core.config import load_settings


def _policy(tmp_path: Path, programs: list[str]) -> SafetyPolicy:
    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        automation_allowed_programs=programs,
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    return SafetyPolicy(settings)


def test_apelido_em_portugues_aponta_para_o_executavel(tmp_path: Path) -> None:
    policy = _policy(tmp_path, ["notepad", "calc", "mspaint"])

    assert policy.ensure_program("calculadora") == "calc"
    assert policy.ensure_program("Bloco de Notas") == "notepad"
    assert policy.ensure_program("paint") == "mspaint"


def test_apelido_respeita_a_lista_permitida(tmp_path: Path) -> None:
    policy = _policy(tmp_path, ["notepad"])

    with pytest.raises(ProgramNotAllowed) as erro:
        policy.ensure_program("calculadora")
    assert "calculadora" in str(erro.value)
    assert "notepad" in str(erro.value)


def test_apelidos_apontam_para_nomes_simples() -> None:
    for alias, target in PROGRAM_ALIASES.items():
        assert alias == alias.strip().lower()
        assert target and "/" not in target and "\\" not in target
