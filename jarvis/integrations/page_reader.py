"""Leitura de páginas públicas e extração do texto visível (Fase 6).

Toda URL passa por ``validate_url`` e ``ensure_public_host`` no primeiro
pedido e em cada redirecionamento. O leitor aceita só ``http``/``https``,
limita bytes e caracteres, não usa cookies e não grava nada em disco.
"""

from __future__ import annotations

import codecs
import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener

from jarvis.core.logger import get_logger
from jarvis.core.net_safety import ensure_public_host, validate_url

logger = get_logger(__name__)

_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_ALLOWED_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain"})
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
#: Redirecionamentos seguidos no máximo antes de desistir.
MAX_REDIRECTS = 3
#: Página maior que isto é cortada, nunca recusada.
MAX_BYTES = 1_048_576
MAX_CHARS = 6000
TIMEOUT_SECONDS = 8.0

_SKIP_TAGS = frozenset(
    {"script", "style", "noscript", "nav", "footer", "form", "svg", "template"}
)
_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "td",
        "th",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "article",
        "header",
        "blockquote",
        "pre",
        "table",
        "ul",
        "ol",
    }
)
_STOPWORDS = frozenset(
    {
        "para",
        "com",
        "uma",
        "uns",
        "umas",
        "dos",
        "das",
        "que",
        "por",
        "como",
        "qual",
        "quais",
        "quando",
        "onde",
        "quem",
        "sobre",
        "entre",
        "pelo",
        "pela",
        "mais",
        "menos",
        "muito",
        "sem",
        "foi",
        "sao",
        "esta",
        "estao",
        "seu",
        "sua",
        "seus",
        "suas",
        "the",
        "and",
        "for",
        "with",
    }
)
_CHARSET_RE = re.compile(r"charset\s*=\s*[\"']?\s*([\w\-.:]+)", re.IGNORECASE)
_META_CHARSET_RE = re.compile(
    r"<meta\b[^>]*?charset\s*=\s*[\"']?\s*([\w\-.:]+)",
    re.IGNORECASE,
)
_BOMS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


class PageReadError(RuntimeError):
    """A página não pôde ser lida ou não tem texto útil."""


@dataclass(frozen=True, slots=True)
class PageContent:
    """Texto visível de uma página pública."""

    url: str
    title: str
    text: str


class _NoRedirect(HTTPRedirectHandler):
    """Impede o urllib de seguir redirecionamentos sozinho.

    O redirecionamento passa por ``PageReader``, que valida o host em cada
    salto. Sem isto, o urllib poderia ir para um host local.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        return None


class _TextExtractor(HTMLParser):
    """Extrai o título e o texto visível do HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        if name in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if name == "title":
            self._in_title = True
            return
        if name in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name in _SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if name == "title":
            self._in_title = False
            return
        if name in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._skip_depth:
            return
        self._parts.append(data)

    @property
    def title(self) -> str:
        return _clean_line("".join(self._title_parts))

    @property
    def text(self) -> str:
        return _normalize_lines("".join(self._parts))


def _clean_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _normalize_lines(text: str) -> str:
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def extract_text_from_html(html: str) -> tuple[str, str]:
    """Devolve ``(título, texto)`` do HTML, sem script, estilo ou navegação."""
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # noqa: BLE001 - HTML malformado ainda entrega o que leu
        logger.debug("HTML malformado; usando o texto extraído até o erro.")
    return parser.title, parser.text


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _terms(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", _plain(text))
    return {word for word in words if len(word) >= 3 and word not in _STOPWORDS}


def extract_relevant(text: str, query: str, max_chars: int) -> str:
    """Escolhe frases relacionadas com a consulta, na ordem do texto.

    Sem frase relacionada, usa o início do texto. O resultado nunca passa de
    ``max_chars`` caracteres.
    """
    clean = _normalize_lines(text)
    limit = int(max_chars)
    if not clean or limit <= 0:
        return ""
    if len(clean) <= limit:
        return clean

    sentences = [
        part.strip()
        for part in _SENTENCE_SPLIT.split(clean)
        if part.strip()
    ]
    query_terms = _terms(query)
    selected: list[str] = []
    total = 0
    if query_terms:
        for sentence in sentences:
            if not (query_terms & _terms(sentence)):
                continue
            addition = len(sentence) + (1 if selected else 0)
            if total + addition > limit:
                continue
            selected.append(sentence)
            total += addition
    if not selected:
        for sentence in sentences:
            addition = len(sentence) + (1 if selected else 0)
            if total + addition > limit:
                break
            selected.append(sentence)
            total += addition
    result = " ".join(selected).strip() or clean
    return result[:limit]


def _sniff_charset(raw: bytes) -> str:
    """Charset pelo BOM ou pelo ``<meta>`` do começo da página."""
    for bom, name in _BOMS:
        if raw.startswith(bom):
            return name
    head = raw[:4096].decode("latin-1")
    match = _META_CHARSET_RE.search(head)
    return match.group(1) if match else ""


def _decode_body(raw: bytes, content_type: str) -> str:
    """Decodifica o corpo: cabeçalho, BOM/meta, UTF-8 e windows-1252.

    Muitas páginas antigas não declaram charset e usam Latin-1/Windows-1252.
    Nesse caso o UTF-8 falha e a queda para windows-1252 preserva os acentos.
    """
    charset_match = _CHARSET_RE.search(content_type)
    charset = charset_match.group(1) if charset_match else _sniff_charset(raw)
    if charset:
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            logger.debug("Charset desconhecido no cabeçalho ou no meta.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("windows-1252", errors="replace")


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


def _default_opener(request: Request, timeout: float) -> Any:
    return build_opener(_NoRedirect()).open(request, timeout=timeout)


class PageReader:
    """Baixa uma página pública e devolve o texto visível."""

    def __init__(
        self,
        *,
        timeout: float = TIMEOUT_SECONDS,
        max_bytes: int = MAX_BYTES,
        max_chars: int = MAX_CHARS,
        max_redirects: int = MAX_REDIRECTS,
        opener: Callable[..., Any] | None = None,
        resolver: Callable[[str], set[str]] | None = None,
    ) -> None:
        self.timeout = float(timeout)
        self.max_bytes = max(1, int(max_bytes))
        self.max_chars = max(1, int(max_chars))
        self.max_redirects = max(0, int(max_redirects))
        self._opener = opener
        self._resolver = resolver

    def read(self, url: str) -> PageContent:
        """Lê ``url`` e devolve título e texto.

        Raises:
            ValueError: URL inválida, host local/privado ou sem resolução.
            PageReadError: Falha de rede, tipo de conteúdo recusado, excesso
                de redirecionamentos ou página sem texto útil.
        """
        current = validate_url(url)
        self._check_host(current)
        for _ in range(self.max_redirects + 1):
            try:
                with self._open(current) as response:
                    status = int(getattr(response, "status", 200) or 200)
                    headers = getattr(response, "headers", None)
                    if status in _REDIRECT_CODES:
                        current = self._redirect_target(current, headers)
                        self._check_host(current)
                        continue
                    return self._parse_response(current, headers, response)
            except HTTPError as exc:
                if exc.code in _REDIRECT_CODES:
                    current = self._redirect_target(current, exc.headers)
                    self._check_host(current)
                    continue
                raise PageReadError(f"A página respondeu HTTP {exc.code}.") from exc
            except (ValueError, PageReadError):
                raise
            except Exception as exc:  # noqa: BLE001 - rede é melhor esforço
                raise PageReadError(
                    f"Falha ao ler a página ({type(exc).__name__})."
                ) from exc
        raise PageReadError("A página tem redirecionamentos demais.")

    def _open(self, url: str) -> Any:
        request = Request(
            url,
            headers={
                "User-Agent": _USER_AGENT,
                "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
            },
            method="GET",
        )
        opener = self._opener or _default_opener
        return opener(request, timeout=self.timeout)

    def _check_host(self, url: str) -> None:
        ensure_public_host(url, resolver=self._resolver)

    @staticmethod
    def _redirect_target(current: str, headers: Any) -> str:
        location = _header(headers, "Location").strip()
        if not location:
            raise PageReadError("Redirecionamento sem endereço de destino.")
        return validate_url(urljoin(current, location))

    def _parse_response(self, url: str, headers: Any, response: Any) -> PageContent:
        raw: bytes = response.read(self.max_bytes + 1) or b""
        if len(raw) > self.max_bytes:
            raw = raw[: self.max_bytes]
        content_type = _header(headers, "Content-Type")
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type and media_type not in _ALLOWED_CONTENT_TYPES:
            raise PageReadError(f"Tipo de conteúdo não aceito: {media_type}.")
        decoded = _decode_body(raw, content_type)
        if media_type == "text/plain":
            title = ""
            text = _clean_line(decoded)
        else:
            title, text = extract_text_from_html(decoded)
        if not text:
            raise PageReadError("A página não tem texto útil.")
        return PageContent(url=url, title=title, text=text[: self.max_chars])
