"""Abertura de sites e download de arquivos.

O navegador padrão do sistema abre a URL. O download grava apenas dentro das
pastas permitidas e respeita ``JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES``.
"""

from __future__ import annotations

import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from jarvis.automation.safety import SafetyPolicy

_ALLOWED_SCHEMES = frozenset({"http", "https"})


def _validate_url(url: str) -> str:
    text = url.strip()
    parsed = urlparse(text)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise ValueError("A URL deve usar http ou https e ter um host.")
    if parsed.username or parsed.password:
        raise ValueError("A URL não pode conter credenciais.")
    return text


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


def download_file(
    url: str,
    filename: str,
    policy: SafetyPolicy,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> dict[str, Any]:
    """Baixa um arquivo para uma pasta permitida.

    Raises:
        ValueError: URL inválida, nome inválido ou arquivo acima do limite.
    """
    policy.ensure_enabled()
    target_url = _validate_url(url)
    name = Path(filename).name
    if not name or name in {".", ".."} or name != filename.strip():
        raise ValueError("O nome do arquivo não pode conter diretórios.")
    allowed = policy.allowed_dirs()
    if not allowed:
        raise ValueError("Nenhuma pasta de automação está permitida.")
    destination = policy.resolve_path(allowed[0] / name)
    destination.parent.mkdir(parents=True, exist_ok=True)

    limit = policy.settings.automation_max_download_bytes
    written = 0
    try:
        with opener(target_url, timeout=30) as response:  # type: ignore[attr-defined]
            length = response.headers.get("Content-Length")
            if length is not None and int(length) > limit:
                raise ValueError("O arquivo passa do limite de download.")
            with destination.open("wb") as handle:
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
    return {"action": "download", "url": target_url, "path": str(destination), "bytes": written}
