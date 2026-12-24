"""Endpoint de fala no servidor com Silero VAD (Fase 3 do plano de latência).

O detector roda sobre os blocos PCM recebidos em ``audio_chunk`` e decide o
fim da fala: probabilidade de fala abaixo do limiar por ``silence_ms``
contínuos, depois de pelo menos ``min_speech_ms`` de fala. O modelo ONNX vem
do pacote ``faster-whisper`` (mesmo usado pelo STT) e roda com o
``onnxruntime`` já instalado; nenhuma dependência nova é obrigatória.

O módulo não toca áudio em disco. Se o modelo ou o ``onnxruntime`` não
estiverem disponíveis, ``SileroUnavailableError`` é levantado e o chamador
mantém o endpoint antigo do navegador (RMS + 800 ms).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np

#: Taxa de amostragem usada pelo Silero VAD.
VAD_SAMPLE_RATE = 16000
#: Tamanho da janela do modelo (32 ms a 16 kHz).
WINDOW_SAMPLES = 512
#: Contexto de amostras da janela anterior (4 ms).
CONTEXT_SAMPLES = 64
#: Duração de uma janela do detector, em milissegundos.
WINDOW_MS = WINDOW_SAMPLES / VAD_SAMPLE_RATE * 1000.0
#: Nome do arquivo do modelo dentro dos assets do faster-whisper.
MODEL_FILENAME = "silero_vad_v6.onnx"


class SileroUnavailableError(RuntimeError):
    """O modelo do Silero VAD ou o ``onnxruntime`` não estão disponíveis."""


@dataclass
class VadStreamState:
    """Estado recorrente do modelo entre janelas de uma mesma fala."""

    h: np.ndarray = field(
        default_factory=lambda: np.zeros((1, 1, 128), dtype=np.float32)
    )
    c: np.ndarray = field(
        default_factory=lambda: np.zeros((1, 1, 128), dtype=np.float32)
    )
    context: np.ndarray = field(
        default_factory=lambda: np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)
    )


class VadEngine(Protocol):
    """Contrato mínimo do motor de probabilidades (permite dublê nos testes)."""

    def new_state(self) -> Any: ...

    def probability(self, window: np.ndarray, state: Any) -> float: ...


class SileroOnnxEngine:
    """Sessão ONNX do Silero compartilhada entre conexões.

    A sessão é carregada uma vez, na primeira probabilidade ou no warm-up. O
    estado recorrente (``h``, ``c`` e contexto) é de cada fala.
    """

    def __init__(self, model_path: str | Path | None = None) -> None:
        self._model_path = Path(model_path) if model_path is not None else None
        self._session: Any | None = None
        self._lock = threading.Lock()

    @staticmethod
    def default_model_path() -> Path | None:
        """Modelo Silero que acompanha o ``faster-whisper`` instalado."""
        try:
            from faster_whisper.utils import get_assets_path
        except Exception:  # noqa: BLE001 - faster-whisper ausente
            return None
        path = Path(get_assets_path()) / MODEL_FILENAME
        return path if path.exists() else None

    def ensure_loaded(self) -> None:
        """Carrega a sessão ONNX. Levanta ``SileroUnavailableError`` se faltar."""
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            path = self._model_path or self.default_model_path()
            if path is None or not path.exists():
                raise SileroUnavailableError(
                    "Modelo Silero VAD não encontrado nos assets do faster-whisper."
                )
            try:
                import onnxruntime
            except ImportError as exc:
                raise SileroUnavailableError(
                    "O pacote onnxruntime não está instalado."
                ) from exc
            options = onnxruntime.SessionOptions()
            options.inter_op_num_threads = 1
            options.intra_op_num_threads = 1
            options.enable_cpu_mem_arena = False
            options.log_severity_level = 4
            try:
                self._session = onnxruntime.InferenceSession(
                    str(path),
                    providers=["CPUExecutionProvider"],
                    sess_options=options,
                )
            except Exception as exc:  # noqa: BLE001 - modelo corrompido/incompatível
                raise SileroUnavailableError(
                    f"Falha ao carregar o modelo Silero VAD ({type(exc).__name__})."
                ) from exc

    def new_state(self) -> VadStreamState:
        return VadStreamState()

    def probability(self, window: np.ndarray, state: VadStreamState) -> float:
        """Probabilidade de fala (0..1) para uma janela de 512 amostras."""
        self.ensure_loaded()
        samples = np.asarray(window, dtype=np.float32).reshape(1, WINDOW_SAMPLES)
        inp = np.concatenate([state.context, samples], axis=1).astype(np.float32)
        with self._lock:
            assert self._session is not None
            output, h, c = self._session.run(
                None, {"input": inp, "h": state.h, "c": state.c}
            )
        state.h = np.asarray(h, dtype=np.float32)
        state.c = np.asarray(c, dtype=np.float32)
        state.context = samples[:, -CONTEXT_SAMPLES:].copy()
        return float(np.asarray(output, dtype=np.float32).reshape(-1)[0])


class EndpointDetector:
    """Regra de fim de fala sobre probabilidades do VAD.

    Dispara uma única vez quando a probabilidade fica abaixo de ``threshold``
    por ``silence_ms`` contínuos depois de acumular ``min_speech_ms`` de fala.
    Pausa curta no meio da frase zera o silêncio e não encerra o comando.
    """

    def __init__(
        self,
        *,
        threshold: float = 0.5,
        silence_ms: float = 600.0,
        min_speech_ms: float = 200.0,
        window_ms: float = WINDOW_MS,
    ) -> None:
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("threshold deve estar entre 0 e 1.")
        if silence_ms <= 0 or min_speech_ms < 0 or window_ms <= 0:
            raise ValueError("silence_ms, min_speech_ms e window_ms inválidos.")
        self.threshold = float(threshold)
        self.silence_ms = float(silence_ms)
        self.min_speech_ms = float(min_speech_ms)
        self.window_ms = float(window_ms)
        self.reset()

    def reset(self) -> None:
        self._speech_ms = 0.0
        self._silence_ms = 0.0
        self._last_probability = 0.0
        self._triggered = False

    @property
    def last_probability(self) -> float:
        return self._last_probability

    @property
    def speech_ms(self) -> float:
        return self._speech_ms

    @property
    def accumulated_silence_ms(self) -> float:
        return self._silence_ms

    @property
    def triggered(self) -> bool:
        return self._triggered

    def push(self, probability: float) -> bool:
        """Recebe a probabilidade da próxima janela; ``True`` encerra a fala."""
        self._last_probability = float(probability)
        if self._triggered:
            return False
        if probability >= self.threshold:
            self._speech_ms += self.window_ms
            self._silence_ms = 0.0
            return False
        if self._speech_ms < self.min_speech_ms:
            # Ruído isolado sem fala suficiente não agenda o endpoint.
            self._silence_ms = 0.0
            return False
        self._silence_ms += self.window_ms
        if self._silence_ms + 1e-6 >= self.silence_ms:
            self._triggered = True
            return True
        return False


def _resample(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    """Reamostragem linear simples (mesma abordagem do STT e da Wake Word)."""
    if source_rate == target_rate or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    duration = samples.size / float(source_rate)
    size = max(1, int(round(duration * target_rate)))
    src = np.linspace(0.0, samples.size - 1, num=samples.size, dtype=np.float64)
    dst = np.linspace(0.0, samples.size - 1, num=size, dtype=np.float64)
    return np.interp(dst, src, samples).astype(np.float32)


class ServerVadEndpoint:
    """Endpoint por fala: junta o motor Silero e o detector de silêncio.

    ``feed_pcm16`` recebe o bloco do ``audio_chunk`` (PCM 16 bits mono) e
    devolve ``True`` quando a fala terminou. O restante de amostras que não
    completa uma janela fica guardado para o bloco seguinte.
    """

    def __init__(
        self,
        engine: VadEngine,
        *,
        threshold: float = 0.5,
        silence_ms: float = 600.0,
        min_speech_ms: float = 200.0,
    ) -> None:
        self._engine = engine
        self.detector = EndpointDetector(
            threshold=threshold,
            silence_ms=silence_ms,
            min_speech_ms=min_speech_ms,
        )
        self._state: Any = engine.new_state()
        self._buffer = np.zeros(0, dtype=np.float32)
        self.ended = False
        self.windows = 0

    def reset(self) -> None:
        self._state = self._engine.new_state()
        self._buffer = np.zeros(0, dtype=np.float32)
        self.detector.reset()
        self.ended = False
        self.windows = 0

    def feed_pcm16(self, pcm: bytes, sample_rate: int = VAD_SAMPLE_RATE) -> bool:
        usable = len(pcm) - (len(pcm) % 2)
        if usable <= 0:
            return False
        samples = np.frombuffer(pcm[:usable], dtype="<i2").astype(np.float32) / 32768.0
        if sample_rate != VAD_SAMPLE_RATE:
            samples = _resample(samples, sample_rate, VAD_SAMPLE_RATE)
        return self.feed_samples(samples)

    def feed_samples(self, samples: np.ndarray) -> bool:
        if self.ended or samples.size == 0:
            return False
        self._buffer = np.concatenate(
            [self._buffer, np.asarray(samples, dtype=np.float32)]
        )
        while self._buffer.size >= WINDOW_SAMPLES:
            window = self._buffer[:WINDOW_SAMPLES]
            self._buffer = self._buffer[WINDOW_SAMPLES:]
            probability = self._engine.probability(window, self._state)
            self.windows += 1
            if self.detector.push(probability):
                self.ended = True
                return True
        return False
