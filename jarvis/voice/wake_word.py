"""Detecção da palavra de ativação (D-005).

O detector não faz detecção acústica própria. Ele recebe janelas de áudio e
pede uma confiança ao provedor configurado. O provedor padrão transcreve a
janela com o STT do projeto e compara o texto com as palavras de ativação.

Por padrão uma janela acima do limiar já aciona (configurável). Quando
mais de uma é exigida, um acerto recente sobrevive a janelas vazias por
alguns segundos em vez de ser zerado na hora. Um cooldown impede
acionamentos repetidos. Nenhuma dependência nova é necessária.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import unicodedata
from collections.abc import Sequence
from typing import Callable, List, Optional, Protocol, runtime_checkable

import numpy as np

from .stt import SpeechToText, STTError
from .utterance import pcm16_to_wav

logger = logging.getLogger(__name__)

#: Janelas acima do limiar para acionar o assistente.
#: Uma só: a sobreposição das janelas já dá a segunda chance, e exigir
#: duas fazia a fala única cair no 1/2 (diagnóstico de 2026-12-24).
REQUIRED_HITS = 1
#: Tempo que um acerto parcial sobrevive a janelas sem a palavra.
HIT_GRACE_SECONDS = 4.0
#: Tempo mínimo entre dois acionamentos, em segundos.
DEFAULT_COOLDOWN_SECONDS = 3.0
#: Janelas pendentes na fila antes de descartar as mais novas.
MAX_PENDING_WINDOWS = 4
#: Taxa de amostragem do provedor de transcrição.
PROVIDER_SAMPLE_RATE = 16000
#: Marca o fim do laço de escuta.
_STOP = object()


def _normalize_text(text: str) -> str:
    """Texto em minúsculas, sem acentos e sem pontuação, com palavras separadas."""
    decomposed = unicodedata.normalize("NFD", text)
    without_marks = "".join(
        char for char in decomposed if unicodedata.category(char) != "Mn"
    ).lower()
    spaced = "".join(
        char if char.isalnum() else " " for char in without_marks
    )
    return " ".join(spaced.split())


def _find_wake_word(text: str, wake_words: Sequence[str]) -> str | None:
    """Devolve a palavra de ativação que aparece como palavra inteira no texto."""
    said = f" {_normalize_text(text)} "
    for wake_word in wake_words:
        word = _normalize_text(wake_word)
        if word and f" {word} " in said:
            return wake_word
    return None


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
        debug: bool = False,
    ) -> None:
        self.stt = stt or SpeechToText()
        self.wake_words = [word.lower() for word in (wake_words or ["jarvis"])]
        self.sample_rate = sample_rate
        self.debug = debug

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
            if self.debug:
                logger.info("[WAKE-DEBUG] janela: falha no STT (%s)", exc)
            return 0.0
        matched = _find_wake_word(text, self.wake_words)
        if self.debug:
            logger.info(
                "[WAKE-DEBUG] janela transcrita: %r | palavra %r: %s",
                text,
                self.wake_words[0],
                "ENCONTRADA" if matched else "não encontrada",
            )
        return 1.0 if matched else 0.0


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
        debug: bool = False,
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
        self.debug = debug
        self.provider = provider or TranscriptWakeWordProvider(
            stt=stt, wake_words=self.wake_words, debug=debug
        )
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self.required_hits = max(1, required_hits)
        self._clock = clock
        self._callback: Optional[Callable[[str], None]] = None
        self._is_listening = False
        self._hits = 0
        self._last_hit_at: float | None = None
        self._last_trigger: float | None = None
        self._assistant_speaking = False
        self._queue: queue.Queue[object] = queue.Queue()
        self._worker: threading.Thread | None = None
        #: Muda a cada ligar/desligar; invalida workers antigos.
        self._generation = 0
        #: Muda ao descartar janelas; invalida detecções em andamento.
        self._reset_token = 0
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
        self._generation += 1
        generation = self._generation
        work_queue: queue.Queue[object] = queue.Queue()
        self._queue = work_queue
        self._worker = threading.Thread(
            target=self._consume,
            args=(work_queue, generation),
            name="jarvis-wake-word",
            daemon=True,
        )
        self._worker.start()
        logger.info("Escuta de wake word iniciada: %s", self.wake_words)

    def stop_listening(self) -> None:
        """Encerra o laço de escuta. O callback não roda depois desta chamada."""
        self._is_listening = False
        self._hits = 0
        # Invalida o worker atual: uma transcrição em andamento não aciona
        # depois de desligar nem interfere numa nova escuta.
        self._generation += 1
        self._queue.put(_STOP)
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=1.0)
        self._worker = None
        logger.debug("Escuta de wake word parada")

    def reset_pending(self) -> None:
        """Descarta janelas enfileiradas e detecções em andamento.

        Usado quando a conexão de pré-escuta termina: uma janela antiga não
        pode acionar a escuta rearmada nem chamar o callback depois do fim.
        """
        self._hits = 0
        self._reset_token += 1
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def submit(self, samples: Sequence[float]) -> None:
        """Entrega uma janela ao laço de escuta."""
        if not self._is_listening:
            return
        # Sem teto, um STT lento acumularia janelas e memória sem limite.
        if self._queue.qsize() < MAX_PENDING_WINDOWS:
            self._queue.put(list(samples))
        elif self.debug:
            logger.info(
                "[WAKE-DEBUG] janela descartada: fila cheia (%d pendentes, "
                "STT não acompanha o ritmo)",
                self._queue.qsize(),
            )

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
        wake_word = _find_wake_word(text, self.wake_words)
        if wake_word is None:
            return False
        logger.info("Wake word no texto: '%s'", wake_word)
        if self._callback is not None:
            self._callback(wake_word)
        return True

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

    def _consume(
        self, work_queue: queue.Queue[object], generation: int
    ) -> None:
        """Laço de segundo plano: consome as janelas da própria geração."""
        while self._is_listening and generation == self._generation:
            try:
                item = work_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if item is _STOP:
                break
            self._process(item, generation=generation)  # type: ignore[arg-type]

    def _is_stale(self, generation: int | None, token: int | None) -> bool:
        """Diz se a janela não vale mais (parou, pausou ou foi descartada)."""
        return (
            not self._is_listening
            or self._assistant_speaking
            or (generation is not None and generation != self._generation)
            or (token is not None and token != self._reset_token)
        )

    def _process(
        self, samples: Sequence[float], generation: int | None = None
    ) -> bool:
        """Aplica limiar, contagem e cooldown a uma janela."""
        if self._is_stale(generation, None):
            return False
        token = self._reset_token
        score = float(self.provider.detect(samples))
        if self._is_stale(generation, token):
            return False
        if score < self.threshold:
            if self._hits and self._last_hit_at is not None:
                age = self._clock() - self._last_hit_at
                if age <= HIT_GRACE_SECONDS:
                    if self.debug:
                        logger.info(
                            "[WAKE-DEBUG] janela sem a palavra; acerto "
                            "%d/%d mantido (%.1f s de %.1f s de tolerância)",
                            self._hits,
                            self.required_hits,
                            age,
                            HIT_GRACE_SECONDS,
                        )
                    return False
                if self.debug:
                    logger.info(
                        "[WAKE-DEBUG] sequência expirada: %d/%d acertos "
                        "zerados após %.1f s",
                        self._hits,
                        self.required_hits,
                        age,
                    )
            self._hits = 0
            self._last_hit_at = None
            return False
        return self._register_hit(
            self.wake_words[0], generation=generation, token=token
        )

    def _register_hit(
        self,
        text: str,
        generation: int | None = None,
        token: int | None = None,
    ) -> bool:
        """Conta uma detecção acima do limiar e aplica o cooldown."""
        if self._is_stale(generation, token):
            return False
        self._hits += 1
        self._last_hit_at = self._clock()
        if self.debug:
            logger.info(
                "[WAKE-DEBUG] acerto %d/%d janelas seguidas",
                self._hits,
                self.required_hits,
            )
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
