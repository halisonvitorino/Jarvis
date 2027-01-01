"""Cliente somente leitura do GitHub (Fase 7).

Usa o token de ``JARVIS_GITHUB_TOKEN`` no cabeçalho de autorização e lista
issues atribuídas e pull requests abertas. Só devolve a lista fechada de
campos: nenhum token aparece em retorno, rota ou log.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

from jarvis.core.config import Settings
from jarvis.integrations.external_http import ExternalHttpClient, ExternalIntegrationError

PROVIDER = "github"
ALLOWED_HOSTS = frozenset({"api.github.com"})
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_ACCEPT = "application/vnd.github+json"
_API_VERSION = "2022-11-28"
_MAX_ASSIGNED_ISSUE_PAGES = 10


@dataclass(frozen=True, slots=True)
class AssignedIssuesResult:
    """Resultado da listagem de issues atribuídas, com sinal de truncamento."""

    items: list[dict[str, Any]]
    truncated: bool = False


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def _number(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _repository(item: dict[str, Any]) -> str:
    repository = item.get("repository")
    if isinstance(repository, dict):
        name = _text(repository.get("full_name"))
        if name:
            return name
    repository_url = _text(item.get("repository_url"))
    if repository_url:
        path = urlsplit(repository_url).path.strip("/")
        parts = path.split("/")
        if len(parts) >= 3 and parts[0] == "repos":
            return f"{parts[1]}/{parts[2]}"
    return ""


class GitHubClient:
    """Lista issues atribuídas e pull requests abertas, sem escrita."""

    def __init__(self, settings: Settings, *, http: ExternalHttpClient | None = None) -> None:
        self._settings = settings
        self._token = str(getattr(settings, "github_token", "") or "").strip()
        self._api_url = str(
            getattr(settings, "github_api_url", "https://api.github.com") or ""
        ).strip().rstrip("/")
        self._timeout = float(getattr(settings, "external_timeout_seconds", 10.0))
        self._max_items = int(getattr(settings, "external_max_items", 5))
        self._max_bytes = int(
            getattr(settings, "external_max_response_bytes", 262144)
        )
        self._http = http or ExternalHttpClient(ALLOWED_HOSTS)

    @property
    def enabled(self) -> bool:
        return bool(getattr(self._settings, "github_enabled", False))

    @property
    def configured(self) -> bool:
        return bool(self._token)

    def status(self) -> dict[str, bool]:
        """Estado sem expor o token."""
        return {"enabled": self.enabled, "configured": self.configured}

    def list_assigned_issues(self, limit: int | None = None) -> AssignedIssuesResult:
        """Lista issues abertas atribuídas ao usuário, paginando até o limite.

        Pull requests misturadas nas páginas são descartadas. A paginação para
        ao completar o limite, numa página vazia/curta ou no teto de páginas.
        """
        self._ensure_ready()
        count = self._validate_limit(limit)
        items: list[dict[str, Any]] = []
        truncated = False
        for page in range(1, _MAX_ASSIGNED_ISSUE_PAGES + 1):
            payload = self._get(
                "/issues",
                {
                    "filter": "assigned",
                    "state": "open",
                    "per_page": count,
                    "page": page,
                },
            )
            if not isinstance(payload, list):
                raise ExternalIntegrationError(
                    "invalid_response", "Resposta inválida do GitHub.", provider=PROVIDER
                )
            for entry in payload:
                if not isinstance(entry, dict) or "pull_request" in entry:
                    continue
                items.append(
                    {
                        "number": _number(entry.get("number")),
                        "title": _text(entry.get("title")),
                        "repository": _repository(entry),
                        "url": _text(entry.get("html_url")),
                        "state": _text(entry.get("state")),
                        "updated_at": _text(entry.get("updated_at")),
                    }
                )
                if len(items) >= count:
                    break
            if len(items) >= count:
                break
            if len(payload) < count:
                break
            if page == _MAX_ASSIGNED_ISSUE_PAGES:
                truncated = True
        return AssignedIssuesResult(items=items, truncated=truncated)

    def list_open_pull_requests(
        self, owner: str, repo: str, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Lista pull requests abertas de um repositório."""
        self._ensure_ready()
        if not _NAME_RE.match(str(owner or "")) or not _NAME_RE.match(str(repo or "")):
            raise ExternalIntegrationError(
                "invalid_request", "owner ou repo inválido.", provider=PROVIDER
            )
        count = self._validate_limit(limit)
        payload = self._get(
            f"/repos/{owner}/{repo}/pulls", {"state": "open", "per_page": count}
        )
        if not isinstance(payload, list):
            raise ExternalIntegrationError(
                "invalid_response", "Resposta inválida do GitHub.", provider=PROVIDER
            )
        items: list[dict[str, Any]] = []
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            items.append(
                {
                    "number": _number(entry.get("number")),
                    "title": _text(entry.get("title")),
                    "url": _text(entry.get("html_url")),
                    "state": _text(entry.get("state")),
                    "updated_at": _text(entry.get("updated_at")),
                }
            )
            if len(items) >= count:
                break
        return items

    def _ensure_ready(self) -> None:
        if not self.enabled:
            raise ExternalIntegrationError(
                "disabled", "A integração com o GitHub está desligada.", provider=PROVIDER
            )
        if not self.configured:
            raise ExternalIntegrationError(
                "not_configured",
                "A integração com o GitHub não está configurada.",
                provider=PROVIDER,
            )

    def _validate_limit(self, limit: int | None) -> int:
        if limit is None:
            return self._max_items
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ExternalIntegrationError(
                "invalid_request", "limit inválido.", provider=PROVIDER
            )
        if limit < 1 or limit > self._max_items:
            raise ExternalIntegrationError(
                "invalid_request",
                f"limit deve estar entre 1 e {self._max_items}.",
                provider=PROVIDER,
            )
        return limit

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": _ACCEPT,
            "X-GitHub-Api-Version": _API_VERSION,
        }

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any] | list[Any]:
        url = f"{self._api_url}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"
        return self._http.request_json(
            "GET",
            url,
            headers=self._headers(),
            timeout=self._timeout,
            max_bytes=self._max_bytes,
            provider=PROVIDER,
        )
