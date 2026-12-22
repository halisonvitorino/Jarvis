"""Limpeza de texto antes da síntese de voz (TTS).

O motor de voz fala o nome de alguns símbolos. Por exemplo, ele fala "barra"
para "/" e "asterisco" para "*". Esta limpeza remove a formatação Markdown e
os símbolos. O texto limpo tem letras, números e pontuação de frase.
"""

from __future__ import annotations

import re

CODE_BLOCK_SPEECH = "Veja o código na tela."

_CODE_BLOCK = re.compile(r"```[\s\S]*?```")
_HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_INLINE_CODE = re.compile(r"`([^`]+)`")
_HEADING = re.compile(r"^#{1,6}\s*", re.MULTILINE)
_TABLE_SEPARATOR = re.compile(r"^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$", re.MULTILINE)
_TABLE_PIPE = re.compile(r"\s*\|\s*")
_HORIZONTAL_RULE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$", re.MULTILINE)
_BLOCKQUOTE = re.compile(r"^\s*>\s?", re.MULTILINE)
_LIST_MARKER = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+", re.MULTILINE)
_ARROW = re.compile(r"\s*(?:-{1,2}>|={1,2}>|[\u2190\u2191\u2192\u2193\u2194])\s*")
_EMPHASIS = re.compile(r"[*_~]+")
_UNDERSCORE = re.compile(r"_")
_SPEECH_SYMBOL = re.compile(r"[^\w\s.,?!:;'\"()%\-]")
_REPEATED_DOTS = re.compile(r"(?:\.\s*){2,}")
_SPACES = re.compile(r"\s+")


def clean_text_for_tts(text: str) -> str:
    """Devolve o texto sem formatação e sem símbolos para o TTS."""
    if not text:
        return ""

    text = _CODE_BLOCK.sub(CODE_BLOCK_SPEECH, text)
    text = _HTML_TAG.sub(" ", text)
    text = _IMAGE.sub(r"\1", text)
    text = _LINK.sub(r"\1", text)
    text = _INLINE_CODE.sub(r"\1", text)
    text = _HEADING.sub("", text)
    text = _TABLE_SEPARATOR.sub(" ", text)
    text = _TABLE_PIPE.sub(" ", text)
    text = _HORIZONTAL_RULE.sub(" ", text)
    text = _BLOCKQUOTE.sub("", text)
    text = _LIST_MARKER.sub("", text)
    text = _ARROW.sub(" ", text)
    text = _EMPHASIS.sub(" ", text)
    text = _UNDERSCORE.sub(" ", text)
    text = _SPEECH_SYMBOL.sub(" ", text)
    text = _REPEATED_DOTS.sub(". ", text)
    text = _SPACES.sub(" ", text)
    return text.strip()
