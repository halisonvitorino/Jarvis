"""Coletor de marcos de latência de um turno de voz (Fase 0).

Guarda o instante monotônico do primeiro registro de cada marco. O relatório
devolve os intervalos em milissegundos. Marco ausente é simplesmente omitido:
o relatório nunca quebra por causa de um marco faltante.
"""

from __future__ import annotations

import time
from typing import Callable

#: Ordem preferida dos marcos no relatório.
REPORT_ORDER: tuple[str, ...] = (
    "stt",
    "llm_ttft",
    "llm_total",
    "tts",
    "total",
)


class LatencyTrace:
    """Marcos de tempo de um turno de voz.

    Args:
        clock: Relógio monotônico, injetável nos testes.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.marks: dict[str, float] = {}

    def mark(self, name: str) -> None:
        """Registra o instante do marco. O primeiro registro vence."""
        if name not in self.marks:
            self.marks[name] = self._clock()

    def elapsed_ms(self, start: str, end: str) -> float | None:
        """Intervalo entre dois marcos em ms, ou ``None`` se algum faltar."""
        if start not in self.marks or end not in self.marks:
            return None
        return (self.marks[end] - self.marks[start]) * 1000.0

    def _first_available(self, *names: str) -> float | None:
        for name in names:
            if name in self.marks:
                return self.marks[name]
        return None

    def report(self) -> dict[str, float]:
        """Intervalos em milissegundos para os marcos presentes."""
        intervals: dict[str, float | None] = {}

        start = self._first_available("audio_end_recebido", "turno_inicio")
        stt_end = self.marks.get("stt_fim")
        stt_start = self.marks.get("stt_inicio")
        if stt_start is not None and stt_end is not None:
            intervals["stt"] = (stt_end - stt_start) * 1000.0

        llm_first = self.marks.get("llm_primeiro_delta")
        llm_end = self.marks.get("llm_fim")
        llm_base = stt_end if stt_end is not None else start
        if llm_first is not None and llm_base is not None:
            intervals["llm_ttft"] = (llm_first - llm_base) * 1000.0
        if llm_end is not None and llm_base is not None:
            intervals["llm_total"] = (llm_end - llm_base) * 1000.0

        tts_start = self.marks.get("tts_inicio")
        tts_end = self._first_available("tts_fim", "tts_primeira_frase_fim")
        if tts_start is not None and tts_end is not None:
            intervals["tts"] = (tts_end - tts_start) * 1000.0

        audio_sent = self.marks.get("audio_enviado")
        total_end = audio_sent if audio_sent is not None else max(
            self.marks.values(), default=None
        )
        if start is not None and total_end is not None:
            intervals["total"] = (total_end - start) * 1000.0

        return {
            name: round(value, 1)
            for name in REPORT_ORDER
            if (value := intervals.get(name)) is not None
        }

    def format_line(self) -> str:
        """Linha única de log no formato ``[VOICE-LATENCY] chave=valor``."""
        parts = [
            f"{name}={int(round(value))}ms"
            for name, value in self.report().items()
        ]
        return "[VOICE-LATENCY] " + " ".join(parts)
