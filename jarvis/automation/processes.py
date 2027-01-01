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
from typing import Any, Callable

from jarvis.automation.safety import CapabilityUnavailable, SafetyPolicy


def _tasklist(
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> list[dict[str, Any]]:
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


#: Extensões que o Windows executa direto. Um arquivo sem extensão no
#: ``PATH`` (por exemplo o ``notepad`` do Git Bash) não é um binário Win32.
#: ``.bat`` e ``.cmd`` ficam de fora: script não é aberto pela automação.
_WINDOWS_EXECUTABLE_EXTS = (".exe", ".com")

#: Extensões de script recusadas fora do Windows.
_SCRIPT_EXTS = (".bat", ".cmd", ".ps1", ".vbs", ".js", ".sh")


def _is_windows() -> bool:
    return os.name == "nt"


def _find_executable(name: str) -> str | None:
    """Localiza o binário real do programa no ``PATH``.

    No Windows a busca considera apenas ``.exe`` e ``.com``. Sem isso,
    ``shutil.which`` devolve primeiro um arquivo sem extensão (como o
    ``notepad`` do Git Bash), e o ``Popen`` falha com ``WinError 193``. Um
    resultado com outra extensão é recusado, nunca lançado. Fora do Windows,
    ``shutil.which`` é mantido, mas resultado com extensão de script é
    recusado.
    """
    if not _is_windows():
        found = shutil.which(name)
        if not found or found.lower().endswith(_SCRIPT_EXTS):
            return None
        return found
    for extension in _WINDOWS_EXECUTABLE_EXTS:
        found = shutil.which(name + extension)
        if found and found.lower().endswith(extension):
            return found
    return None


def open_program(
    program: str,
    policy: SafetyPolicy,
    *,
    launcher: Callable[..., Any] = subprocess.Popen,
) -> dict[str, Any]:
    """Abre um programa permitido, sem argumentos, e devolve o PID."""
    policy.ensure_enabled()
    name = policy.ensure_program(program)
    executable = _find_executable(name)
    if executable is None:
        raise CapabilityUnavailable(f"Programa não encontrado: {name}")
    try:
        process = launcher([executable])
    except OSError as exc:
        raise CapabilityUnavailable(f"Não foi possível abrir o programa: {name}") from exc
    pid = int(getattr(process, "pid", 0) or 0)
    policy.log("processes.open", f"{name} pid={pid}")
    return {"action": "open", "program": name, "pid": pid}


def _process_exists(
    pid: int, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> bool:
    """Diz se o PID ainda está na lista de processos do Windows."""
    result = run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    return str(pid) in result.stdout


def _refuse_protected(pid: int) -> None:
    """Recusa o próprio JARVIS, o processo pai e os PIDs do núcleo."""
    if pid == os.getpid():
        raise ValueError("O JARVIS não pode fechar o próprio processo.")
    if pid == os.getppid():
        raise ValueError("O JARVIS não pode fechar o processo que o iniciou.")
    if os.name == "nt" and pid <= 4:
        raise ValueError("O PID pertence ao núcleo do Windows.")


def close_program(
    pid: int,
    policy: SafetyPolicy,
    *,
    confirm: bool = False,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    """Fecha um processo. Exige confirmação.

    Raises:
        ValueError: PID inválido ou protegido.
        CapabilityUnavailable: O sistema não fechou o processo.
    """
    policy.ensure_enabled()
    policy.ensure_confirmation(confirm)
    if pid <= 0:
        raise ValueError("O PID deve ser maior que zero.")
    _refuse_protected(pid)

    if os.name == "nt":
        result = run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if result.returncode != 0 and _process_exists(pid, run):
            raise CapabilityUnavailable(f"Não foi possível fechar o PID {pid}.")
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            raise CapabilityUnavailable(f"Não foi possível fechar o PID {pid}.") from exc

    policy.log("processes.close", f"pid={pid}", level="WARNING")
    return {"action": "close", "pid": pid}
