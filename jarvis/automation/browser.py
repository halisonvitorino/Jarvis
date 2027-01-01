"""Abertura de sites e download de arquivos.

O navegador padrão do sistema abre a URL. O download grava apenas dentro das
pastas permitidas, respeita ``JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES`` e recusa
hosts locais ou privados.

O download nunca deixa o urllib seguir redirecionamentos sozinho: cada salto
é resolvido, validado e conferido como host público antes da próxima
requisição, no mesmo padrão da leitura de páginas da Fase 6.
"""

from __future__ import annotations

import logging
import webbrowser
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse
from urllib.request import (
    HTTPRedirectHandler,
    Request,
    build_opener,
)

from jarvis.automation.safety import SafetyPolicy
from jarvis.core.net_safety import (
    ensure_public_host,
    host_addresses as _host_addresses,
    validate_url as _validate_url,
)

logger = logging.getLogger(__name__)

_BAD_NAME = "<>:\"|?*"
_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
#: Redirecionamentos seguidos no máximo antes de desistir.
MAX_DOWNLOAD_REDIRECTS = 5


class _NoRedirect(HTTPRedirectHandler):
    """Impede o urllib de seguir redirecionamentos sozinho."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        return None


def _default_opener(request: Request, timeout: float) -> Any:
    return build_opener(_NoRedirect()).open(request, timeout=timeout)


def _ensure_public_host(
    url: str, resolver: Callable[[str], set[str]] | None = None
) -> None:
    """Recusa hosts locais, privados ou que não resolvem.

    Raises:
        ValueError: Host local, privado ou sem endereço público.
    """
    ensure_public_host(url, resolver=resolver or _host_addresses)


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


def _header(headers: Any, name: str) -> str:
    """Lê um cabeçalho sem depender do tipo exato do mapa."""
    if headers is None:
        return ""
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return ""
    value = getter(name)
    if value is None:
        value = getter(name.lower())
    return str(value) if value is not None else ""


def _header_value(headers: Any, name: str) -> Any:
    """Devolve o valor bruto do cabeçalho ou ``None`` quando ausente."""
    if headers is None:
        return None
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return None
    value = getter(name)
    if value is None:
        value = getter(name.lower())
    return value


def _close_response(response: Any) -> None:
    """Fecha a resposta ou o ``HTTPError`` sem mascarar o erro original."""
    closer = getattr(response, "close", None)
    if callable(closer):
        try:
            closer()
        except Exception:  # noqa: BLE001 - fechar é melhor esforço
            pass
        return
    exit_ = getattr(response, "__exit__", None)
    if callable(exit_):
        try:
            exit_(None, None, None)
        except Exception:  # noqa: BLE001 - fechar é melhor esforço
            pass


def _redirect_target(
    current: str, headers: Any, resolver: Callable[[str], set[str]]
) -> str:
    """Resolve e valida o ``Location`` antes de qualquer nova requisição."""
    location = _header(headers, "Location").strip()
    if not location:
        raise ValueError("Redirecionamento sem endereço de destino.")
    target = _validate_url(urljoin(current, location))
    if urlparse(current).scheme.lower() == "https" and (
        urlparse(target).scheme.lower() == "http"
    ):
        raise ValueError("Redirecionamento de https para http não é permitido.")
    _ensure_public_host(target, resolver=resolver)
    return target


def download_file(
    url: str,
    filename: str,
    policy: SafetyPolicy,
    *,
    opener: Callable[..., Any] | None = None,
    resolver: Callable[[str], set[str]] | None = None,
) -> dict[str, Any]:
    """Baixa um arquivo para uma pasta permitida.

    O ``opener`` injetável recebe um ``Request`` e ``timeout`` e devolve uma
    resposta ou levanta ``HTTPError``; redirecionamentos aparecem como status
    ``301/302/303/307/308`` e são tratados aqui, nunca seguidos por dentro.

    Raises:
        ValueError: URL, nome, redirect, host ou limite inválidos, ou status
            final fora de 2xx.
        FileExistsError: Já existe um arquivo com esse nome.
    """
    policy.ensure_enabled()
    current_url = _validate_url(url)
    name = _safe_filename(filename)
    resolve = resolver or _host_addresses
    _ensure_public_host(current_url, resolver=resolve)
    allowed = policy.allowed_dirs()
    if not allowed:
        raise ValueError("Nenhuma pasta de automação está permitida.")
    destination = policy.resolve_path(allowed[0] / name)
    if destination.exists():
        raise FileExistsError(f"O arquivo já existe: {name}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    limit = policy.settings.automation_max_download_bytes
    open_handler = opener or _default_opener
    final_url = current_url
    written = 0
    try:
        for _ in range(MAX_DOWNLOAD_REDIRECTS + 1):
            request = Request(
                current_url,
                headers={"User-Agent": _USER_AGENT},
                method="GET",
            )
            try:
                response = open_handler(request, timeout=30)
            except HTTPError as exc:
                try:
                    if exc.code in _REDIRECT_CODES:
                        current_url = _redirect_target(
                            current_url, exc.headers, resolve
                        )
                        continue
                    raise ValueError(
                        f"O servidor respondeu HTTP {exc.code}."
                    ) from exc
                finally:
                    _close_response(exc)
            try:
                status = int(getattr(response, "status", 200) or 200)
                if status in _REDIRECT_CODES:
                    current_url = _redirect_target(
                        current_url, getattr(response, "headers", None), resolve
                    )
                    continue
                if not 200 <= status <= 299:
                    raise ValueError(f"O servidor respondeu HTTP {status}.")
                final_url = current_url
                length_value = _header_value(
                    getattr(response, "headers", None), "Content-Length"
                )
                if length_value is not None:
                    length = str(length_value).strip()
                    if not length.isdigit():
                        raise ValueError("Content-Length inválido.")
                    if int(length) > limit:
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
                break
            finally:
                _close_response(response)
        else:
            raise ValueError("A URL tem redirecionamentos demais.")
    except Exception:
        destination.unlink(missing_ok=True)
        raise

    policy.log(
        "browser.download", f"{final_url} -> {destination} ({written} bytes)"
    )
    return {
        "action": "download",
        "url": final_url,
        "path": str(destination),
        "bytes": written,
    }
