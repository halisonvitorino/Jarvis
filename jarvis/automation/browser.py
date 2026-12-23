"""Abertura de sites e download de arquivos.

O navegador padrão do sistema abre a URL. O download grava apenas dentro das
pastas permitidas, respeita ``JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES`` e recusa
hosts locais ou privados.
"""

from __future__ import annotations

import logging
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

from jarvis.automation.safety import SafetyPolicy
from jarvis.core.net_safety import (
    ensure_public_host,
    host_addresses as _host_addresses,
    validate_url as _validate_url,
)

logger = logging.getLogger(__name__)

_BAD_NAME = "<>:\"|?*"


def _ensure_public_host(url: str) -> None:
    """Recusa hosts locais, privados ou que não resolvem.

    Raises:
        ValueError: Host local, privado ou sem endereço público.
    """
    ensure_public_host(url, resolver=_host_addresses)


def open_site(
    url: str,
    policy: SafetyPolicy,
    *,
    opener: Callable[[str], bool] = webbrowser.open,
) -> dict[str, Any]:
    """Abre a URL no navegador padrão."""
    policy.ensure_enabled()
    target = _validate_url(url)
    if not opener(target):
        raise OSError("O navegador padrão não abriu a URL.")
    policy.log("browser.open", target)
    return {"action": "open", "url": target}


def _safe_filename(filename: str) -> str:
    """Aceita só um nome simples, sem diretório e sem caractere de controle."""
    name = filename.strip()
    if not name or name in {".", ".."} or name != filename or Path(name).name != name:
        raise ValueError("O nome do arquivo não pode conter diretórios.")
    if any(char in _BAD_NAME or ord(char) < 32 for char in name):
        raise ValueError("O nome do arquivo tem caracteres não aceitos.")
    return name


def download_file(
    url: str,
    filename: str,
    policy: SafetyPolicy,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> dict[str, Any]:
    """Baixa um arquivo para uma pasta permitida.

    Raises:
        ValueError: URL inválida, nome inválido, host local ou arquivo acima
            do limite.
        FileExistsError: Já existe um arquivo com esse nome.
    """
    policy.ensure_enabled()
    target_url = _validate_url(url)
    name = _safe_filename(filename)
    _ensure_public_host(target_url)
    allowed = policy.allowed_dirs()
    if not allowed:
        raise ValueError("Nenhuma pasta de automação está permitida.")
    destination = policy.resolve_path(allowed[0] / name)
    if destination.exists():
        raise FileExistsError(f"O arquivo já existe: {name}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    limit = policy.settings.automation_max_download_bytes
    written = 0
    try:
        with opener(target_url, timeout=30) as response:  # type: ignore[attr-defined]
            length = response.headers.get("Content-Length")
            if length is not None and int(length) > limit:
                raise ValueError("O arquivo passa do limite de download.")
            with destination.open("xb") as handle:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > limit:
                        raise ValueError("O arquivo passa do limite de download.")
                    handle.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise

    policy.log("browser.download", f"{target_url} -> {destination} ({written} bytes)")
    return {
        "action": "download",
        "url": target_url,
        "path": str(destination),
        "bytes": written,
    }
