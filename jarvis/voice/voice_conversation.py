"""
Voice conversation module for J.A.R.V.I.S.

Integra módulos de voz (STT, TTS, wake word) com o ConversationManager existente.
Permite interacao por voz com o assistente.

Princípios ASD-STE100:
- Código direto e claro, sem ambiguidade
- Integração desacoplada com ConversationManager
- Tratamento de erros explícito com VoiceConversationError
- Logging ativo em todas as operações
- Substituível: pode ser trocado sem alterar o core do sistema
"""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import Future
from typing import Optional

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.voice.stt import SpeechToText, STTError
from jarvis.voice.tts import TextToSpeech, TTSError
from jarvis.voice.wake_word import WakeWordDetector, WakeWordError

logger = logging.getLogger(__name__)

#: Comandos aguardando na fila antes de recusar um comando novo.
DEFAULT_MAX_PENDING_COMMANDS = 5
#: Tempo máximo de espera do worker antigo no stop, em segundos.
_STOP_JOIN_SECONDS = 0.5


class VoiceConversationError(Exception):
    """Erro específico do modulo de conversa por voz."""


class VoiceConversation:
    """Gerencia interacao por voz com o J.A.R.V.I.S."""

    def __init__(
        self,
        conversation_manager: ConversationManager,
        stt: Optional[SpeechToText] = None,
        tts: Optional[TextToSpeech] = None,
        wake_word: Optional[WakeWordDetector] = None,
        auto_wake: bool = False,
        session_id: Optional[str] = None,
        max_pending_commands: int = DEFAULT_MAX_PENDING_COMMANDS,
    ) -> None:
        """
        Inicializa a conversa por voz.

        Args:
            conversation_manager: Instancia do ConversationManager existente.
            stt: Motor de Speech-to-Text.
            tts: Motor de Text-to-Speech.
            wake_word: Detector de palavra-chave.
            auto_wake: Se True, inicia escuta automaticamente.
            session_id: Sessao existente do ConversationManager. Se None,
                uma sessao de voz e criada na primeira interacao.
            max_pending_commands: Limite de comandos aguardando na fila.
        """
        if max_pending_commands < 1:
            raise ValueError("max_pending_commands deve ser pelo menos 1")
        self.conversation_manager = conversation_manager
        self.stt = stt or SpeechToText()
        self.tts = tts or TextToSpeech()
        self.wake_word = wake_word or WakeWordDetector(stt=self.stt)
        self.auto_wake = auto_wake
        self.session_id = session_id
        self.max_pending_commands = max_pending_commands
        self._session_ready = False
        self._is_active = False
        self._pipeline_lock = threading.Lock()
        self._queue_lock = threading.Lock()
        self._commands: queue.Queue[tuple[str, Future[str]]] = queue.Queue(
            maxsize=max_pending_commands
        )
        self._queue_stop = threading.Event()
        self._queue_worker: threading.Thread | None = None
        logger.info("VoiceConversation inicializado: auto_wake=%s", auto_wake)

    def start(self) -> None:
        """Inicia o modo de conversa por voz."""
        try:
            self.stt.load_model()
            self.tts.load_model()
        except (STTError, TTSError) as exc:
            logger.error("Falha ao carregar modelos de voz: %s", exc)
            raise VoiceConversationError(f"Nao foi possível iniciar conversa por voz: {exc}") from exc

        self._is_active = True
        logger.info("Conversa por voz iniciada")

        if self.auto_wake:
            self.wake_word.set_callback(self._on_wake_word)
            self.wake_word.start_listening()

    def stop(self) -> None:
        """Para o modo de conversa por voz.

        Os comandos que ainda esperam na fila sao recusados com
        VoiceConversationError. O comando que ja esta em andamento termina
        antes de o worker sair.
        """
        self._is_active = False
        with self._queue_lock:
            old_worker = self._queue_worker
            self._queue_stop.set()
            self._drain_commands_locked(
                VoiceConversationError(
                    "Conversa por voz parada antes do comando."
                )
            )
            # Um worker novo recebe uma fila propria. O worker antigo sai
            # sozinho, mesmo que ainda esteja terminando o comando atual.
            self._commands = queue.Queue(maxsize=self.max_pending_commands)
            self._queue_stop = threading.Event()
            self._queue_worker = None
        self.wake_word.stop_listening()
        if old_worker is not None and old_worker.is_alive():
            old_worker.join(timeout=_STOP_JOIN_SECONDS)
        logger.info("Conversa por voz parada")

    @property
    def pending_commands(self) -> int:
        """Quantidade de comandos que aguardam na fila (sem contar o atual)."""
        return self._commands.qsize()

    def submit_command(self, audio_path: str) -> Future[str]:
        """Enfileira um comando de voz e devolve o Future com a resposta.

        A fila e FIFO e processa um comando por vez. O comando novo espera o
        comando atual terminar, inclusive a fala TTS.

        Raises:
            VoiceConversationError: A conversa nao esta ativa, o caminho e
                invalido ou a fila esta cheia.
        """
        if not isinstance(audio_path, str) or not audio_path.strip():
            raise VoiceConversationError("Caminho de audio invalido.")
        with self._queue_lock:
            if not self._is_active:
                raise VoiceConversationError(
                    "Conversa por voz nao esta ativa. Use start() primeiro."
                )
            future: Future[str] = Future()
            try:
                self._commands.put_nowait((audio_path, future))
            except queue.Full as exc:
                raise VoiceConversationError(
                    f"A fila de comandos esta cheia ({self.max_pending_commands}). "
                    "Aguarde a resposta atual."
                ) from exc
            self._ensure_worker_locked()
            pending = self._commands.qsize()
        logger.debug("Comando de voz enfileirado: %s (fila=%d)", audio_path, pending)
        return future

    def _ensure_worker_locked(self) -> None:
        """Inicia o worker da fila quando ainda nao ha um ativo."""
        if self._queue_worker is not None and self._queue_worker.is_alive():
            return
        self._queue_worker = threading.Thread(
            target=self._consume_commands,
            args=(self._commands, self._queue_stop),
            name="jarvis-voice-commands",
            daemon=True,
        )
        self._queue_worker.start()

    def _consume_commands(
        self,
        commands: "queue.Queue[tuple[str, Future[str]]]",
        stop_event: threading.Event,
    ) -> None:
        """Laço do worker: processa os comandos da fila em ordem."""
        while not stop_event.is_set():
            try:
                item = commands.get(timeout=0.05)
            except queue.Empty:
                continue
            try:
                audio_path, future = item
                if stop_event.is_set() or not self._is_active:
                    self._fail_future(
                        future,
                        VoiceConversationError(
                            "Conversa por voz parada antes do comando."
                        ),
                    )
                    continue
                try:
                    result = self.process_voice_input(audio_path)
                except Exception as exc:  # noqa: BLE001 - o erro vai para o Future
                    self._fail_future(future, exc)
                else:
                    if not future.done():
                        future.set_result(result)
            finally:
                commands.task_done()

    @staticmethod
    def _fail_future(future: Future[str], error: Exception) -> None:
        if not future.done():
            future.set_exception(error)

    def _drain_commands_locked(self, error: Exception) -> None:
        """Esquece os comandos que esperam na fila e falha os Futures deles."""
        while True:
            try:
                _, future = self._commands.get_nowait()
            except queue.Empty:
                break
            self._fail_future(future, error)
            self._commands.task_done()

    def _resolve_session_id(self) -> str:
        """Devolve o id da sessao de voz, criando-a na primeira interacao."""
        if self._session_ready and self.session_id is not None:
            return self.session_id

        if self.session_id is None:
            session = self.conversation_manager.create_session("Conversa por voz")
            self.session_id = session.id
            logger.info("Sessao de voz criada: %s", self.session_id)
        else:
            try:
                self.conversation_manager.get_session(self.session_id)
            except KeyError as exc:
                raise VoiceConversationError(
                    f"Sessao de voz '{self.session_id}' nao encontrada."
                ) from exc

        self._session_ready = True
        return self.session_id

    def process_voice_input(self, audio_path: str) -> str:
        """
        Processa entrada de voz: transcreve, envia para ConversationManager e sintetiza resposta.

        Args:
            audio_path: Caminho para o arquivo de audio de entrada.

        Returns:
            Resposta sintetizada em texto.

        Raises:
            VoiceConversationError: Se falhar qualquer etapa do processo.
        """
        if not self._is_active:
            raise VoiceConversationError("Conversa por voz nao esta ativa. Use start() primeiro.")

        with self._pipeline_lock:
            session_id = self._resolve_session_id()

            try:
                # 1. Transcrever audio em texto
                user_text = self.stt.transcribe(audio_path)
                logger.debug("Usuario disse: %s", user_text)

                # 2. Enviar para ConversationManager
                result = self.conversation_manager.chat(
                    session_id=session_id,
                    message=user_text,
                )
                assistant_text = result.get("response", "")
                logger.debug("JARVIS respondeu: %s", assistant_text[:100] if assistant_text else "")

                # 3. Sintetizar resposta em fala
                self.tts.synthesize_and_play(assistant_text)

                return assistant_text

            except (STTError, TTSError) as exc:
                logger.error("Falha na conversa por voz: %s", exc)
                raise VoiceConversationError(f"Falha no processamento de voz: {exc}") from exc
            except VoiceConversationError:
                raise
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Falha inesperada na conversa por voz: %s", exc)
                raise VoiceConversationError(f"Falha inesperada: {exc}") from exc

    def _on_wake_word(self, text: str) -> None:
        """Callback executado quando palavra-chave é detectada."""
        logger.info("Wake word ativada. Aguardando comando...")
        # Aqui seria iniciada a captura de audio para o comando
        # Esta implementacao e base; a captura de audio do microfone
        # depende da configuracao de hardware do usuario
