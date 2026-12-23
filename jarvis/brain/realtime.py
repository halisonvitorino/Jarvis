"""Data e hora local para o chat.

O relógio é a fonte da verdade para perguntas de tempo. O modelo recebe a
data/hora atuais no prompt de sistema e perguntas diretas são respondidas sem
chamar o provedor.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

_WEEKDAYS = (
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
)

_DATETIME_QUESTION = re.compile(
    r"^(?:(?:por favor)\s+)?(?:"
    r"(?:que|quantas)\s+horas(?:\s+(?:sao|e))?(?:\s+agora)?|"
    r"(?:me\s+)?(?:diga|diz|informe)\s+(?:as\s+)?horas|"
    r"qual\s+(?:e\s+)?a\s+hora(?:\s+atual|\s+agora)?|"
    r"(?:que|qual)\s+dia(?:\s+da\s+semana)?(?:\s+(?:e|e hoje|estamos))?|"
    r"hoje\s+e\s+(?:que\s+)?dia(?:\s+da\s+semana)?|"
    r"qual\s+(?:e\s+)?a\s+data(?:\s+de\s+hoje|\s+atual)?|"
    r"data\s+e\s+hora(?:\s+atuais)?|"
    r"(?:qual\s+(?:e\s+)?a\s+)?data\s+e\s+(?:a\s+)?hora"
    r")$"
)


def _normalize(text: str) -> str:
    """Minúsculas, sem acentos, sem pontuação nas pontas e com espaço simples."""
    decomposed = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip(" .!?")


def _local_now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now().astimezone()


def now_context(now: datetime | None = None) -> str:
    """Data e hora local por extenso, com fuso, para o prompt do sistema."""
    dt = _local_now(now)
    offset = dt.strftime("%z")
    zone = f"UTC{offset[:3]}:{offset[3:]}" if len(offset) == 5 else "horário local"
    return f"{_WEEKDAYS[dt.weekday()]}, {dt:%d/%m/%Y}, {dt:%H:%M} ({zone})"


def datetime_reply(now: datetime | None = None) -> str:
    """Resposta curta e direta para perguntas de hora ou data."""
    dt = _local_now(now)
    return f"Agora são {dt:%H:%M}. Hoje é {_WEEKDAYS[dt.weekday()]}, {dt:%d/%m/%Y}."


def is_datetime_question(text: str) -> bool:
    """True quando a mensagem pergunta só a hora ou a data atuais."""
    normalized = _normalize(text)
    if not normalized:
        return False
    return _DATETIME_QUESTION.match(normalized) is not None
