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

from jarvis.automation.safety import (
    CapabilityUnavailable,
    ProgramNotAllowed,
    SafetyPolicy,
)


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


def _resolve_process(
    pid: int,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any] | None:
    """Resolve o nome atual de um PID exato, ou ``None`` se não existir.

    Não usa a listagem truncada de :func:`list_processes`. Falha do comando
    de consulta vira ``CapabilityUnavailable`` em vez de "não existe", para
    não mascarar erro do sistema operacional.

    Raises:
        CapabilityUnavailable: O comando de consulta não está disponível ou
            falhou.
    """
    if _is_windows():
        try:
            result = run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise CapabilityUnavailable(
                f"Não foi possível consultar o PID {pid}."
            ) from exc
        if result.returncode != 0:
            raise CapabilityUnavailable(f"Não foi possível consultar o PID {pid}.")
        for row in csv.reader(io.StringIO(result.stdout or "")):
            if len(row) < 2:
                continue
            try:
                row_pid = int(row[1])
            except ValueError:
                continue
            if row_pid == pid:
                return {"name": row[0], "pid": pid}
        return None

    try:
        result = run(
            ["ps", "-p", str(pid), "-o", "comm="],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise CapabilityUnavailable(f"Não foi possível consultar o PID {pid}.") from exc
    if result.returncode not in (0, 1):
        raise CapabilityUnavailable(f"Não foi possível consultar o PID {pid}.")
    if result.returncode == 1:
        return None
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    if not lines:
        return None
    return {"name": lines[0], "pid": pid}


def _refuse_protected(pid: int) -> None:
    """Recusa o próprio JARVIS, o processo pai e os PIDs do núcleo."""
    if pid == os.getpid():
        raise ValueError("O JARVIS não pode fechar o próprio processo.")
    if pid == os.getppid():
        raise ValueError("O JARVIS não pode fechar o processo que o iniciou.")
    if _is_windows() and pid <= 4:
        raise ValueError("O PID pertence ao núcleo do Windows.")


def validate_close_target(
    pid: int,
    policy: SafetyPolicy,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    """Valida um alvo de fechamento sem matar nada.

    Confere PID válido, não protegido, existente e com o nome atual na
    allowlist de programas. Usado pela rota antes de emitir confirmação e por
    :func:`close_program` antes de fechar.

    Raises:
        ValueError: PID inválido, protegido ou inexistente.
        ProgramNotAllowed: Nome atual fora da allowlist ou inválido.
        CapabilityUnavailable: O comando de consulta falhou.
    """
    if pid <= 0:
        raise ValueError("O PID deve ser maior que zero.")
    _refuse_protected(pid)
    current = _resolve_process(pid, run)
    if current is None:
        raise ValueError(f"O processo de PID {pid} não existe.")
    program = policy.ensure_program(current["name"])
    return {"pid": pid, "program": program}


def close_program(
    pid: int,
    policy: SafetyPolicy,
    *,
    confirm: bool = False,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    """Fecha um processo cujo nome atual esteja na allowlist. Exige confirmação.

    O nome do PID é resolvido e autorizado antes do kill e revalidado logo
    antes de matar. Existe janela teórica residual (TOCTOU) entre a última
    consulta e o kill.

    Raises:
        ValueError: PID inválido, protegido, inexistente ou trocado.
        ProgramNotAllowed: Nome atual fora da allowlist ou inválido.
        CapabilityUnavailable: O sistema não fechou o processo ou a consulta
            falhou.
    """
    policy.ensure_enabled()
    policy.ensure_confirmation(confirm)
    target = validate_close_target(pid, policy, run=run)
    program = target["program"]

    current = _resolve_process(pid, run)
    if current is None:
        raise ValueError(f"O processo de PID {pid} não existe mais.")
    current_program = policy.ensure_program(current["name"])
    if current_program != program:
        raise ValueError(
            f"O PID {pid} agora pertence a outro processo ({current_program}); "
            "fechamento cancelado."
        )

    if _is_windows():
        try:
            result = run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise CapabilityUnavailable(f"Não foi possível fechar o PID {pid}.") from exc
        if result.returncode != 0:
            remaining = _resolve_process(pid, run)
            if remaining is not None:
                try:
                    remaining_program = policy.ensure_program(remaining["name"])
                except ProgramNotAllowed:
                    remaining_program = None
                if remaining_program == program:
                    raise CapabilityUnavailable(f"Não foi possível fechar o PID {pid}.")
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            if _resolve_process(pid, run) is not None:
                raise CapabilityUnavailable(f"Não foi possível fechar o PID {pid}.") from exc

    policy.log("processes.close", f"{program} pid={pid}", level="WARNING")
    return {"action": "close", "pid": pid, "program": program}
