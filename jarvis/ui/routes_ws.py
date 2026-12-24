"""Endpoints WebSocket da API local — protocolo versionado v1.

A especificação está em ``docs/protocolo-ws.md``. Toda mensagem usa o envelope
``{"v": 1, "type": "...", ...}``; mensagem malformada vira evento ``error`` e a
conexão continua aberta.

O canal de áudio (D-001) recebe ``audio_start``, ``audio_chunk`` e ``audio_end``.
O servidor transcreve a fala no backend (D-002) e executa o turno.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import functools
import math
import queue as std_queue
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import Any, Awaitable, Callable

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionLimitError
from jarvis.core.logger import get_logger
from jarvis.ui.middlewares import is_allowed_ws_origin
from jarvis.ui.voice_analysis import compute_bands, compute_volume, envelope_from_wav
from jarvis.ui.ws_protocol import (
    PROTOCOL_VERSION,
    ProtocolError,
    dumps,
    parse_client_message,
)
from jarvis.voice.latency import LatencyTrace
from jarvis.voice.sentence_splitter import SentenceSplitter
from jarvis.voice.stt import SpeechToText, STTError, STTUnavailableError
from jarvis.voice.utterance import UtteranceBuffer, UtteranceError
from jarvis.voice.vad import ServerVadEndpoint

#: Quadros por segundo do envelope ``audio`` enviado ao orb.
AUDIO_FRAME_SECONDS = 0.03
#: Bandas enviadas em cada quadro ``audio``.
AUDIO_BANDS = 8
#: Taxa das amostras recebidas em /ws/voice (mesma do navegador).
WAKE_SAMPLE_RATE = 16000
#: Janela enviada ao detector de Wake Word: 1,5 s.
WAKE_WINDOW_SAMPLES = int(WAKE_SAMPLE_RATE * 1.5)
#: Avanço entre janelas: 0,75 s (sobreposição para a palavra não ser cortada).
WAKE_STEP_SAMPLES = int(WAKE_SAMPLE_RATE * 0.75)
#: RMS mínimo da janela para enviar ao detector (abaixo disso é silêncio).
DEFAULT_WAKE_MIN_RMS = 0.01

logger = get_logger(__name__)


def build_ws_router(
    conversation_manager: ConversationManager,
    executor: ThreadPoolExecutor,
    stt: SpeechToText | None = None,
    get_tts: Callable[[], Any] | None = None,
    voice_executor: ThreadPoolExecutor | None = None,
    get_wake_word: Callable[[], Any] | None = None,
    wake_min_rms: float = DEFAULT_WAKE_MIN_RMS,
    wake_debug: bool = False,
    voice_latency_log: bool = False,
    tts_streaming: bool = True,
    get_voice_fillers: Callable[[], Any] | None = None,
    voice_filler_delay_ms: int = 900,
    vad_engine: Any | None = None,
    voice_vad_threshold: float = 0.5,
    voice_vad_silence_ms: int = 600,
    voice_vad_min_speech_ms: int = 200,
    voice_vad_debug: bool = False,
) -> APIRouter:
    router = APIRouter()
    tts_provider = get_tts or (lambda: None)
    filler_provider = get_voice_fillers or (lambda: None)
    # STT e TTS usam o pool de voz para não competir com o chat (Q-03).
    voice_worker = voice_executor or executor
    wake_provider = get_wake_word or (lambda: None)
    #: Uma conexão /ws/voice por vez é dona da Wake Word.
    wake_busy = False

    @router.websocket("/ws/voice")
    async def websocket_voice(websocket: WebSocket):
        nonlocal wake_busy
        if not is_allowed_ws_origin(websocket.headers.get("origin")):
            await websocket.close(code=1008)
            return

        await websocket.accept()

        wake = wake_provider()
        owns_wake = False
        if wake is not None and getattr(wake, "is_listening", False):
            if wake_busy:
                await websocket.send_text(dumps("hello", protocol=PROTOCOL_VERSION))
                await websocket.send_text(
                    dumps(
                        "error",
                        code="wake_busy",
                        message="A Wake Word já está em uso em outra aba.",
                    )
                )
                await _close_quietly(websocket)
                return
            wake_busy = True
            owns_wake = True

        await websocket.send_text(dumps("hello", protocol=PROTOCOL_VERSION))

        # O notificador de Wake Word e o laço principal enviam no mesmo socket.
        voice_lock = asyncio.Lock()

        async def send_voice(message_type: str, **payload: Any) -> None:
            async with voice_lock:
                await websocket.send_text(dumps(message_type, **payload))

        wake_events: asyncio.Queue[str] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        notifier: asyncio.Task[None] | None = None
        feeder: _WakeWindowFeeder | None = None
        if wake is not None:
            feeder = _WakeWindowFeeder(
                wake, min_rms=wake_min_rms, debug=wake_debug
            )

        if owns_wake and wake is not None:

            def _on_wake(phrase: str) -> None:
                try:
                    loop.call_soon_threadsafe(wake_events.put_nowait, phrase)
                except RuntimeError:
                    pass

            wake.set_callback(_on_wake)

            async def _send_wake_events() -> None:
                while True:
                    phrase = await wake_events.get()
                    await send_voice("wake", phrase=phrase)

            notifier = asyncio.create_task(_send_wake_events())

        voice_state: dict[str, Any] = {
            "rms": 0.0,
            "bands": [0.0] * 16,
            "speaking": False,
            "thinking": False,
        }

        try:
            while True:
                data = await websocket.receive_text()
                try:
                    message = parse_client_message(data)
                except ProtocolError as exc:
                    await send_voice("error", **exc.as_payload())
                    continue

                if message["type"] == "ping":
                    await send_voice("pong")
                    continue
                if message["type"] != "audio":
                    await send_voice(
                        "error",
                        code="unknown_type",
                        message=f"Tipo não suportado em /ws/voice: "
                        f"{message['type']}",
                    )
                    continue

                samples = np.asarray(message.get("audio") or [], dtype=np.float32)
                if samples.size:
                    voice_state["rms"] = compute_volume(samples)
                    voice_state["bands"] = compute_bands(samples)
                    voice_state["speaking"] = voice_state["rms"] > 0.3
                    if feeder is not None:
                        feeder.feed(samples)

                await send_voice("audio", **voice_state)
                await asyncio.sleep(AUDIO_FRAME_SECONDS)

        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001 - o socket não pode derrubar o servidor
            print(f"WebSocket voice error: {exc}")
        finally:
            if notifier is not None:
                notifier.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await notifier
            if owns_wake and wake is not None:
                # A sessão de pré-escuta terminou: descarta janelas antigas
                # para não acionar de novo quando a escuta rearmar.
                reset_pending = getattr(wake, "reset_pending", None)
                if callable(reset_pending):
                    reset_pending()
                wake.set_callback(_log_wake)
                wake_busy = False
            await _close_quietly(websocket)

    @router.websocket("/ws/chat")
    async def websocket_chat(websocket: WebSocket):
        """Chat por WebSocket com streaming real de resposta e canal de áudio."""
        if not is_allowed_ws_origin(websocket.headers.get("origin")):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        await websocket.send_text(dumps("hello", protocol=PROTOCOL_VERSION))

        # A sessão é resolvida a cada mensagem: trocar de conversa no painel
        # reusa a mesma conexão WebSocket com outro ``session_id``.
        session_id: str | None = None
        utterance = UtteranceBuffer()
        wake = wake_provider()
        vad: ServerVadEndpoint | None = None
        if vad_engine is not None:
            try:
                vad = ServerVadEndpoint(
                    vad_engine,
                    threshold=voice_vad_threshold,
                    silence_ms=voice_vad_silence_ms,
                    min_speech_ms=voice_vad_min_speech_ms,
                )
            except Exception as exc:  # noqa: BLE001 - cai no endpoint do cliente
                logger.warning(
                    "VAD do servidor desativado (%s); mantendo fim por silêncio do cliente.",
                    type(exc).__name__,
                )
        vad_closed = False
        current_rate = 16000

        ws_lock = asyncio.Lock()

        async def send(message_type: str, **payload: Any) -> None:
            """Envia uma mensagem no envelope v1, uma de cada vez."""
            async with ws_lock:
                await websocket.send_text(dumps(message_type, **payload))

        active_turn: asyncio.Task[bool] | None = None
        active_cancel: asyncio.Event | None = None

        async def stop_active_turn() -> None:
            """Interrompe a fala do turno atual e espera ele terminar.

            A interrupção por voz manda ``audio_start`` enquanto o JARVIS
            fala. O turno para de enviar quadros de áudio e não manda
            ``idle``; a captura nova segue com o estado ``listening``.
            """
            nonlocal active_turn, active_cancel
            if active_turn is None:
                return
            if active_cancel is not None:
                active_cancel.set()
            try:
                await active_turn
            except Exception as exc:  # noqa: BLE001 - erro já tratado no turno
                logger.warning(
                    "Falha ao encerrar turno interrompido (%s).",
                    type(exc).__name__,
                )
            active_turn = None
            active_cancel = None

        def start_turn(
            text: str,
            turn_session_id: str | None,
            *,
            thinking_sent: bool = False,
            trace: LatencyTrace | None = None,
            voice_mode: bool = False,
            turn_id: str | None = None,
        ) -> None:
            nonlocal active_turn, active_cancel
            cancel = asyncio.Event()
            active_cancel = cancel
            active_turn = asyncio.create_task(
                _run_turn(
                    send,
                    conversation_manager,
                    executor,
                    tts_provider(),
                    turn_session_id,
                    text,
                    thinking_sent=thinking_sent,
                    wake_word=wake,
                    worker=voice_worker,
                    cancel=cancel,
                    trace=trace,
                    tts_streaming=tts_streaming,
                    voice_mode=voice_mode,
                    fillers=filler_provider(),
                    filler_delay_ms=voice_filler_delay_ms,
                    turn_id=turn_id or uuid.uuid4().hex[:12],
                )
            )

        def current_session(
            message: dict[str, Any],
        ) -> tuple[str | None, dict[str, Any] | None]:
            """Sessão do turno pedido, com o erro estruturado quando falha.

            O ``session_id`` enviado na mensagem manda; o valor guardado serve
            de fallback para mensagens sem ``session_id`` na mesma conexão.
            """
            nonlocal session_id
            requested = message.get("session_id")
            if not requested and session_id is not None:
                return session_id, None
            try:
                session_id = _resolve_session(conversation_manager, requested)
            except KeyError:
                # C-008: sessão inexistente vira erro estruturado e a conexão
                # continua aberta para o cliente tentar outra.
                return None, {
                    "code": "session_not_found",
                    "message": f"Sessão '{requested}' não encontrada.",
                }
            except SessionLimitError as exc:
                # Limite de sessões: erro estruturado, sem derrubar o socket.
                return None, {"code": "session_limit", "message": str(exc)}
            return session_id, None

        async def finish_voice_turn(
            wav_bytes: bytes,
            sample_rate: int,
            message: dict[str, Any],
            trace: LatencyTrace | None,
        ) -> None:
            """Transcreve a fala e abre o turno (caminho comum ao endpoint)."""
            turn_session_id, session_error = current_session(message)
            if session_error is not None:
                await send("error", **session_error)
                return
            text = await _transcribe(
                send,
                stt,
                voice_worker,
                wav_bytes,
                sample_rate,
                trace=trace,
            )
            if text is None:
                await send("state", value="idle")
                return
            transcript_payload: dict[str, Any] = {
                "text": text,
                "client_id": message.get("client_id"),
            }
            if message.get("request_id"):
                transcript_payload["request_id"] = message["request_id"]
            await send("transcript", **transcript_payload)
            if not text:
                await send("state", value="idle")
                await send("audio", rms=0, bands=[])
                return
            await stop_active_turn()
            start_turn(text, turn_session_id, trace=trace, voice_mode=True)

        try:
            while True:
                data = await websocket.receive_text()
                try:
                    message = parse_client_message(data)
                except ProtocolError as exc:
                    await websocket.send_text(dumps("error", **exc.as_payload()))
                    continue

                message_type = message["type"]

                if message_type == "ping":
                    await send("pong")
                    continue

                if message_type == "audio_start":
                    # Interrupção por voz: falar durante a resposta para a
                    # fala atual e abre a captura do comando novo.
                    await stop_active_turn()
                    try:
                        utterance.start(
                            sample_rate=message.get("sample_rate"),
                            audio_format=message.get("format"),
                        )
                    except UtteranceError as exc:
                        await send("error", code=exc.code, message=str(exc))
                        continue
                    rate_value = message.get("sample_rate")
                    current_rate = rate_value if isinstance(rate_value, int) else 16000
                    vad_closed = False
                    if vad is not None:
                        vad.reset()
                    await send("state", value="listening")
                    continue

                if message_type == "audio_chunk":
                    if vad_closed and not utterance.started:
                        # Bloco atrasado depois do endpoint do servidor: o
                        # cliente ainda não processou ``endpoint``.
                        continue
                    try:
                        chunk = _decode_audio(message.get("data"))
                        utterance.add(message.get("seq"), chunk)
                    except UtteranceError as exc:
                        # A fala perdeu a ordem. Descarta o buffer para o
                        # cliente começar outra fala na mesma conexão.
                        utterance.reset()
                        await send("error", code=exc.code, message=str(exc))
                        continue
                    await send("audio", **_chunk_envelope(chunk))
                    if vad is not None and not vad_closed:
                        try:
                            ended = vad.feed_pcm16(chunk, current_rate)
                        except Exception as exc:  # noqa: BLE001 - fallback cliente
                            logger.warning(
                                "VAD do servidor falhou (%s); mantendo fim por silêncio do cliente.",
                                type(exc).__name__,
                            )
                            vad = None
                            ended = False
                        if voice_vad_debug:
                            logger.info(
                                "[VAD-DEBUG] p=%.2f fala=%dms silencio=%dms endpoint=%s",
                                vad.detector.last_probability if vad is not None else 0.0,
                                int(vad.detector.speech_ms) if vad is not None else 0,
                                int(vad.detector.accumulated_silence_ms)
                                if vad is not None
                                else 0,
                                ended,
                            )
                        if ended:
                            wav_bytes = utterance.finish()
                            vad_closed = True
                            trace = LatencyTrace() if voice_latency_log else None
                            if trace is not None:
                                trace.mark("audio_end_recebido")
                            await send("endpoint", reason="vad")
                            await finish_voice_turn(
                                wav_bytes, current_rate, message, trace
                            )
                    continue

                if message_type == "audio_end":
                    if not utterance.started:
                        if vad_closed:
                            vad_closed = False
                            continue
                        await send(
                            "error",
                            code="invalid_state",
                            message="audio_end chegou sem audio_start.",
                        )
                        continue
                    wav_bytes = utterance.finish()
                    vad_closed = False
                    trace = LatencyTrace() if voice_latency_log else None
                    if trace is not None:
                        trace.mark("audio_end_recebido")
                    audio_rate = (
                        utterance_rate(message)
                        if isinstance(message.get("sample_rate"), int)
                        else current_rate
                    )
                    await finish_voice_turn(wav_bytes, audio_rate, message, trace)
                    continue

                if message_type != "user_text":
                    await send(
                        "error",
                        code="unknown_type",
                        message=f"Tipo não suportado em /ws/chat: {message_type}",
                    )
                    continue

                text = (message.get("text") or "").strip()
                if not text:
                    await send(
                        "error",
                        code="invalid_message",
                        message="O texto da mensagem está vazio.",
                    )
                    continue

                session_id, session_error = current_session(message)
                if session_error is not None:
                    await send("error", **session_error)
                    continue

                # Um texto novo também interrompe a fala em andamento.
                await stop_active_turn()
                client_id = message.get("client_id")
                turn_id = uuid.uuid4().hex[:12]
                thinking_payload: dict[str, Any] = {
                    "value": "thinking",
                    "session_id": session_id,
                    "turn_id": turn_id,
                }
                if tts_streaming:
                    thinking_payload["stream_tts"] = True
                await send("state", **thinking_payload)
                transcript_payload = {"text": text, "client_id": client_id}
                if message.get("request_id"):
                    transcript_payload["request_id"] = message["request_id"]
                await send("transcript", **transcript_payload)
                start_turn(
                    text,
                    session_id,
                    thinking_sent=True,
                    turn_id=turn_id,
                    voice_mode=False,
                )

        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001 - o socket não pode derrubar o servidor
            print(f"WebSocket chat error: {exc}")
        finally:
            if active_turn is not None:
                if active_cancel is not None:
                    active_cancel.set()
                active_turn.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await active_turn
            await _close_quietly(websocket)

    return router


class _WakeWindowFeeder:
    """Acumula amostras do microfone em memória e envia janelas ao detector.

    Nada vai para disco: a janela é descartada depois de cada envio. Janelas
    com RMS abaixo do limiar (silêncio) não vão ao detector. Quando a escuta
    está desligada, o buffer fica vazio.
    """

    def __init__(
        self,
        detector: Any,
        min_rms: float = DEFAULT_WAKE_MIN_RMS,
        debug: bool = False,
    ) -> None:
        self._detector = detector
        self._min_rms = min_rms
        self._debug = debug
        self._window_count = 0
        self._buffer = np.zeros(0, dtype=np.float32)

    def feed(self, samples: np.ndarray) -> None:
        if not getattr(self._detector, "is_listening", False):
            self._buffer = np.zeros(0, dtype=np.float32)
            return
        if samples.size:
            self._buffer = np.concatenate(
                [self._buffer, samples.astype(np.float32)]
            )
        while self._buffer.size >= WAKE_WINDOW_SAMPLES:
            window = self._buffer[:WAKE_WINDOW_SAMPLES]
            rms = float(np.sqrt(np.mean(np.square(window))))
            self._window_count += 1
            if rms >= self._min_rms:
                if self._debug:
                    logger.info(
                        "[WAKE-DEBUG] janela #%d (1,5 s): RMS %.4f >= %.4f, "
                        "enviada ao detector",
                        self._window_count,
                        rms,
                        self._min_rms,
                    )
                self._detector.submit(window.tolist())
            elif self._debug:
                logger.info(
                    "[WAKE-DEBUG] janela #%d (1,5 s): RMS %.4f < %.4f, "
                    "descartada como silêncio",
                    self._window_count,
                    rms,
                    self._min_rms,
                )
            self._buffer = self._buffer[WAKE_STEP_SAMPLES:]


def _log_wake(phrase: str) -> None:
    """Callback padrão do detector quando nenhuma tela está conectada."""
    logger.debug("Wake word detectada sem tela conectada: %s", phrase)


def _resolve_session(
    conversation_manager: ConversationManager, requested: Any
) -> str:
    """Valida a sessão pedida pelo cliente ou cria uma nova.

    Raises:
        KeyError: Quando o ``session_id`` enviado não existe (C-008).
    """
    if requested:
        session_id = str(requested)
        conversation_manager.get_session(session_id)
        return session_id
    return conversation_manager.create_session("Nova conversa").id


def _decode_audio(data: Any) -> bytes:
    """Decodifica o campo ``data`` de ``audio_chunk`` (base64).

    Raises:
        UtteranceError: ``invalid_audio`` quando o base64 ou o tipo é inválido.
    """
    if not isinstance(data, str) or not data:
        raise UtteranceError("invalid_audio", "O campo data deve ser base64.")
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UtteranceError("invalid_audio", "O campo data não é base64.") from exc


def _chunk_envelope(chunk: bytes) -> dict[str, Any]:
    """RMS e bandas reais do bloco recebido (D-008).

    Os valores vêm do microfone. Sem amostras, o quadro fica em repouso.
    """
    if len(chunk) < 2:
        return {"rms": 0.0, "bands": []}
    samples = (
        np.frombuffer(chunk[: len(chunk) - (len(chunk) % 2)], dtype="<i2").astype(
            np.float32
        )
        / 32768.0
    )
    return {
        "rms": compute_volume(samples),
        "bands": compute_bands(samples, n_bands=AUDIO_BANDS, fft_size=64),
    }


def utterance_rate(message: dict[str, Any]) -> int:
    """Taxa de amostragem informada em ``audio_end``."""
    rate = message.get("sample_rate")
    return rate if isinstance(rate, int) else 16000


SendMessage = Callable[..., Awaitable[None]]


async def _transcribe(
    send: SendMessage,
    stt: SpeechToText | None,
    executor: ThreadPoolExecutor,
    wav_bytes: bytes,
    sample_rate: int,
    *,
    trace: LatencyTrace | None = None,
) -> str | None:
    """Transcreve a fala no backend, fora do event loop (D-002).

    Returns:
        Texto transcrito ou ``None`` quando houve erro. O erro já foi enviado.
    """
    if stt is None:
        await send(
            "error",
            code="stt_unavailable",
            message="A transcrição no servidor não está disponível. "
            "Use o campo de texto.",
        )
        return None
    if getattr(stt, "is_loading", False):
        await send(
            "error",
            code="stt_loading",
            message="O modelo de fala está carregando. Tente de novo.",
        )
        return None

    loop = asyncio.get_running_loop()
    timeout = float(getattr(stt, "timeout_seconds", 30.0))
    if trace is not None:
        trace.mark("stt_inicio")
    try:
        text = await asyncio.wait_for(
            loop.run_in_executor(
                executor,
                functools.partial(stt.transcribe_from_bytes, wav_bytes, sample_rate),
            ),
            timeout=timeout,
        )
    except TimeoutError:
        await send(
            "error",
            code="stt_timeout",
            message="A transcrição passou do prazo. Tente de novo.",
        )
        return None
    except STTUnavailableError:
        await send(
            "error",
            code="stt_unavailable",
            message="O pacote de fala não está instalado no servidor.",
        )
        return None
    except STTError as exc:
        await send("error", code="stt_error", message=f"Falha na transcrição: {exc}")
        return None
    finally:
        if trace is not None:
            trace.mark("stt_fim")
    return text


async def _run_turn(
    send: SendMessage,
    conversation_manager: ConversationManager,
    executor: ThreadPoolExecutor,
    tts: Any,
    session_id: str | None,
    text: str,
    *,
    thinking_sent: bool = False,
    wake_word: Any = None,
    worker: ThreadPoolExecutor | None = None,
    cancel: asyncio.Event | None = None,
    trace: LatencyTrace | None = None,
    tts_streaming: bool = False,
    voice_mode: bool = False,
    fillers: Any = None,
    filler_delay_ms: int = 900,
    turn_id: str | None = None,
) -> bool:
    """Executa o turno e envia a sequência de estados.

    Com ``tts_streaming``, cada frase completa do stream entra numa fila e é
    sintetizada e enviada enquanto o LLM ainda gera o resto. Sem a flag, o
    caminho antigo (síntese da resposta inteira) é mantido inteiro.

    Returns:
        ``True`` quando o turno terminou. ``False`` quando a interrupção por
        voz cortou a resposta antes do estado ``idle``.
    """
    if session_id is None:
        await send("state", value="idle")
        return True

    if not thinking_sent:
        thinking_payload: dict[str, Any] = {
            "value": "thinking",
            "session_id": session_id,
        }
        if turn_id:
            thinking_payload["turn_id"] = turn_id
        if tts_streaming:
            thinking_payload["stream_tts"] = True
        await send("state", **thinking_payload)

    pipeline: _StreamingSpeech | None = None
    if (
        tts_streaming
        and tts is not None
        and callable(getattr(tts, "synthesize_bytes", None))
    ):
        pipeline = _StreamingSpeech(
            send,
            tts,
            worker or executor,
            turn_id=turn_id or "",
            wake_word=wake_word,
            cancel=cancel,
            trace=trace,
        )
    first_delta = asyncio.Event()
    filler_task: asyncio.Task[None] | None = None
    if pipeline is not None:
        pipeline.start()
        if fillers is not None:
            filler_task = asyncio.create_task(
                _play_filler_after(
                    pipeline,
                    fillers,
                    first_delta,
                    filler_delay_ms,
                    cancel,
                )
            )

    try:
        try:
            result = await _relay_stream(
                send,
                conversation_manager,
                executor,
                session_id,
                text,
                trace=trace,
                on_sentence=pipeline.submit if pipeline is not None else None,
                on_first_delta=first_delta.set if pipeline is not None else None,
                cancel=cancel,
                voice_mode=voice_mode,
            )
        except Exception as exc:  # noqa: BLE001 - reportado ao cliente
            # N4/D-04: o cliente recebe mensagem estável; o detalhe fica no log.
            logger.warning("Falha no turno WebSocket (%s).", type(exc).__name__)
            if pipeline is not None:
                await pipeline.abort()
            await send(
                "error",
                code="provider_unavailable",
                message="O provedor de IA está indisponível. Tente de novo.",
            )
            await send("state", value="idle", **_turn_ref(turn_id))
            return True

        if filler_task is not None:
            filler_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await filler_task

        if cancel is not None and cancel.is_set():
            if pipeline is not None:
                await pipeline.abort()
            return False

        response_text = result.get("response", "") if result else ""
        turn_ref = _turn_ref(turn_id)

        if pipeline is not None:
            pipeline.finish()
            await send("caption", text=response_text, final=True)
            await pipeline.wait()
            if cancel is not None and cancel.is_set():
                await pipeline.abort()
                return False
            if not pipeline.started_speaking:
                await send("state", value="speaking", **turn_ref)
            await send("state", value="idle", **turn_ref)
            await send("audio", rms=0, bands=[])
            return True

        # Caminho antigo (JARVIS_TTS_STREAMING=false): mantém o comportamento.
        await send("caption", text=response_text, final=True)
        await send("state", value="speaking", **turn_ref)

        completed = await _emit_speech_audio(
            send,
            worker or executor,
            tts,
            response_text,
            wake_word=wake_word,
            cancel=cancel,
            trace=trace,
        )
        if not completed:
            return False

        await send("state", value="idle", **turn_ref)
        await send("audio", rms=0, bands=[])
        return True
    finally:
        if trace is not None:
            logger.info(trace.format_line())


def _turn_ref(turn_id: str | None) -> dict[str, Any]:
    """Campo opcional ``turn_id`` para correlacionar o turno no cliente."""
    return {"turn_id": turn_id} if turn_id else {}


class _StreamingSpeech:
    """Sintetiza frases em ordem numa thread e envia ``speech_audio`` + envelope.

    A síntese roda fora do event loop; o envio de cada frase (``speech_audio``
    com o WAV em base64 e os quadros ``audio`` do avatar) é feito pelo mesmo
    laço assíncrono, na ordem das frases. O envelope vem do mesmo WAV que o
    cliente toca: nenhuma síntese é repetida.
    """

    def __init__(
        self,
        send: SendMessage,
        tts: Any,
        executor: ThreadPoolExecutor,
        *,
        turn_id: str,
        wake_word: Any = None,
        cancel: asyncio.Event | None = None,
        trace: LatencyTrace | None = None,
    ) -> None:
        self._send = send
        self._tts = tts
        self._executor = executor
        self._turn_id = turn_id
        self._wake_word = wake_word
        self._cancel = cancel
        self._trace = trace
        self._loop = asyncio.get_running_loop()
        self._sentences: std_queue.Queue[str | None] = std_queue.Queue()
        self._results: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._stop = threading.Event()
        self._lock = asyncio.Lock()
        self._seq = 0
        self._speaking = False
        self._sent_audio = False
        self._worker: threading.Thread | None = None
        self._sender: asyncio.Task[None] | None = None

    @property
    def started_speaking(self) -> bool:
        """Algum áudio já foi enviado ao cliente neste turno?"""
        return self._sent_audio

    def start(self) -> None:
        self._worker = threading.Thread(
            target=self._work, name="jarvis-tts-stream", daemon=True
        )
        self._worker.start()
        self._sender = asyncio.create_task(self._send_loop())

    def submit(self, sentence: str) -> None:
        """Enfileira uma frase completa para síntese."""
        if sentence and not self._stop.is_set():
            self._sentences.put(sentence)

    def finish(self) -> None:
        """Avisa o worker de que não há mais frases."""
        self._sentences.put(None)

    def _cancelled(self) -> bool:
        return self._stop.is_set() or (
            self._cancel is not None and self._cancel.is_set()
        )

    def _work(self) -> None:
        try:
            while True:
                sentence = self._sentences.get()
                if sentence is None:
                    break
                if self._cancelled():
                    continue
                if self._trace is not None:
                    self._trace.mark("tts_inicio")
                try:
                    wav = self._tts.synthesize_bytes(sentence)
                except Exception as exc:  # noqa: BLE001 - voz é opcional
                    logger.warning(
                        "Falha no TTS da frase (%s).", type(exc).__name__
                    )
                    continue
                if self._trace is not None:
                    self._trace.mark("tts_fim")
                    self._trace.mark("tts_primeira_frase_fim")
                self._loop.call_soon_threadsafe(self._results.put_nowait, wav)
        finally:
            self._loop.call_soon_threadsafe(self._results.put_nowait, None)

    async def _send_loop(self) -> None:
        try:
            while True:
                wav = await self._results.get()
                if wav is None or self._cancelled():
                    break
                async with self._lock:
                    if self._cancelled():
                        break
                    await self._send_wav_locked(wav)
        finally:
            self._set_speaking(False)

    def _set_speaking(self, value: bool) -> None:
        if self._speaking == value:
            return
        self._speaking = value
        if self._wake_word is not None:
            self._wake_word.set_assistant_speaking(value)

    async def _send_wav_locked(self, wav: bytes) -> None:
        if not self._speaking:
            self._set_speaking(True)
            await self._send("state", value="speaking", **_turn_ref(self._turn_id))
        seq = self._seq
        self._seq += 1
        self._sent_audio = True
        if self._trace is not None:
            self._trace.mark("audio_enviado")
        await self._send(
            "speech_audio",
            turn_id=self._turn_id,
            seq=seq,
            data=base64.b64encode(wav).decode("ascii"),
            final=False,
        )
        for frame in envelope_from_wav(wav, n_bands=AUDIO_BANDS):
            if self._cancelled():
                return
            rms = float(frame["rms"])  # type: ignore[arg-type]
            bands = [float(value) for value in frame["bands"]]  # type: ignore[union-attr]
            if not math.isfinite(rms) or rms <= 0:
                continue
            await self._send("audio", rms=rms, bands=bands)
            await asyncio.sleep(AUDIO_FRAME_SECONDS)

    async def emit_filler(self, wav: bytes) -> bool:
        """Envia uma frase de espera só se a resposta ainda não começou."""
        if not wav:
            return False
        async with self._lock:
            if self._seq > 0 or self._cancelled():
                return False
            await self._send_wav_locked(wav)
            return True

    async def wait(self) -> None:
        """Espera o envio de todas as frases acabar (ou ser cancelado)."""
        if self._sender is not None:
            with suppress(asyncio.CancelledError, Exception):
                await self._sender
        if self._worker is not None and self._worker.is_alive():
            self._worker.join(timeout=0.5)

    async def abort(self) -> None:
        """Corta a fila e o envio na hora (interrupção)."""
        self._stop.set()
        if self._sender is not None and not self._sender.done():
            self._sender.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._sender
        while True:
            try:
                self._sentences.get_nowait()
            except std_queue.Empty:
                break
        self._set_speaking(False)


async def _play_filler_after(
    pipeline: _StreamingSpeech,
    fillers: Any,
    first_delta: asyncio.Event,
    delay_ms: int,
    cancel: asyncio.Event | None,
) -> None:
    """Toca uma frase de espera se o primeiro delta demorar mais que o prazo."""
    try:
        await asyncio.wait_for(
            first_delta.wait(), timeout=max(0, delay_ms) / 1000.0
        )
        return
    except TimeoutError:
        pass
    if cancel is not None and cancel.is_set():
        return
    next_wav = getattr(fillers, "next_wav", None)
    if not callable(next_wav):
        return
    wav = next_wav()
    if wav:
        await pipeline.emit_filler(wav)


async def _emit_speech_audio(
    send: SendMessage,
    executor: ThreadPoolExecutor,
    tts: Any,
    response_text: str,
    *,
    wake_word: Any = None,
    cancel: asyncio.Event | None = None,
    trace: LatencyTrace | None = None,
) -> bool:
    """Envia o envelope ``audio`` com os valores reais do WAV (D-008).

    Sem TTS ou sem áudio, nenhum valor é inventado: a esfera fica em repouso.
    Enquanto o JARVIS fala, a Wake Word fica pausada para o próprio TTS não
    ativar o detector (D-021). Com ``cancel`` marcado, a fala para na hora.

    Returns:
        ``False`` quando a interrupção cortou a fala.
    """
    if tts is None or not response_text.strip():
        return True

    synthesize = getattr(tts, "synthesize_bytes", None)
    if synthesize is None:
        return True

    loop = asyncio.get_running_loop()
    if wake_word is not None:
        wake_word.set_assistant_speaking(True)
    try:
        try:
            if trace is not None:
                trace.mark("tts_inicio")
            wav_bytes = await loop.run_in_executor(executor, synthesize, response_text)
        except Exception as exc:  # noqa: BLE001 - voz é opcional
            logger.warning("Falha no TTS do WebSocket (%s).", type(exc).__name__)
            return True
        finally:
            if trace is not None:
                trace.mark("tts_fim")
                trace.mark("tts_primeira_frase_fim")

        if cancel is not None and cancel.is_set():
            return False
        for frame in envelope_from_wav(wav_bytes, n_bands=AUDIO_BANDS):
            if cancel is not None and cancel.is_set():
                return False
            rms = float(frame["rms"])  # type: ignore[arg-type]
            bands = [float(value) for value in frame["bands"]]  # type: ignore[union-attr]
            if not math.isfinite(rms) or rms <= 0:
                continue
            if trace is not None:
                trace.mark("audio_enviado")
            await send("audio", rms=rms, bands=bands)
            await asyncio.sleep(AUDIO_FRAME_SECONDS)
        return True
    finally:
        if wake_word is not None:
            wake_word.set_assistant_speaking(False)


async def _relay_stream(
    send: SendMessage,
    conversation_manager: ConversationManager,
    executor: ThreadPoolExecutor,
    session_id: str,
    text: str,
    *,
    trace: LatencyTrace | None = None,
    on_sentence: Callable[[str], None] | None = None,
    on_first_delta: Callable[[], None] | None = None,
    cancel: asyncio.Event | None = None,
    voice_mode: bool = False,
) -> dict[str, str] | None:
    """Consome ``chat_stream`` em uma thread e repassa cada delta ao cliente.

    O gerador faz I/O bloqueante (HTTP do provedor), então roda no executor; o
    resultado volta pela fila assíncrona sem bloquear o event loop. Quando
    ``on_sentence`` é fornecido, um ``SentenceSplitter`` incremental entrega
    cada frase completa, sem esperar o fim do stream.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    finished = object()

    def worker() -> None:
        try:
            if voice_mode:
                try:
                    stream = conversation_manager.chat_stream(
                        session_id=session_id, message=text, voice_mode=True
                    )
                except TypeError:
                    # Dublês antigos aceitam só (session_id, message).
                    stream = conversation_manager.chat_stream(
                        session_id=session_id, message=text
                    )
            else:
                stream = conversation_manager.chat_stream(
                    session_id=session_id, message=text
                )
            for event in stream:
                loop.call_soon_threadsafe(queue.put_nowait, event)
        except Exception as exc:  # noqa: BLE001 - repassado ao endpoint
            loop.call_soon_threadsafe(queue.put_nowait, exc)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, finished)

    future = loop.run_in_executor(executor, worker)
    accumulated = ""
    result: dict[str, str] | None = None
    splitter = SentenceSplitter() if on_sentence is not None else None
    first_delta_sent = False
    cancelled = False

    try:
        while True:
            event = await queue.get()
            if event is finished:
                break
            if isinstance(event, BaseException):
                raise event
            if cancel is not None and cancel.is_set():
                cancelled = True
                break
            if event["type"] == "delta":
                accumulated += event["text"]
                if trace is not None:
                    trace.mark("llm_primeiro_delta")
                if on_first_delta is not None and not first_delta_sent:
                    first_delta_sent = True
                    on_first_delta()
                await send("caption", text=accumulated, final=False)
                if splitter is not None and on_sentence is not None:
                    for sentence in splitter.feed(event["text"]):
                        on_sentence(sentence)
            elif event["type"] == "done":
                if trace is not None:
                    trace.mark("llm_fim")
                result = event["result"]
        if (
            splitter is not None
            and on_sentence is not None
            and not cancelled
            and not (cancel is not None and cancel.is_set())
        ):
            for sentence in splitter.flush():
                on_sentence(sentence)
    finally:
        # A thread já terminou quando o sentinela foi enfileirado.
        await future

    return result


async def _close_quietly(websocket: WebSocket) -> None:
    try:
        await websocket.close()
    except Exception:  # noqa: BLE001 - já fechado
        pass
