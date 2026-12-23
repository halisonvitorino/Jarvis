"""Criação, movimentação, renomeação e exclusão de arquivos.

Todas as operações ficam dentro das pastas permitidas por
``JARVIS_AUTOMATION_ALLOWED_DIRS``. A exclusão e a sobrescrita exigem
confirmação.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Any, Callable

from jarvis.automation.safety import SafetyPolicy


def create_file(
    path: str,
    content: str,
    policy: SafetyPolicy,
    *,
    overwrite: bool = False,
    confirm: bool = False,
) -> dict[str, Any]:
    """Cria um arquivo de texto dentro das pastas permitidas."""
    policy.ensure_enabled()
    target = policy.resolve_path(path)
    if target.exists():
        if not overwrite:
            raise FileExistsError(f"O arquivo já existe: {target.name}")
        policy.ensure_confirmation(confirm)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    policy.log("files.create", str(target))
    return {"action": "create", "path": str(target), "bytes": target.stat().st_size}


def move_path(source: str, destination: str, policy: SafetyPolicy) -> dict[str, Any]:
    """Move um arquivo ou pasta para outro caminho permitido."""
    policy.ensure_enabled()
    origin = policy.resolve_path(source)
    target = policy.resolve_path(destination)
    if not origin.exists():
        raise FileNotFoundError(f"O caminho não existe: {origin.name}")
    if target.exists():
        raise FileExistsError(f"O destino já existe: {target.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(origin), str(target))
    policy.log("files.move", f"{origin} -> {target}")
    return {"action": "move", "path": str(target)}


def rename_path(source: str, name: str, policy: SafetyPolicy) -> dict[str, Any]:
    """Renomeia um arquivo no mesmo diretório."""
    policy.ensure_enabled()
    origin = policy.resolve_path(source)
    new_name = name.strip()
    if not new_name or "/" in new_name or "\\" in new_name or new_name in {".", ".."}:
        raise ValueError("O nome novo não pode conter separadores de diretório.")
    if not origin.exists():
        raise FileNotFoundError(f"O caminho não existe: {origin.name}")
    target = policy.resolve_path(origin.with_name(new_name))
    if target.exists():
        raise FileExistsError(f"O destino já existe: {target.name}")
    origin.rename(target)
    policy.log("files.rename", f"{origin} -> {target}")
    return {"action": "rename", "path": str(target)}


def delete_path(
    path: str, policy: SafetyPolicy, *, confirm: bool = False
) -> dict[str, Any]:
    """Exclui um arquivo ou pasta vazia. Exige confirmação."""
    policy.ensure_enabled()
    policy.ensure_confirmation(confirm)
    target = policy.resolve_path(path)
    if not target.exists():
        raise FileNotFoundError(f"O caminho não existe: {target.name}")
    if target.is_dir():
        if any(target.iterdir()):
            raise OSError("A pasta não está vazia.")
        target.rmdir()
    else:
        target.unlink()
    policy.log("files.delete", str(target), level="WARNING")
    return {"action": "delete", "path": str(target)}


def open_folder(
    path: str,
    policy: SafetyPolicy,
    *,
    opener: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Abre uma pasta no explorador do sistema.

    Raises:
        PathNotAllowed: Pasta fora dos locais permitidos.
        NotADirectoryError: O caminho não é uma pasta.
    """
    policy.ensure_enabled()
    target = policy.resolve_folder(path)
    if not target.is_dir():
        raise NotADirectoryError(f"O caminho não é uma pasta: {target.name}")
    try:
        if opener is not None:
            opener(str(target))
        elif os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            command = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([command, str(target)])
    except OSError as exc:
        raise OSError(f"Não foi possível abrir a pasta: {target.name}") from exc
    policy.log("files.open_folder", str(target))
    return {"action": "open_folder", "path": str(target)}


def list_directory(path: str, policy: SafetyPolicy) -> dict[str, Any]:
    """Lista o conteúdo de uma pasta permitida."""
    policy.ensure_enabled()
    target = policy.resolve_path(path)
    if not target.is_dir():
        raise NotADirectoryError(f"O caminho não é uma pasta: {target.name}")
    entries = [
        {
            "name": item.name,
            "is_dir": item.is_dir(),
            "size": item.stat().st_size if item.is_file() else 0,
        }
        for item in sorted(target.iterdir())
    ]
    return {"path": str(target), "entries": entries}
