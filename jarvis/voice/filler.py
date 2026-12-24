"""Frases fixas de espera pré-sintetizadas em memória (Fase 5).

São frases do próprio sistema, nunca fala do usuário. A síntese acontece uma
vez na subida do servidor e os WAVs ficam só na memória do processo.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Sequence

logger = logging.getLogger(__name__)

#: Frases curtas para esconder a espera do primeiro delta do LLM.
DEFAULT_FILLER_PHRASES: tuple[str, ...] = (
    "Hum, deixa eu ver.",
    "Um instante.",
    "Já vejo isso.",
)


class FillerBank:
    """Guarda os WAVs das frases de espera e varia entre eles.

    Args:
        phrases: Frases a sintetizar. Padrão: ``DEFAULT_FILLER_PHRASES``.
    """

    def __init__(self, phrases: Sequence[str] | None = None) -> None:
        self.phrases = tuple(phrases) if phrases is not None else DEFAULT_FILLER_PHRASES
        self._wavs: list[bytes] = []
        self._index = 0
        self._lock = threading.Lock()

    @property
    def count(self) -> int:
        """Quantas frases estão sintetizadas na memória."""
        with self._lock:
            return len(self._wavs)

    def prime(self, tts: Any) -> int:
        """Sintetiza as frases com o TTS informado. Falha numa frase não para."""
        synthesize = getattr(tts, "synthesize_bytes", None)
        if not callable(synthesize):
            return 0
        wavs: list[bytes] = []
        for phrase in self.phrases:
            try:
                wav = synthesize(phrase)
            except Exception as exc:  # noqa: BLE001 - voz é opcional
                logger.warning(
                    "Falha ao pré-sintetizar frase de espera (%s).",
                    type(exc).__name__,
                )
                continue
            if wav:
                wavs.append(wav)
        with self._lock:
            self._wavs = wavs
        return len(wavs)

    def next_wav(self) -> bytes | None:
        """Devolve o próximo WAV em rodízio, ou ``None`` sem frases prontas."""
        with self._lock:
            if not self._wavs:
                return None
            wav = self._wavs[self._index % len(self._wavs)]
            self._index += 1
            return wav
