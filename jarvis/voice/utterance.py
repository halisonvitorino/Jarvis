"""Buffer de uma fala recebida pelo WebSocket (D-001).

O cliente envia ``audio_start``, vários ``audio_chunk`` e ``audio_end``. Este
módulo guarda os bytes, aplica os limites e devolve um WAV pronto para o STT.

O áudio nunca vai para ``data/``: o arquivo temporário existe só durante o
pedido e é apagado no fim.
"""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import wave
from collections.abc import Iterator
from pathlib import Path

from jarvis.ui.ws_protocol import MAX_UTTERANCE_BYTES, MAX_UTTERANCE_SECONDS

#: Formatos aceitos em ``audio_start``.
ALLOWED_AUDIO_FORMATS = frozenset({"wav", "pcm16"})
#: Menor taxa de amostragem aceita.
MIN_SAMPLE_RATE = 8000
#: Maior taxa de amostragem aceita.
MAX_SAMPLE_RATE = 96000


class UtteranceError(ValueError):
    """Fala rejeitada pelo canal de áudio.

    Attributes:
        code: Código estável enviado no evento ``error``.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def pcm16_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    """Envolve PCM 16 bits mono em um contêiner WAV."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm)
    return buffer.getvalue()


def wav_duration_seconds(data: bytes) -> float:
    """Devolve a duração do WAV em segundos. Devolve 0.0 quando não é WAV."""
    try:
        with wave.open(io.BytesIO(data), "rb") as wav_file:
            rate = wav_file.getframerate()
            frames = wav_file.getnframes()
    except (wave.Error, EOFError):
        return 0.0
    if rate <= 0:
        return 0.0
    return frames / float(rate)


class UtteranceBuffer:
    """Monta uma fala a partir dos blocos recebidos no WebSocket."""

    def __init__(
        self,
        max_bytes: int = MAX_UTTERANCE_BYTES,
        max_seconds: float = MAX_UTTERANCE_SECONDS,
    ) -> None:
        self.max_bytes = max_bytes
        self.max_seconds = max_seconds
        self.reset()

    def reset(self) -> None:
        """Descarta a fala atual."""
        self._chunks: list[bytes] = []
        self._total = 0
        self._sample_rate = 0
        self._audio_format = ""
        self._expected_seq: int | None = None
        self._started = False

    @property
    def started(self) -> bool:
        """A fala atual já recebeu ``audio_start``?"""
        return self._started

    @property
    def total_bytes(self) -> int:
        """Total de bytes recebidos na fala atual."""
        return self._total

    def start(self, sample_rate: int, audio_format: str) -> None:
        """Inicia uma fala.

        Raises:
            UtteranceError: ``invalid_state`` quando a fala já começou,
                ``invalid_audio`` quando a taxa ou o formato são inválidos.
        """
        if self._started:
            raise UtteranceError(
                "invalid_state", "A fala atual já recebeu audio_start."
            )
        if not isinstance(sample_rate, int) or not (
            MIN_SAMPLE_RATE <= sample_rate <= MAX_SAMPLE_RATE
        ):
            raise UtteranceError(
                "invalid_audio", "A taxa de amostragem está fora do intervalo."
            )
        if audio_format not in ALLOWED_AUDIO_FORMATS:
            raise UtteranceError(
                "invalid_audio",
                "O formato deve ser 'wav' ou 'pcm16'.",
            )
        self.reset()
        self._sample_rate = sample_rate
        self._audio_format = audio_format
        self._started = True

    def add(self, seq: int, data: bytes) -> None:
        """Acrescenta um bloco de áudio.

        Raises:
            UtteranceError: ``invalid_state`` sem ``audio_start``,
                ``invalid_sequence`` fora de ordem, ``audio_too_large`` acima
                do limite de bytes ou de duração.
        """
        if not self._started:
            raise UtteranceError(
                "invalid_state", "O bloco chegou sem audio_start."
            )
        if not isinstance(seq, int):
            raise UtteranceError("invalid_sequence", "O campo seq deve ser inteiro.")
        if self._expected_seq is None:
            self._expected_seq = seq
        if seq != self._expected_seq:
            raise UtteranceError(
                "invalid_sequence",
                f"Sequência fora de ordem: esperado {self._expected_seq}, "
                f"recebido {seq}.",
            )
        self._expected_seq = seq + 1

        if self._total + len(data) > self.max_bytes:
            raise UtteranceError(
                "audio_too_large",
                f"A fala passou do limite de {self.max_bytes} bytes.",
            )

        self._chunks.append(data)
        self._total += len(data)

        if self._audio_format == "pcm16":
            seconds = self._total / 2 / self._sample_rate
        else:
            seconds = wav_duration_seconds(self.finish_bytes())
        if seconds > self.max_seconds:
            raise UtteranceError(
                "audio_too_large",
                f"A fala passou do limite de {self.max_seconds:.0f} segundos.",
            )

    def finish_bytes(self) -> bytes:
        """Devolve a fala em WAV."""
        raw = b"".join(self._chunks)
        if self._audio_format == "pcm16" and raw:
            return pcm16_to_wav(raw, self._sample_rate)
        return raw

    def finish(self) -> bytes:
        """Devolve a fala em WAV e encerra o estado atual."""
        data = self.finish_bytes()
        self.reset()
        return data


@contextlib.contextmanager
def temporary_audio(data: bytes, directory: str | Path | None = None) -> Iterator[Path]:
    """Grava o áudio em um arquivo temporário e apaga no fim do bloco."""
    handle, path = tempfile.mkstemp(
        prefix="jarvis-utterance-", suffix=".wav", dir=directory
    )
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        yield Path(path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)
