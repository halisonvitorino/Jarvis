"""Listagem, abertura e fechamento de programas (Fase 5)."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.automation import processes
from jarvis.automation.safety import (
    CapabilityUnavailable,
    ConfirmationRequired,
    ProgramNotAllowed,
    SafetyPolicy,
)
from jarvis.core.config import load_settings


def _policy(tmp_path: Path) -> SafetyPolicy:
    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        automation_allowed_programs=["notepad"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    return SafetyPolicy(settings)


def _run(stdout: str, returncode: int = 0):
    def runner(*args, **kwargs):
        return SimpleNamespace(stdout=stdout, returncode=returncode)

    return runner


def test_lista_processos_do_tasklist() -> None:
    runner = _run('"notepad.exe","1234","Console","1","10.000 K"\n')

    assert processes._tasklist(runner) == [{"name": "notepad.exe", "pid": 1234}]


def test_lista_processos_do_ps() -> None:
    runner = _run("  1234 notepad\n  5678 bash\n")

    assert processes._ps(runner) == [
        {"name": "notepad", "pid": 1234},
        {"name": "bash", "pid": 5678},
    ]


def test_lista_recusa_limite_invalido() -> None:
    with pytest.raises(ValueError):
        processes.list_processes(limit=0)


def test_abre_programa_permitido(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path)
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    monkeypatch.setattr(processes.shutil, "which", lambda name: f"/bin/{name}")
    chamadas: list[list[str]] = []

    def launcher(command: list[str]):
        chamadas.append(command)
        return SimpleNamespace(pid=42)

    result = processes.open_program("notepad", policy, launcher=launcher)

    assert result == {"action": "open", "program": "notepad", "pid": 42}
    assert chamadas == [["/bin/notepad"]]


def test_nao_abre_programa_fora_da_lista(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ProgramNotAllowed):
        processes.open_program("powershell", policy)


def test_no_windows_ignora_binario_sem_extensao(monkeypatch) -> None:
    """O ``notepad`` do Git Bash não é um executável Win32 válido."""

    def fake_which(name: str) -> str | None:
        if name == "notepad":
            return "C:/Git/usr/bin/notepad"
        if name == "notepad.exe":
            return "C:/Windows/System32/notepad.exe"
        return None

    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    monkeypatch.setattr(processes.shutil, "which", fake_which)

    assert processes._find_executable("notepad") == "C:/Windows/System32/notepad.exe"


def test_abre_programa_inexistente(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path)
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    monkeypatch.setattr(processes.shutil, "which", lambda name: None)

    with pytest.raises(CapabilityUnavailable):
        processes.open_program("notepad", policy)


def test_nao_abre_programa_com_caminho(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ProgramNotAllowed):
        processes.open_program("sub/notepad", policy)
    with pytest.raises(ProgramNotAllowed):
        processes.open_program("C:\\tmp\\notepad", policy)


def test_nao_fecha_o_proprio_jarvis(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        processes.close_program(os.getpid(), policy, confirm=True, run=_run(""))


def test_nao_fecha_o_processo_pai(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    parent = os.getppid()
    if parent in (0, os.getpid()):
        pytest.skip("Sem processo pai válido neste ambiente")

    with pytest.raises(ValueError):
        processes.close_program(parent, policy, confirm=True, run=_run(""))


@pytest.mark.skipif(os.name != "nt", reason="PIDs do núcleo existem só no Windows")
def test_nao_fecha_pid_do_nucleo_do_windows(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ValueError):
        processes.close_program(4, policy, confirm=True, run=_run(""))


def test_fecha_processo_sem_confirmacao(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ConfirmationRequired):
        processes.close_program(1234, policy)


@pytest.mark.skipif(os.name != "nt", reason="taskkill existe apenas no Windows")
def test_processo_ja_encerrado_nao_e_erro(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path)
    monkeypatch.setattr(processes, "_process_exists", lambda pid, run: False)

    result = processes.close_program(1234, policy, confirm=True, run=_run("", returncode=1))

    assert result == {"action": "close", "pid": 1234}


@pytest.mark.skipif(os.name != "nt", reason="taskkill existe apenas no Windows")
def test_fecha_processo_com_confirmacao(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    runner = _run("", returncode=0)

    result = processes.close_program(1234, policy, confirm=True, run=runner)

    assert result == {"action": "close", "pid": 1234}
