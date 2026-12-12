"""Abertura, fechamento e listagem de programas.

No Windows usa ``tasklist`` e ``taskkill``; em outros sistemas usa ``ps`` e
sinais do processo. O programa aberto precisa estar na lista permitida.
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Any, Callable

from jarvis.automation.safety import (
    CapabilityUnavailable,
    SafetyPolicy,
)


def _tasklist(run: Callable[..., subprocess.CompletedProcess[str]]) -> list[dict[str, Any]]:
    result = run(
        ["tasklist", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
    )
    processes: list[dict[str, Any]] = []
    for row in csv.reader(io.StringIO(result.stdout)):
        if len(row) < 2:
            continue
        try:
            pid = int(row[1])
        except ValueError:
            continue
        processes.append({"name": row[0], "pid": pid})
    return processes


def _ps(
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> list[dict[str, Any]]:
    result = run(
        ["ps", "-eo", "pid=,comm="],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
    )
    processes: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        processes.append({"name": parts[1], "pid": int(parts[0])})
    return processes


def list_processes(
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Lista processos com nome e PID.

    Raises:
        CapabilityUnavailable: O comando do sistema não está disponível.
    """
    if limit < 1:
        raise ValueError("O limite deve ser maior que zero.")
    command = "tasklist" if os.name == "nt" else "ps"
    if shutil.which(command) is None:
        raise CapabilityUnavailable(f"O comando '{command}' não está disponível.")
    processes = _tasklist(run) if os.name == "nt" else _ps(run)
    return processes[:limit]


def open_program(
    program: str,
    policy: SafetyPolicy,
    *,
    args: list[str] | None = None,
    launcher: Callable[..., Any] = subprocess.Popen,
) -> dict[str, Any]:
    """Abre um programa permitido e devolve o PID."""
    policy.ensure_enabled()
    name = policy.ensure_program(program)
    executable = shutil.which(name) or shutil.which(program.strip())
    if executable is None:
        raise CapabilityUnavailable(f"Programa não encontrado: {program}")
    command = [executable, *(args or [])]
    try:
        process = launcher(command)
    except OSError as exc:
        raise CapabilityUnavailable(f"Não foi possível abrir o programa: {name}") from exc
    pid = int(getattr(process, "pid", 0) or 0)
    policy.log("processes.open", f"{name} pid={pid}")
    return {"action": "open", "program": name, "pid": pid}


def close_program(
    pid: int,
    policy: SafetyPolicy,
    *,
    confirm: bool = False,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    """Fecha um processo. Exige confirmação."""
    policy.ensure_enabled()
    policy.ensure_confirmation(confirm)
    if pid <= 0:
        raise ValueError("O PID deve ser maior que zero.")

    if os.name == "nt":
        result = run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if result.returncode != 0:
            raise CapabilityUnavailable(f"Não foi possível fechar o PID {pid}.")
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            raise CapabilityUnavailable(f"Não foi possível fechar o PID {pid}.") from exc

    policy.log("processes.close", f"pid={pid}", level="WARNING")
    return {"action": "close", "pid": pid}


def program_path(program: str) -> Path | None:
    """Devolve o caminho do executável, se existir no PATH."""
    found = shutil.which(program.strip())
    return Path(found) if found else None
