"""Busca na web para o chat (DuckDuckGo HTML, sem chave de API).

O resultado entra no prompt do sistema como contexto. Falha de rede devolve
lista vazia e fica registrada no log; o turno continua sem derrubar o app.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlencode, urlparse
from urllib.request import Request, urlopen

from jarvis.core.logger import get_logger
from jarvis.core.net_safety import ensure_public_host, validate_url

logger = get_logger(__name__)

#: Endpoint HTML do DuckDuckGo. Não exige chave nem JavaScript.
DEFAULT_SEARCH_URL = "https://lite.duckduckgo.com/lite/"
_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
#: Limite de leitura da página de resultados, em bytes.
_MAX_RESPONSE_BYTES = 1_000_000
#: Tamanho máximo do resumo de cada resultado.
_MAX_SNIPPET_CHARS = 400

#: Comandos explícitos de busca: "pesquise X", "busque X na internet".
_EXPLICIT_SEARCH = re.compile(
    r"^(?:(?:por favor)\s+)?"
    r"(?:pesquise|pesquisar|pesquisa|busque|buscar|busca|procure|procurar)\s+"
    r"(?:na\s+(?:internet|web)\s+)?"
    r"(?:sobre\s+|por\s+)?(.+)$"
)
#: Assuntos que normalmente precisam de dados atuais da internet.
_REALTIME_TERMS = (
    "jogo",
    "jogos",
    "partida",
    "placar",
    "resultado",
    "campeonato",
    "copa",
    "libertadores",
    "brasileirao",
    "noticia",
    "noticias",
    "cotacao",
    "dolar",
    "euro",
    "bitcoin",
    "previsao do tempo",
    "clima",
    "temperatura",
    "quem ganhou",
    "classificacao",
    "proximo jogo",
    "agenda de jogos",
    "em cartaz",
    "lancamento",
    "eleicao",
)


@dataclass(frozen=True, slots=True)
class WebResult:
    """Um resultado da busca: título, endereço, resumo e domínio."""

    title: str
    url: str
    snippet: str
    domain: str = ""

    def __post_init__(self) -> None:
        if not self.domain:
            object.__setattr__(self, "domain", domain_of(self.url))


def domain_of(url: str) -> str:
    """Domínio do endereço, sem ``www.``. Vazio quando não há host."""
    host = (urlparse(str(url or "")).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip(" .!?")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _real_url(href: str) -> str:
    """Converte o link de redirecionamento do DuckDuckGo no endereço real."""
    url = (href or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlparse(url)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    return url


class _ResultParser(HTMLParser):
    """Extrai os blocos ``result__a`` e ``result__snippet`` da página HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._field: str | None = None
        self._title: list[str] = []
        self._snippet: list[str] = []
        self._href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "a" and ({"result__a", "result-link"} & set(classes)):
            self._field = "title"
            self._title = []
            self._href = attributes.get("href") or ""
        elif tag in {"a", "td"} and (
            {"result__snippet", "result-snippet"} & set(classes)
        ):
            self._field = "snippet"
            self._snippet = []

    def handle_data(self, data: str) -> None:
        if self._field == "title":
            self._title.append(data)
        elif self._field == "snippet":
            self._snippet.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._field is None:
            return
        if self._field == "title" and tag != "a":
            return
        if self._field == "snippet" and tag not in {"a", "td"}:
            return
        if self._field == "title":
            self.results.append(
                {
                    "title": _clean("".join(self._title)),
                    "url": _real_url(self._href),
                    "snippet": "",
                }
            )
        elif self._field == "snippet":
            snippet = _clean("".join(self._snippet))
            for item in reversed(self.results):
                if not item["snippet"]:
                    item["snippet"] = snippet
                    break
        self._field = None


def needs_web_search(message: str) -> bool:
    """True quando a mensagem pede busca explícita ou dados atuais."""
    text = _normalize(message)
    if not text:
        return False
    if _EXPLICIT_SEARCH.match(text):
        return True
    if "na internet" in text or "na web" in text or "no google" in text:
        return True
    return any(term in text for term in _REALTIME_TERMS)


def extract_search_query(message: str) -> str:
    """Tira o comando explícito ("pesquise sobre") e mantém o assunto."""
    raw = " ".join(str(message or "").split()).strip(" ?!.")
    match = _EXPLICIT_SEARCH.match(_normalize(message))
    if match is None:
        return raw
    query_words = match.group(1).split()
    if not query_words:
        return raw
    raw_words = raw.split()
    if len(query_words) >= len(raw_words):
        return raw
    return " ".join(raw_words[-len(query_words) :]).strip(" ?!.")


def format_web_context(
    query: str, results: list[WebResult], consulted_at: str
) -> str:
    """Texto dos resultados que entra no prompt do sistema."""
    if not results:
        return (
            f'Nenhum resultado encontrado na busca na web para "{query}" '
            f"em {consulted_at}."
        )
    lines = [
        f'Resultados da busca na web para "{query}" (consultados em {consulted_at}):',
        "Informe o domínio ou a URL de pelo menos uma fonte e cite o número entre colchetes:",
    ]
    for index, item in enumerate(results, start=1):
        lines.append(f"{index}. {item.title}")
        lines.append(f"URL: {item.url}")
        if item.snippet:
            lines.append(f"Resumo: {item.snippet}")
    return "\n".join(lines)


class WebSearch:
    """Cliente simples da busca HTML do DuckDuckGo."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_SEARCH_URL,
        timeout: float = 10.0,
        max_results: int = 5,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self.max_results = max(1, min(int(max_results), 10))
        self._opener = opener

    def search(
        self, query: str, *, max_results: int | None = None
    ) -> list[WebResult]:
        """Busca ``query`` e devolve até ``max_results`` resultados."""
        text = " ".join(str(query or "").split())
        if not text:
            return []
        limit = max(1, min(int(max_results or self.max_results), 10))
        url = validate_url(self.base_url)
        if self._opener is None:
            ensure_public_host(url)
            opener: Callable[..., Any] = urlopen
        else:
            opener = self._opener
        request = Request(
            url,
            data=urlencode({"q": text}).encode("utf-8"),
            headers={
                "User-Agent": _USER_AGENT,
                "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            },
            method="POST",
        )
        try:
            with opener(request, timeout=self.timeout) as response:
                raw = response.read(_MAX_RESPONSE_BYTES)
        except Exception as exc:  # noqa: BLE001 - rede é melhor esforço
            logger.warning("Busca na web falhou (%s).", type(exc).__name__)
            return []
        if isinstance(raw, bytes):
            html = raw.decode("utf-8", errors="replace")
        else:
            html = str(raw)
        parser = _ResultParser()
        try:
            parser.feed(html)
            parser.close()
        except Exception as exc:  # noqa: BLE001 - HTML inesperado
            logger.warning("Leitura da busca na web falhou (%s).", type(exc).__name__)
            return []
        results: list[WebResult] = []
        seen: set[str] = set()
        for item in parser.results:
            title = item["title"]
            link = item["url"]
            if not title or not link.startswith(("http://", "https://")):
                continue
            if link in seen:
                continue
            seen.add(link)
            results.append(
                WebResult(
                    title=title,
                    url=link,
                    snippet=item["snippet"][:_MAX_SNIPPET_CHARS],
                )
            )
            if len(results) >= limit:
                break
        return results
