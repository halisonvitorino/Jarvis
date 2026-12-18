"""Testes do comando único de desenvolvimento (scripts/start_dev.py)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

import scripts.start_dev as start_dev


class FakeProcess:
    """Processo falso: guarda os argumentos e simula poll/terminate/wait."""

    def __init__(self, args, kwargs, exit_codes=None):
        self.args = args
        self.kwargs = kwargs
        self.stdout = iter(())
        self.exit_codes = list(exit_codes or [])
        self.terminated = False
        self.killed = False
        self.wait_timeout = None

    def poll(self):
        if self.exit_codes:
            return self.exit_codes.pop(0)
        return None

    def terminate(self):
        self.terminated = True
        self.exit_codes = [0]

    def wait(self, timeout=None):
        self.wait_timeout = timeout
        return 0

    def kill(self):
        self.killed = True


def _install_fakes(monkeypatch, processes, sleeps=0):
    """Instala Popen e sleep falsos; devolve a lista de processos criados."""
    monkeypatch.setattr(start_dev.shutil, "which", lambda name: "npm")
    monkeypatch.setattr(
        start_dev.subprocess,
        "Popen",
        lambda args, **kwargs: _record(processes, args, kwargs),
    )
    remaining = {"n": sleeps}

    def fake_sleep(_seconds):
        if remaining["n"] <= 0:
            raise KeyboardInterrupt
        remaining["n"] -= 1

    monkeypatch.setattr(start_dev.time, "sleep", fake_sleep)


def _record(processes, args, kwargs):
    if len(processes) == 0:
        fake = FakeProcess(args, kwargs, exit_codes=[None, 0])
    else:
        fake = FakeProcess(args, kwargs)
    processes.append(fake)
    return fake


def test_paths_e_portas_do_comando_unico():
    assert start_dev.HOST == "127.0.0.1"
    assert start_dev.BACKEND_PORT == 8001
    assert start_dev.FRONTEND_PORT == 8080
    assert (start_dev.ROOT / "jarvis" / "ui" / "api.py").is_file()
    assert start_dev.FRONTEND == start_dev.ROOT / "jarvis" / "ui" / "tanstack"
    assert (start_dev.FRONTEND / "package.json").is_file()


def test_sem_npm_retorna_erro(monkeypatch, capsys):
    monkeypatch.setattr(start_dev.shutil, "which", lambda name: None)
    code = start_dev.main()
    assert code == 1
    assert "npm não encontrado" in capsys.readouterr().err


def test_sobe_backend_e_frontend_e_encerra_ao_sair(monkeypatch, capsys):
    processes: list[FakeProcess] = []
    _install_fakes(monkeypatch, processes, sleeps=1)

    code = start_dev.main()

    assert code == 0
    assert len(processes) == 2
    backend, frontend = processes
    assert backend.args == [
        sys.executable,
        "-m",
        "uvicorn",
        "jarvis.ui.api:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8001",
    ]
    assert backend.kwargs["cwd"] == start_dev.ROOT
    assert frontend.args == ["npm", "run", "dev"]
    assert frontend.kwargs["cwd"] == start_dev.FRONTEND
    assert frontend.terminated is True
    assert backend.terminated is True
    out = capsys.readouterr().out
    assert "JARVIS: painel http://127.0.0.1:8080 | API http://127.0.0.1:8001" in out


def test_falha_de_um_processo_encerra_o_outro(monkeypatch, capsys):
    processes: list[FakeProcess] = []
    _install_fakes(monkeypatch, processes, sleeps=5)
    # O backend termina com código 1 logo na primeira checagem.
    monkeypatch.setattr(
        start_dev.subprocess,
        "Popen",
        lambda args, **kwargs: _record_failure(processes, args, kwargs),
    )

    code = start_dev.main()

    assert code == 1
    assert len(processes) == 2
    assert processes[1].terminated is True
    assert "backend terminou com código 1" in capsys.readouterr().out


def _record_failure(processes, args, kwargs):
    if len(processes) == 0:
        fake = FakeProcess(args, kwargs, exit_codes=[1])
    else:
        fake = FakeProcess(args, kwargs)
    processes.append(fake)
    return fake


def test_timeout_de_encerramento_usa_kill(monkeypatch):
    processes: list[FakeProcess] = []
    _install_fakes(monkeypatch, processes, sleeps=0)

    def raise_timeout(self, timeout=None):
        raise subprocess.TimeoutExpired(cmd=self.args, timeout=timeout)

    monkeypatch.setattr(FakeProcess, "wait", raise_timeout)

    code = start_dev.main()

    assert code == 0
    assert processes[1].killed is True
