"""Base de conhecimento curada do JARVIS.

Guarda projetos, documentos, rotinas e conhecimentos aprendidos em um arquivo
JSON unico (``knowledge_base.json``), alem de interpretar os comandos de chat
que gravam e atualizam essa base.

O indice vetorial e derivado: o ``MemoryManager`` grava cada entrada nova no
ChromaDB com origem ``knowledge`` para a busca semantica.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

#: Tipos aceitos na base de conhecimento, na ordem de exibicao do contexto.
KNOWLEDGE_KINDS = ("projeto", "documento", "rotina", "conhecimento")

_KIND_ALIASES = {
    "projeto": "projeto",
    "projetos": "projeto",
    "documento": "documento",
    "documentos": "documento",
    "rotina": "rotina",
    "rotinas": "rotina",
    "conhecimento": "conhecimento",
    "conhecimentos": "conhecimento",
}

#: Teto de entradas guardadas na base de conhecimento.
MAX_KNOWLEDGE_ENTRIES = 500
#: Teto do titulo de uma entrada.
MAX_KNOWLEDGE_TITLE_CHARS = 120
#: Teto do conteudo de uma entrada.
MAX_KNOWLEDGE_CONTENT_CHARS = 2000
#: Teto do texto da base que entra no prompt do sistema.
KNOWLEDGE_CONTEXT_MAX_CHARS = 600
#: Teto do texto de origem (URL ou referencia).
MAX_KNOWLEDGE_SOURCE_CHARS = 500

_REFRESH_COMMAND = re.compile(
    r"^(?:por favor\s+)?(?:atualize|atualizar|atualiza)\s+"
    r"(?:a\s+|o\s+)?(?:base\s+de\s+conhecimento|conhecimento(?:\s+consolidado)?)"
    r"\s*[.!?]?$",
    re.IGNORECASE,
)
_SAVE_COMMAND = re.compile(
    r"^(?:por favor\s+)?(?:lembre|lembrar|guarde|guardar|aprenda|aprender|"
    r"anote|anotar)(?:\s+que)?\s*[:,]?\s+(?P<body>.+?)\s*[.!?]?$",
    re.IGNORECASE,
)
_POSSESSIVE_COMMAND = re.compile(
    r"^(?:meu|minha)\s+(?P<kind>projeto|rotina)\s+"
    r"(?:[ée]|se\s+chama)\s*[:,]?\s*(?P<body>.+?)\s*[.!?]?$",
    re.IGNORECASE,
)
_ARTICLE_COMMAND = re.compile(
    r"^(?:guarde|guardar|salve|salvar|lembre|lembrar|anote|anotar)\s+"
    r"(?:o\s+|a\s+)?(?P<kind>projeto|documento|rotina)\s*[:,]?\s+"
    r"(?P<body>.+?)\s*[.!?]?$",
    re.IGNORECASE,
)
_BODY_KIND = re.compile(
    r"^(?:meu|minha|o\s+meu|a\s+minha|o|a)\s+"
    r"(?P<kind>projeto|documento|rotina)\s+"
    r"(?:[ée]|se\s+chama|chamado|chamada|:|-)\s*(?P<body>.+)$",
    re.IGNORECASE,
)
_DISCOVERY_BODY = re.compile(
    r"^(?:isso|tudo\s+isso|essa\s+pesquisa|esta\s+pesquisa|a\s+pesquisa|"
    r"essa\s+descoberta|esta\s+descoberta|a\s+descoberta)\b",
    re.IGNORECASE,
)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _plain(text: str) -> str:
    """Texto em minusculas, sem acentos e com espacos simples."""
    decomposed = unicodedata.normalize("NFKD", str(text or "").lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip()


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())


def normalize_kind(kind: str) -> str:
    """Converte o nome do tipo para um dos valores de :data:`KNOWLEDGE_KINDS`."""
    key = _plain(kind)
    return _KIND_ALIASES.get(key, "conhecimento")


def is_knowledge_refresh_command(message: str) -> bool:
    """True quando a mensagem pede para atualizar a base de conhecimento."""
    return bool(_REFRESH_COMMAND.match(_clean(message)))


def extract_knowledge_command(message: str) -> dict[str, str] | None:
    """Interpreta um comando de gravar conhecimento, ou ``None``.

    Devolve ``{"kind", "title", "content"}`` quando a mensagem e um comando
    explicito: ``lembre que ...``, ``guarde que ...``, ``aprenda que ...``,
    ``meu projeto e ...``, ``minha rotina e ...``, ``guarde o documento ...``.
    Os comandos de salvar pesquisa web (``salve isso``, ``salve essa
    pesquisa``) ficam de fora.
    """
    text = _clean(message)
    if not text or is_knowledge_refresh_command(text):
        return None

    kind = "conhecimento"
    body = ""
    match = _POSSESSIVE_COMMAND.match(text) or _ARTICLE_COMMAND.match(text)
    if match is not None:
        kind = normalize_kind(match.group("kind"))
        body = match.group("body").strip()
    else:
        match = _SAVE_COMMAND.match(text)
        if match is None:
            return None
        body = match.group("body").strip()
        if _DISCOVERY_BODY.match(body):
            return None
        body_kind = _BODY_KIND.match(body)
        if body_kind is not None:
            kind = normalize_kind(body_kind.group("kind"))
            body = body_kind.group("body").strip()

    if len(body) < 2:
        return None

    title = body
    content = body
    if ":" in body:
        title_part, content_part = body.split(":", 1)
        if title_part.strip() and content_part.strip():
            title = title_part.strip()
            content = content_part.strip()
    title = title[:MAX_KNOWLEDGE_TITLE_CHARS]
    content = content[:MAX_KNOWLEDGE_CONTENT_CHARS]
    if not title:
        title = content[:MAX_KNOWLEDGE_TITLE_CHARS]
    return {"kind": kind, "title": title, "content": content}


class KnowledgeBase:
    """Armazenamento JSON da base de conhecimento curada."""

    def __init__(self, storage_dir: str | Path) -> None:
        self.storage_dir = Path(storage_dir).resolve()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.storage_dir / "knowledge_base.json"
        data = self._load()
        entries = data.get("entries")
        self._entries: list[dict[str, Any]] = (
            [entry for entry in entries if isinstance(entry, dict)]
            if isinstance(entries, list)
            else []
        )
        self._updated_at = str(data.get("updated_at") or "")

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            with self.path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except (json.JSONDecodeError, OSError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self) -> None:
        payload = {"entries": self._entries, "updated_at": self._updated_at}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)

    def add(
        self,
        kind: str,
        title: str,
        content: str,
        *,
        source: str = "",
        saved_at: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Adiciona uma entrada; devolve ``(entrada, criada)``.

        Uma entrada com o mesmo tipo, titulo e conteudo nao e duplicada.
        """
        clean_content = _clean(content)[:MAX_KNOWLEDGE_CONTENT_CHARS]
        if not clean_content:
            raise ValueError("A entrada da base de conhecimento precisa de conteudo.")
        clean_title = (
            _clean(title)[:MAX_KNOWLEDGE_TITLE_CHARS]
            or clean_content[:MAX_KNOWLEDGE_TITLE_CHARS]
        )
        normalized_kind = normalize_kind(kind)
        key = (
            _plain(normalized_kind),
            _plain(clean_title),
            _plain(clean_content),
        )
        for entry in self._entries:
            existing_key = (
                _plain(entry.get("kind", "")),
                _plain(entry.get("title", "")),
                _plain(entry.get("content", "")),
            )
            if existing_key == key:
                self._updated_at = _now()
                self._save()
                return dict(entry), False

        if len(self._entries) >= MAX_KNOWLEDGE_ENTRIES:
            raise ValueError(
                f"A base de conhecimento atingiu o limite de {MAX_KNOWLEDGE_ENTRIES} entradas."
            )
        stamp = saved_at or _now()
        entry = {
            "id": str(uuid4()),
            "kind": normalized_kind,
            "title": clean_title,
            "content": clean_content,
            "source": _clean(source)[:MAX_KNOWLEDGE_SOURCE_CHARS],
            "saved_at": stamp,
            "updated_at": stamp,
        }
        self._entries.append(entry)
        self._updated_at = stamp
        self._save()
        return dict(entry), True

    def list(self, kind: str | None = None) -> list[dict[str, Any]]:
        """Entradas guardadas, filtradas por tipo quando informado."""
        if kind is None:
            return [dict(entry) for entry in self._entries]
        wanted = normalize_kind(kind)
        return [
            dict(entry)
            for entry in self._entries
            if normalize_kind(str(entry.get("kind", ""))) == wanted
        ]

    def remove(self, entry_id: str) -> bool:
        """Remove uma entrada pelo id; devolve ``True`` quando removeu."""
        before = len(self._entries)
        self._entries = [
            entry for entry in self._entries if entry.get("id") != str(entry_id)
        ]
        if len(self._entries) == before:
            return False
        self._updated_at = _now()
        self._save()
        return True

    def clear(self) -> int:
        """Apaga todas as entradas; devolve quantas existiam."""
        removed = len(self._entries)
        self._entries = []
        self._updated_at = _now()
        self._save()
        return removed

    def touch(self) -> None:
        """Atualiza o instante da ultima atualizacao da base."""
        self._updated_at = _now()
        self._save()

    def count_by_kind(self) -> dict[str, int]:
        counts = {kind: 0 for kind in KNOWLEDGE_KINDS}
        for entry in self._entries:
            kind = normalize_kind(str(entry.get("kind", "")))
            counts[kind] = counts.get(kind, 0) + 1
        return counts

    def summary(self) -> dict[str, Any]:
        return {
            "total": len(self._entries),
            "by_kind": self.count_by_kind(),
            "updated_at": self._updated_at,
        }

    def context(self, max_chars: int = KNOWLEDGE_CONTEXT_MAX_CHARS) -> str:
        """Resumo em texto da base para entrar no prompt do sistema.

        Para no teto sem montar o texto inteiro. Quando titulo e conteudo sao
        iguais, mostra o texto uma vez so.
        """
        limit = max(0, int(max_chars))
        if limit == 0:
            return ""
        lines: list[str] = []
        used = 0
        for kind in KNOWLEDGE_KINDS:
            for entry in self._entries:
                if normalize_kind(str(entry.get("kind", ""))) != kind:
                    continue
                title = str(entry.get("title", ""))
                content = str(entry.get("content", ""))
                text = content if _plain(title) == _plain(content) else f"{title} — {content}"
                line = f"{kind}: {text}"
                separator = 1 if lines else 0
                remaining = limit - used - separator
                if remaining <= 0:
                    return "\n".join(lines)
                if len(line) > remaining:
                    lines.append(line[:remaining])
                    return "\n".join(lines)
                lines.append(line)
                used += separator + len(line)
        return "\n".join(lines)
