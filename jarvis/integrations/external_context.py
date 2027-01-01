"""Pedidos externos no chat e bloco de contexto para o prompt (Fase 7).

Reconhece pedidos explícitos de GitHub e Google Calendar sem depender do
modelo. Monta um bloco limitado com provedor, data da consulta e itens
numerados. Títulos e textos externos são dados não confiáveis.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

PROVIDER_LABELS = {
    "github": "GitHub",
    "google_calendar": "Google Calendar",
}

_PULLS_RE = re.compile(
    r"pull\s+requests?\s+abertas?\s+em\s+([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ExternalRequest:
    """Pedido externo reconhecido no texto do usuário."""

    provider: str
    kind: str
    owner: str = ""
    repo: str = ""
    days: int = 7
    scope: str = "upcoming"


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text or "").lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip()


def detect_external_request(message: str) -> ExternalRequest | None:
    """Reconhece um pedido explícito de integração externa, ou ``None``."""
    text = str(message or "")
    pulls = _PULLS_RE.search(text)
    if pulls is not None:
        return ExternalRequest(
            provider="github",
            kind="pulls",
            owner=pulls.group(1),
            repo=pulls.group(2),
        )
    normalized = _normalize(text)
    if not normalized:
        return None
    if "minhas issues" in normalized or "issues atribuidas a mim" in normalized:
        return ExternalRequest(provider="github", kind="issues")
    if any(
        phrase in normalized
        for phrase in (
            "minha agenda",
            "agenda de hoje",
            "proximos compromissos",
            "o que tenho no calendario",
        )
    ):
        scope = "today" if "hoje" in normalized else "upcoming"
        return ExternalRequest(
            provider="google_calendar", kind="events", days=7, scope=scope
        )
    return None


def disabled_reply(provider: str) -> str:
    """Resposta fixa quando a flag da integração está desligada."""
    label = PROVIDER_LABELS.get(provider, provider)
    return f"A integração com o {label} está desligada."


def not_configured_reply(provider: str) -> str:
    """Resposta fixa quando a integração está ligada, sem credencial."""
    label = PROVIDER_LABELS.get(provider, provider)
    return f"A integração com o {label} não está configurada."


def failure_line(provider: str) -> str:
    """Linha de falha que entra no prompt no lugar do bloco externo."""
    label = PROVIDER_LABELS.get(provider, provider)
    return f"A consulta à integração com o {label} falhou. Não há dados desta consulta."


def _clean(value: object) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _number(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _block(header: list[str], item_lines: list[str], max_chars: int) -> str:
    limit = max(1, int(max_chars))
    lines = list(header)
    if item_lines:
        lines.extend(item_lines)
    else:
        lines.append("Nenhum item encontrado.")
    return "\n".join(lines)[:limit]


def _github_header(consulted_at: str, provider: str) -> list[str]:
    return [
        f"Provedor: {PROVIDER_LABELS[provider]}",
        f"Consulta: {consulted_at}",
    ]


def _format_github_item(index: int, item: dict[str, Any]) -> str:
    parts = [f"{index}. #{_number(item.get('number'))} {_clean(item.get('title'))}"]
    repository = _clean(item.get("repository"))
    if repository:
        parts.append(f"repositório: {repository}")
    state = _clean(item.get("state"))
    if state:
        parts.append(f"estado: {state}")
    updated = _clean(item.get("updated_at"))
    if updated:
        parts.append(f"atualizado: {updated}")
    url = _clean(item.get("url"))
    if url:
        parts.append(url)
    return " — ".join(parts)


def format_github_issues(
    items: Iterable[dict[str, Any]],
    consulted_at: str,
    max_chars: int,
    *,
    truncated: bool = False,
) -> str:
    """Bloco de issues atribuídas, limitado a ``max_chars`` caracteres."""
    lines = [
        _format_github_item(index, item)
        for index, item in enumerate(list(items), start=1)
        if isinstance(item, dict)
    ]
    header = _github_header(consulted_at, "github")
    if truncated:
        header.append(
            "Aviso: a busca atingiu o limite de páginas e pode haver mais issues."
        )
    return _block(header, lines, max_chars)


def format_github_pulls(
    items: Iterable[dict[str, Any]], consulted_at: str, max_chars: int
) -> str:
    """Bloco de pull requests abertas, limitado a ``max_chars`` caracteres."""
    lines = [
        _format_github_item(index, item)
        for index, item in enumerate(list(items), start=1)
        if isinstance(item, dict)
    ]
    return _block(_github_header(consulted_at, "github"), lines, max_chars)


def format_calendar_events(
    items: Iterable[dict[str, Any]],
    consulted_at: str,
    max_chars: int,
    *,
    truncated: bool = False,
) -> str:
    """Bloco de eventos da agenda, limitado a ``max_chars`` caracteres."""
    lines: list[str] = []
    for index, item in enumerate(list(items), start=1):
        if not isinstance(item, dict):
            continue
        title = _clean(item.get("title")) or "(sem título)"
        parts = [f"{index}. {title}"]
        start = _clean(item.get("start"))
        if start:
            parts.append(f"início: {start}")
        end = _clean(item.get("end"))
        if end:
            parts.append(f"fim: {end}")
        location = _clean(item.get("location"))
        if location:
            parts.append(f"local: {location}")
        parts.append("dia inteiro: sim" if item.get("all_day") else "dia inteiro: não")
        link = _clean(item.get("link"))
        if link:
            parts.append(link)
        lines.append(" — ".join(parts))
    header = _github_header(consulted_at, "google_calendar")
    if truncated:
        header.append(
            "Aviso: há mais eventos nesta janela do que o limite exibido."
        )
    return _block(header, lines, max_chars)
