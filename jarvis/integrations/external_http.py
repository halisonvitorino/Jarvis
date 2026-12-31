"""Cliente HTTP comum das integrações externas (Fase 7).

Aceita só HTTPS, host exato em lista permitida, sem redirecionamento, sem
credencial na URL, prazo e limite de bytes. Aceita apenas ``GET`` e ``POST`` e
apenas resposta ``application/json``. Falhas viram
``ExternalIntegrationError`` com código estável.
"""

from __future__ import annotations

import json
import socket
from typing import Any, Callable, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

USER_AGENT = "Jarvis/0.1"
ALLOWED_METHODS = frozenset({"GET", "POST"})
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})


class ExternalIntegrationError(RuntimeError):
    """Falha de integração externa com código estável.

    Códigos: ``disabled``, ``not_configured``, ``invalid_request``,
    ``unavailable``, ``unauthorized``, ``rate_limited``, ``invalid_response``
    e ``timeout``.
    """

    def __init__(self, code: str, message: str = "", *, provider: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.provider = provider


class _NoRedirect(HTTPRedirectHandler):
    """Impede o urllib de seguir redirecionamentos sozinho."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        return None


def _default_open(request: Request, timeout: float) -> Any:
    return build_opener(_NoRedirect()).open(request, timeout=timeout)


def _header(headers: Any, name: str) -> str:
    if headers is None:
        return ""
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return ""
    value = getter(name)
    if value is None:
        value = getter(name.lower())
    return str(value) if value is not None else ""


class ExternalHttpClient:
    """Cliente HTTP restrito para integrações externas."""

    def __init__(
        self,
        allowed_hosts: Iterable[str],
        *,
        opener: Callable[..., Any] | None = None,
        user_agent: str = USER_AGENT,
    ) -> None:
        self._allowed_hosts = frozenset(
            str(host).strip().lower() for host in allowed_hosts if str(host).strip()
        )
        self._opener = opener
        self._user_agent = user_agent

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 10.0,
        max_bytes: int = 262144,
        provider: str = "",
    ) -> dict[str, Any] | list[Any]:
        """Executa o pedido e devolve o JSON (``dict`` ou ``list``)."""
        verb = str(method or "").upper()
        if verb not in ALLOWED_METHODS:
            raise ExternalIntegrationError(
                "invalid_request", "Método HTTP não permitido.", provider=provider
            )
        self._validate_url(url, provider)
        request_headers = {"User-Agent": self._user_agent, "Accept": "application/json"}
        if headers:
            request_headers.update({str(key): str(value) for key, value in headers.items()})
        request = Request(url, data=body, headers=request_headers, method=verb)
        limit = max(1, int(max_bytes))
        opener = self._opener or _default_open
        try:
            with opener(request, timeout=float(timeout)) as response:
                status = int(getattr(response, "status", 200) or 200)
                if status in _REDIRECT_CODES:
                    raise ExternalIntegrationError(
                        "invalid_response", "Redirecionamento não permitido.", provider=provider
                    )
                if status < 200 or status >= 300:
                    raise self._status_error(status, provider)
                raw = response.read(limit + 1) or b""
                if len(raw) > limit:
                    raise ExternalIntegrationError(
                        "invalid_response", "Resposta acima do limite de bytes.", provider=provider
                    )
                content_type = _header(getattr(response, "headers", None), "Content-Type")
                media_type = content_type.split(";", 1)[0].strip().lower()
                if media_type != "application/json":
                    raise ExternalIntegrationError(
                        "invalid_response", "Tipo de conteúdo não aceito.", provider=provider
                    )
        except ExternalIntegrationError:
            raise
        except HTTPError as exc:
            if exc.code in _REDIRECT_CODES:
                raise ExternalIntegrationError(
                    "invalid_response", "Redirecionamento não permitido.", provider=provider
                ) from exc
            raise self._status_error(exc.code, provider) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise ExternalIntegrationError(
                "timeout", "Prazo da chamada externa esgotado.", provider=provider
            ) from exc
        except URLError as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise ExternalIntegrationError(
                    "timeout", "Prazo da chamada externa esgotado.", provider=provider
                ) from exc
            raise ExternalIntegrationError(
                "unavailable", "Falha de rede na chamada externa.", provider=provider
            ) from exc
        except OSError as exc:
            raise ExternalIntegrationError(
                "unavailable", "Falha de rede na chamada externa.", provider=provider
            ) from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ExternalIntegrationError(
                "invalid_response", "JSON inválido na resposta externa.", provider=provider
            ) from exc
        if not isinstance(payload, (dict, list)):
            raise ExternalIntegrationError(
                "invalid_response", "JSON externo fora do formato aceito.", provider=provider
            )
        return payload

    def _validate_url(self, url: str, provider: str) -> None:
        try:
            parts = urlsplit(str(url or ""))
            port = parts.port
        except ValueError as exc:
            raise ExternalIntegrationError(
                "invalid_request", "URL externa inválida.", provider=provider
            ) from exc
        if parts.scheme.lower() != "https":
            raise ExternalIntegrationError(
                "invalid_request", "A URL externa deve usar HTTPS.", provider=provider
            )
        if parts.username or parts.password:
            raise ExternalIntegrationError(
                "invalid_request", "A URL externa não pode ter credencial.", provider=provider
            )
        host = (parts.hostname or "").lower()
        if host not in self._allowed_hosts:
            raise ExternalIntegrationError(
                "invalid_request", "Host externo não permitido.", provider=provider
            )
        if port not in (None, 443):
            raise ExternalIntegrationError(
                "invalid_request", "Porta externa não permitida.", provider=provider
            )

    @staticmethod
    def _status_error(status: int, provider: str) -> ExternalIntegrationError:
        if status in (401, 403):
            return ExternalIntegrationError(
                "unauthorized", "Credencial externa recusada.", provider=provider
            )
        if status == 429:
            return ExternalIntegrationError(
                "rate_limited", "O provedor limitou as requisições.", provider=provider
            )
        if status == 408:
            return ExternalIntegrationError(
                "timeout", "Prazo da chamada externa esgotado.", provider=provider
            )
        if 500 <= status < 600:
            return ExternalIntegrationError(
                "unavailable", "O provedor externo falhou.", provider=provider
            )
        return ExternalIntegrationError(
            "invalid_response", "Resposta HTTP externa não aceita.", provider=provider
        )
