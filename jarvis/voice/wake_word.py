"""Detecção da palavra de ativação (D-005).

O detector não faz detecção acústica própria. Ele recebe janelas de áudio e
pede uma confiança ao provedor configurado. O provedor padrão transcreve a
janela com o STT do projeto e compara o texto com as palavras de ativação.

A detecção exige duas janelas seguidas acima do limiar. Um cooldown impede
acionamentos repetidos. Nenhuma dependência nova é necessária.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Sequence
from typing import Callable, List, Optional, Protocol, runtime_checkable

import numpy as np

from .stt import SpeechToText, STTError
from .utterance import pcm16_to_wav

logger = logging.getLogger(__name__)

#: Janelas seguidas acima do limiar para acionar o assistente.
REQUIRED_HITS = 2
#: Tempo mínimo entre dois acionamentos, em segundos.
DEFAULT_COOLDOWN_SECONDS = 3.0
#: Janelas pendentes na fila antes de descartar as mais novas.
MAX_PENDING_WINDOWS = 4
#: Taxa de amostragem do provedor de transcrição.
PROVIDER_SAMPLE_RATE = 16000
#: Marca o fim do laço de escuta.
_STOP = object()


class WakeWordError(Exception):
    """Erro específico do módulo de Wake Word."""


@runtime_checkable
class WakeWordProvider(Protocol):
    """Fonte da confiança de ativação para uma janela de áudio."""

    def detect(self, samples: Sequence[float]) -> float:
        """Devolve a confiança de 0 a 1 de que a janela tem a palavra."""
        ...


class TranscriptWakeWordProvider:
    """Provedor padrão: transcreve a janela e compara com as palavras.

    Não exige dependência nova. Usa o mesmo modelo do STT do projeto.
    """

    def __init__(
        self,
        stt: SpeechToText | None = None,
        wake_words: Optional[List[str]] = None,
        sample_rate: int = PROVIDER_SAMPLE_RATE,
    ) -> None:
        self.stt = stt or SpeechToText()
        self.wake_words = [word.lower() for word in (wake_words or ["jarvis"])]
        self.sample_rate = sample_rate

    def detect(self, samples: Sequence[float]) -> float:
        """Devolve 1.0 quando a transcrição tem uma palavra de ativação."""
        array = np.asarray(samples, dtype=np.float32)
        if array.size == 0:
            return 0.0
        pcm = (np.clip(array, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        wav = pcm16_to_wav(pcm, self.sample_rate)
        # O Whisper tende a grafar "Jarvis" como palavra parecida do
        # português ("já vi", "avise"). O prompt com a frase de ativação
        # orienta o modelo a escrever a palavra quando ela é dita.
        prompt = ", ".join(word.capitalize() for word in self.wake_words) + "."
        try:
            text = self.stt.transcribe_from_bytes(
                wav, self.sample_rate, initial_prompt=prompt
            )
        except STTError as exc:
            logger.debug("Falha STT no provedor de wake word: %s", exc)
            return 0.0
        lowered = text.lower().strip()
        return 1.0 if any(word in lowered for word in self.wake_words) else 0.0


class WakeWordDetector:
    """Orquestra janela, limiar, cooldown e escuta contínua."""

    def __init__(
        self,
        wake_words: Optional[List[str]] = None,
        provider: WakeWordProvider | None = None,
        stt: SpeechToText | None = None,
        threshold: float = 0.8,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        required_hits: int = REQUIRED_HITS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Inicializa o detector.

        Args:
            wake_words: Palavras que ativam o assistente.
            provider: Provedor de confiança. Padrão: transcrição.
            stt: STT usado pelo provedor padrão.
            threshold: Limiar de confiança de 0 a 1.
            cooldown_seconds: Tempo mínimo entre dois acionamentos.
            required_hits: Janelas seguidas acima do limiar.
            clock: Relógio monotônico, injetável nos testes.
        """
        self.wake_words = wake_words or ["jarvis"]
        self.provider = provider or TranscriptWakeWordProvider(
            stt=stt, wake_words=self.wake_words
        )
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self.required_hits = max(1, required_hits)
        self._clock = clock
        self._callback: Optional[Callable[[str], None]] = None
        self._is_listening = False
        self._hits = 0
        self._last_trigger: float | None = None
        self._assistant_speaking = False
        self._queue: queue.Queue[object] = queue.Queue()
        self._worker: threading.Thread | None = None
        logger.info("WakeWordDetector inicializado: palavras=%s", self.wake_words)

    @property
    def is_listening(self) -> bool:
        """Informa se o laço de escuta está ativo."""
        return self._is_listening

    def set_callback(self, callback: Callable[[str], None]) -> None:
        """Define a função chamada quando a palavra é detectada."""
        self._callback = callback
        logger.debug("Callback de wake word definido")

    def set_assistant_speaking(self, speaking: bool) -> None:
        """Ignora detecções enquanto o assistente fala."""
        self._assistant_speaking = speaking

    def start_listening(self) -> None:
        """Inicia o laço que consome janelas de áudio.

        Raises:
            WakeWordError: O callback não foi definido.
        """
        if self._callback is None:
            raise WakeWordError(
                "Callback não definido. Use set_callback primeiro."
            )
        if self._is_listening:
            return
        self._is_listening = True
        self._hits = 0
        self._queue = queue.Queue()
        self._worker = threading.Thread(
            target=self._consume, name="jarvis-wake-word", daemon=True
        )
        self._worker.start()
        logger.info("Escuta de wake word iniciada: %s", self.wake_words)

    def stop_listening(self) -> None:
        """Encerra o laço de escuta. O callback não roda depois desta chamada."""
        self._is_listening = False
        self._hits = 0
        self._queue.put(_STOP)
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=1.0)
        self._worker = None
        logger.debug("Escuta de wake word parada")

    def submit(self, samples: Sequence[float]) -> None:
        """Entrega uma janela ao laço de escuta."""
        if not self._is_listening:
            return
        # Sem teto, um STT lento acumularia janelas e memória sem limite.
        if self._queue.qsize() < MAX_PENDING_WINDOWS:
            self._queue.put(list(samples))

    def feed(self, samples: Sequence[float]) -> bool:
        """Processa uma janela agora.

        Returns:
            True quando a palavra acionou o callback nesta janela.
        """
        return self._process(samples)

    def check_wake_word(self, text: str) -> bool:
        """Verifica um texto já transcrito.

        Este caminho é uma consulta de texto, não uma detecção acústica. Ele
        não aplica contagem nem cooldown. Use ``feed`` para janelas de áudio.

        Returns:
            True quando o texto contém uma palavra de ativação.
        """
        if not text or not self._is_listening:
            return False
        lowered = text.lower().strip()
        for wake_word in self.wake_words:
            if wake_word.lower() in lowered:
                logger.info("Wake word no texto: '%s'", wake_word)
                if self._callback is not None:
                    self._callback(wake_word)
                return True
        return False

    def process_audio(self, audio_path: str) -> Optional[str]:
        """Transcreve um arquivo e verifica a palavra.

        Raises:
            WakeWordError: O arquivo não pôde ser processado.
        """
        try:
            stt = getattr(self.provider, "stt", None)
            if not stt:
                raise WakeWordError("Motor STT não disponível para a wake word.")
            text = stt.transcribe(audio_path)
        except STTError as exc:
            logger.error("Falha STT durante a wake word: %s", exc)
            raise WakeWordError(
                f"Falha ao processar áudio para wake word: {exc}"
            ) from exc
        return text if self.check_wake_word(text) else None

    def _consume(self) -> None:
        """Laço de segundo plano: consome as janelas da fila."""
        while self._is_listening:
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if item is _STOP:
                break
            self._process(item)  # type: ignore[arg-type]

    def _process(self, samples: Sequence[float]) -> bool:
        """Aplica limiar, contagem e cooldown a uma janela."""
        if not self._is_listening or self._assistant_speaking:
            return False
        score = float(self.provider.detect(samples))
        if score < self.threshold:
            self._hits = 0
            return False
        return self._register_hit(self.wake_words[0])

    def _register_hit(self, text: str) -> bool:
        """Conta uma detecção acima do limiar e aplica o cooldown."""
        self._hits += 1
        if self._hits < self.required_hits:
            return False
        now = self._clock()
        if (
            self._last_trigger is not None
            and now - self._last_trigger < self.cooldown_seconds
        ):
            self._hits = 0
            return False
        self._last_trigger = now
        self._hits = 0
        logger.info("Wake word detectada: %s", text)
        if self._callback is not None:
            self._callback(text)
        return True
