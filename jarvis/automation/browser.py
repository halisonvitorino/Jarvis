"""Abertura de sites e download de arquivos.

O navegador padrão do sistema abre a URL. O download grava apenas dentro das
pastas permitidas, respeita ``JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES`` e recusa
hosts locais ou privados.
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from jarvis.automation.safety import SafetyPolicy

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_LOCAL_HOSTS = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})
_BAD_NAME = "<>:\"|?*"


def _validate_url(url: str) -> str:
    text = url.strip()
    parsed = urlparse(text)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise ValueError("A URL deve usar http ou https e ter um host.")
    if parsed.username or parsed.password:
        raise ValueError("A URL não pode conter credenciais.")
    return text


def _host_addresses(host: str) -> set[str]:
    """Resolve o host. Isolado para os testes não usarem a rede."""
    return {info[4][0] for info in socket.getaddrinfo(host, None)}


def _ensure_public_host(url: str) -> None:
    """Recusa hosts locais, privados ou que não resolvem.

    Raises:
        ValueError: Host local, privado ou sem endereço público.
    """
    host = (urlparse(url).hostname or "").lower()
    if not host or host in _LOCAL_HOSTS:
        raise ValueError("O download não pode usar um endereço local.")
    try:
        addresses = _host_addresses(host)
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"Não foi possível resolver o host: {host}") from exc
    if not addresses:
        raise ValueError(f"O host não tem endereço: {host}")
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address.split("%", 1)[0])
        except ValueError as exc:
            raise ValueError(f"Endereço inválido para o host: {host}") from exc
        if not ip.is_global:
            raise ValueError("O download não pode usar um endereço local ou privado.")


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
