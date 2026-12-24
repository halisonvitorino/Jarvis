"""Transcrição de fala para texto (D-002).

Usa ``faster-whisper`` para transcrever áudio no servidor. O modelo carrega uma
vez, na primeira fala, e fica na memória do processo.

Os pacotes de voz são opcionais. Sem eles, ``load_model`` levanta
``STTUnavailableError`` e a rota responde ``stt_unavailable``.
"""

from __future__ import annotations

import io
import logging
import threading
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Taxa de amostragem que o Whisper espera.
WHISPER_SAMPLE_RATE = 16000


class STTError(Exception):
    """Falha interna do módulo Speech-to-Text."""


class STTUnavailableError(STTError):
    """O pacote de voz não está instalado."""


class STTTimeoutError(STTError):
    """A transcrição passou do prazo configurado."""


def _to_whisper_samples(audio_data: Any, sample_rate: int) -> Any:
    """Converte para mono float32 em 16 kHz.

    Quando a taxa é diferente, aplica interpolação linear. A chamada antiga
    passava o áudio do navegador direto ao modelo, que espera 16 kHz.
    """
    import numpy as np

    samples = np.asarray(audio_data, dtype=np.float32)
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    if sample_rate == WHISPER_SAMPLE_RATE or samples.size == 0:
        return samples

    duration = samples.size / float(sample_rate)
    target_size = max(1, int(round(duration * WHISPER_SAMPLE_RATE)))
    source_positions = np.linspace(
        0.0, samples.size - 1, num=samples.size, dtype=np.float64
    )
    target_positions = np.linspace(
        0.0, samples.size - 1, num=target_size, dtype=np.float64
    )
    return np.interp(target_positions, source_positions, samples).astype(np.float32)


class SpeechToText:
    """Transcreve fala em texto usando faster-whisper (offline)."""

    def __init__(
        self,
        model_size: str = "base",
        language: Optional[str] = None,
        compute_type: str = "int8",
        timeout_seconds: float = 30.0,
        beam_size: int = 5,
        cpu_threads: int = 0,
    ) -> None:
        """Inicializa o motor de STT.

        Args:
            model_size: Tamanho do modelo Whisper (tiny, base, small, medium).
            language: Código do idioma (por exemplo ``pt``). ``None`` ativa a
                detecção automática.
            compute_type: Tipo de computação (``int8`` para CPU).
            timeout_seconds: Prazo por transcrição.
            beam_size: Largura de busca da transcrição (padrão da biblioteca).
            cpu_threads: Threads de CPU. 0 usa o padrão da biblioteca.
        """
        self.model_size = model_size
        self.language = language
        self.compute_type = compute_type
        self.timeout_seconds = timeout_seconds
        self.beam_size = beam_size
        self.cpu_threads = cpu_threads
        self._model = None
        self._is_loaded = False
        self._is_loading = False
        self._load_lock = threading.Lock()
        logger.info(
            "SpeechToText inicializado: modelo=%s, idioma=%s",
            model_size,
            language or "auto",
        )

    @property
    def is_loaded(self) -> bool:
        """O modelo já está na memória?"""
        return self._is_loaded

    @property
    def is_loading(self) -> bool:
        """O modelo está carregando agora?"""
        return self._is_loading

    def load_model(self) -> None:
        """Carrega o modelo Whisper uma vez.

        Raises:
            STTUnavailableError: O pacote ``faster-whisper`` não está instalado.
            STTError: O modelo não carregou.
        """
        with self._load_lock:
            if self._is_loaded:
                logger.debug("Modelo STT já carregado")
                return

            self._is_loading = True
            try:
                from faster_whisper import WhisperModel

                model_kwargs: dict[str, Any] = {
                    "compute_type": self.compute_type,
                }
                if self.cpu_threads > 0:
                    model_kwargs["cpu_threads"] = self.cpu_threads
                self._model = WhisperModel(self.model_size, **model_kwargs)
                self._is_loaded = True
                logger.info("Modelo STT carregado: %s", self.model_size)
            except ImportError as exc:
                logger.error("faster-whisper não instalado: %s", exc)
                raise STTUnavailableError(
                    "O pacote faster-whisper não está instalado."
                ) from exc
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Falha ao carregar o modelo STT: %s", exc)
                raise STTError(f"Não foi possível carregar o modelo STT: {exc}") from exc
            finally:
                self._is_loading = False

    def _read_audio(self, audio_bytes: bytes) -> tuple[Any, int]:
        """Lê o WAV recebido e devolve as amostras e a taxa.

        Raises:
            STTUnavailableError: O pacote ``soundfile`` não está instalado.
            STTError: O áudio não é um WAV válido.
        """
        try:
            import soundfile as sf  # type: ignore
        except ImportError as exc:
            raise STTUnavailableError(
                "O pacote soundfile não está instalado."
            ) from exc

        try:
            audio_data, sample_rate = sf.read(io.BytesIO(audio_bytes))
        except Exception as exc:  # pylint: disable=broad-except
            raise STTError(f"Áudio inválido: {exc}") from exc
        return audio_data, int(sample_rate)

    def transcribe(self, audio_path: str) -> str:
        """Transcreve um arquivo de áudio em texto.

        Raises:
            STTError: O modelo não carregou ou a transcrição falhou.
        """
        if not self._is_loaded:
            self.load_model()

        if self._model is None:
            raise STTError("Modelo STT não carregado")

        try:
            segments, _ = self._model.transcribe(
                audio_path,
                language=self.language,
                vad_filter=True,
                beam_size=self.beam_size,
            )
            text = " ".join(segment.text for segment in segments)
            logger.debug("Transcrição concluída: %s", text[:100] if text else "")
            return text.strip()
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Falha na transcrição STT: %s", exc)
            raise STTError(f"Falha ao transcrever áudio: {exc}") from exc

    def transcribe_from_bytes(
        self,
        audio_bytes: bytes,
        sample_rate: int = WHISPER_SAMPLE_RATE,
        initial_prompt: Optional[str] = None,
    ) -> str:
        """Transcreve áudio em memória.

        Args:
            audio_bytes: Dados de áudio em formato WAV.
            sample_rate: Taxa esperada pelo chamador. A taxa real vem do WAV.
            initial_prompt: Texto de apoio que orienta a transcrição (por
                exemplo a palavra de ativação na wake word).

        Returns:
            Texto transcrito. Devolve texto vazio quando não há fala.

        Raises:
            STTUnavailableError: Um pacote de voz não está instalado.
            STTError: A transcrição falhou.
        """
        if not audio_bytes:
            return ""
        if not self._is_loaded:
            self.load_model()

        if self._model is None:
            raise STTError("Modelo STT não carregado")

        audio_data, real_rate = self._read_audio(audio_bytes)
        if real_rate != sample_rate:
            logger.debug(
                "Taxa de amostragem diferente: esperado %d, recebido %d",
                sample_rate,
                real_rate,
            )

        samples = _to_whisper_samples(audio_data, real_rate)
        try:
            segments, _ = self._model.transcribe(
                samples,
                language=self.language,
                vad_filter=True,
                initial_prompt=initial_prompt,
                beam_size=self.beam_size,
            )
            text = " ".join(segment.text for segment in segments)
            logger.debug(
                "Transcrição de bytes concluída: %s", text[:100] if text else ""
            )
            return text.strip()
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Falha na transcrição de bytes STT: %s", exc)
            raise STTError(f"Falha ao transcrever áudio de bytes: {exc}") from exc
