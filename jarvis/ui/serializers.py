"""Serialização de sessões/mensagens e limpeza de texto para TTS."""

from __future__ import annotations

import re
from typing import Any


def serialize_message(message: Any) -> dict[str, str]:
    return {
        "role": message.role,
        "content": message.content,
        "created_at": message.created_at.isoformat(),
    }


def serialize_session(session: Any) -> dict[str, str]:
    return {
        "session_id": session.id,
        "title": session.title,
        "created_at": session.created_at.isoformat(),
        "updated_at": session.updated_at.isoformat(),
    }


def clean_text_for_tts(text: str) -> str:
    """Remove formatação Markdown e símbolos para uma leitura fluida no TTS."""
    # Remove blocos de código completos (```...```) para o Jarvis não ler código linha por linha
    text = re.sub(
        r"```[\s\(\S\)]*?```",
        "Veja o código na tela.",
        text,
    )
    # Remove crases de código inline (`codigo`) mantendo a palavra
    text = re.sub(r"`([^`]+)`", r"\1", text)
    # Remove links [texto](url) deixando apenas o texto
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    # Remove hashtags de títulos (#, ##, ###)
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
    # Remove negrito, itálico e tachado (*, _, ~)
    text = re.sub(r"[*_~]+", "", text)
    # Remove marcadores de lista no início das linhas (- ou •)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.MULTILINE)
    # Limpa múltiplos espaços ou quebras de linha seguidas
    text = re.sub(r"\n{2,}", ". ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()
