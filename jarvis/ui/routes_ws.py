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
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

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
from jarvis.voice.stt import SpeechToText, STTError, STTUnavailableError
from jarvis.voice.utterance import UtteranceBuffer, UtteranceError

#: Quadros por segundo do envelope ``audio`` enviado ao orb.
AUDIO_FRAME_SECONDS = 0.03
#: Bandas enviadas em cada quadro ``audio``.
AUDIO_BANDS = 8

logger = get_logger(__name__)


def build_ws_router(
    conversation_manager: ConversationManager,
    executor: ThreadPoolExecutor,
    stt: SpeechToText | None = None,
    get_tts: Callable[[], Any] | None = None,
    voice_executor: ThreadPoolExecutor | None = None,
    get_wake_word: Callable[[], Any] | None = None,
) -> APIRouter:
    router = APIRouter()
    tts_provider = get_tts or (lambda: None)
    # STT e TTS usam o pool de voz para não competir com o chat (Q-03).
    voice_worker = voice_executor or executor
    wake_provider = get_wake_word or (lambda: None)

    @router.websocket("/ws/voice")
    async def websocket_voice(websocket: WebSocket):
        if not is_allowed_ws_origin(websocket.headers.get("origin")):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        await websocket.send_text(dumps("hello", protocol=PROTOCOL_VERSION))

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
                    await websocket.send_text(dumps("error", **exc.as_payload()))
                    continue

                if message["type"] == "ping":
                    await websocket.send_text(dumps("pong"))
                    continue
                if message["type"] != "audio":
                    await websocket.send_text(
                        dumps(
                            "error",
                            code="unknown_type",
                            message=f"Tipo não suportado em /ws/voice: "
                            f"{message['type']}",
                        )
                    )
                    continue

                samples = np.asarray(message.get("audio") or [], dtype=np.float32)
                if samples.size:
                    voice_state["rms"] = compute_volume(samples)
                    voice_state["bands"] = compute_bands(samples)
                    voice_state["speaking"] = voice_state["rms"] > 0.3

                await websocket.send_text(dumps("audio", **voice_state))
                await asyncio.sleep(AUDIO_FRAME_SECONDS)

        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001 - o socket não pode derrubar o servidor
            print(f"WebSocket voice error: {exc}")
        finally:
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
                    await websocket.send_text(dumps("pong"))
                    continue

                if message_type == "audio_start":
                    try:
                        utterance.start(
                            sample_rate=message.get("sample_rate"),
                            audio_format=message.get("format"),
                        )
                    except UtteranceError as exc:
                        await websocket.send_text(
                            dumps("error", code=exc.code, message=str(exc))
                        )
                        continue
                    await websocket.send_text(dumps("state", value="listening"))
                    continue

                if message_type == "audio_chunk":
                    try:
                        chunk = _decode_audio(message.get("data"))
                        utterance.add(message.get("seq"), chunk)
                    except UtteranceError as exc:
                        # A fala perdeu a ordem. Descarta o buffer para o
                        # cliente começar outra fala na mesma conexão.
                        utterance.reset()
                        await websocket.send_text(
                            dumps("error", code=exc.code, message=str(exc))
                        )
                        continue
                    await websocket.send_text(
                        dumps("audio", **_chunk_envelope(chunk))
                    )
                    continue

                if message_type == "audio_end":
                    if not utterance.started:
                        await websocket.send_text(
                            dumps(
                                "error",
                                code="invalid_state",
                                message="audio_end chegou sem audio_start.",
                            )
                        )
                        continue
                    wav_bytes = utterance.finish()
                    session_id, session_error = current_session(message)
                    if session_error is not None:
                        await websocket.send_text(dumps("error", **session_error))
                        continue
                    text = await _transcribe(
                        websocket, stt, voice_worker, wav_bytes, utterance_rate(message)
                    )
                    if text is None:
                        await websocket.send_text(dumps("state", value="idle"))
                        continue
                    # ``request_id`` só aparece quando o cliente enviou um,
                    # para o envelope não ganhar chaves nulas (C-02).
                    transcript_payload: dict[str, Any] = {
                        "text": text,
                        "client_id": message.get("client_id"),
                    }
                    if message.get("request_id"):
                        transcript_payload["request_id"] = message["request_id"]
                    await websocket.send_text(dumps("transcript", **transcript_payload))
                    if not text:
                        await websocket.send_text(dumps("state", value="idle"))
                        await websocket.send_text(dumps("audio", rms=0, bands=[]))
                        continue
                    await _run_turn(
                        websocket,
                        conversation_manager,
                        executor,
                        tts_provider(),
                        session_id,
                        text,
                        wake_word=wake_provider(),
                        worker=voice_worker,
                    )
                    continue

                if message_type != "user_text":
                    await websocket.send_text(
                        dumps(
                            "error",
                            code="unknown_type",
                            message=f"Tipo não suportado em /ws/chat: {message_type}",
                        )
                    )
                    continue

                text = (message.get("text") or "").strip()
                if not text:
                    await websocket.send_text(
                        dumps(
                            "error",
                            code="invalid_message",
                            message="O texto da mensagem está vazio.",
                        )
                    )
                    continue

                session_id, session_error = current_session(message)
                if session_error is not None:
                    await websocket.send_text(dumps("error", **session_error))
                    continue

                client_id = message.get("client_id")
                await websocket.send_text(
                    dumps("state", value="thinking", session_id=session_id)
                )
                transcript_payload = {"text": text, "client_id": client_id}
                if message.get("request_id"):
                    transcript_payload["request_id"] = message["request_id"]
                await websocket.send_text(dumps("transcript", **transcript_payload))
                await _run_turn(
                    websocket,
                    conversation_manager,
                    executor,
                    tts_provider(),
                    session_id,
                    text,
                    thinking_sent=True,
                    wake_word=wake_provider(),
                    worker=voice_worker,
                )

        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001 - o socket não pode derrubar o servidor
            print(f"WebSocket chat error: {exc}")
        finally:
            await _close_quietly(websocket)

    return router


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


async def _transcribe(
    websocket: WebSocket,
    stt: SpeechToText | None,
    executor: ThreadPoolExecutor,
    wav_bytes: bytes,
    sample_rate: int,
) -> str | None:
    """Transcreve a fala no backend, fora do event loop (D-002).

    Returns:
        Texto transcrito ou ``None`` quando houve erro. O erro já foi enviado.
    """
    if stt is None:
        await websocket.send_text(
            dumps(
                "error",
                code="stt_unavailable",
                message="A transcrição no servidor não está disponível. "
                "Use o campo de texto.",
            )
        )
        return None
    if getattr(stt, "is_loading", False):
        await websocket.send_text(
            dumps(
                "error",
                code="stt_loading",
                message="O modelo de fala está carregando. Tente de novo.",
            )
        )
        return None

    loop = asyncio.get_running_loop()
    timeout = float(getattr(stt, "timeout_seconds", 30.0))
    try:
        text = await asyncio.wait_for(
            loop.run_in_executor(
                executor,
                functools.partial(stt.transcribe_from_bytes, wav_bytes, sample_rate),
            ),
            timeout=timeout,
        )
    except TimeoutError:
        await websocket.send_text(
            dumps(
                "error",
                code="stt_timeout",
                message="A transcrição passou do prazo. Tente de novo.",
            )
        )
        return None
    except STTUnavailableError:
        await websocket.send_text(
            dumps(
                "error",
                code="stt_unavailable",
                message="O pacote de fala não está instalado no servidor.",
            )
        )
        return None
    except STTError as exc:
        await websocket.send_text(
            dumps("error", code="stt_error", message=f"Falha na transcrição: {exc}")
        )
        return None
    return text


async def _run_turn(
    websocket: WebSocket,
    conversation_manager: ConversationManager,
    executor: ThreadPoolExecutor,
    tts: Any,
    session_id: str | None,
    text: str,
    *,
    thinking_sent: bool = False,
    wake_word: Any = None,
    worker: ThreadPoolExecutor | None = None,
) -> None:
    """Executa o turno e envia a sequência de estados."""
    if session_id is None:
        await websocket.send_text(dumps("state", value="idle"))
        return

    if not thinking_sent:
        await websocket.send_text(
            dumps("state", value="thinking", session_id=session_id)
        )

    try:
        result = await _relay_stream(
            websocket, conversation_manager, executor, session_id, text
        )
    except Exception as exc:  # noqa: BLE001 - reportado ao cliente
        # N4/D-04: o cliente recebe mensagem estável; o detalhe fica no log.
        logger.warning("Falha no turno WebSocket (%s).", type(exc).__name__)
        await websocket.send_text(
            dumps(
                "error",
                code="provider_unavailable",
                message="O provedor de IA está indisponível. Tente de novo.",
            )
        )
        await websocket.send_text(dumps("state", value="idle"))
        return

    response_text = result.get("response", "") if result else ""
    # Ordem do protocolo: fecha o caption e só então muda de estado.
    await websocket.send_text(dumps("caption", text=response_text, final=True))
    await websocket.send_text(dumps("state", value="speaking"))

    await _emit_speech_audio(
        websocket, worker or executor, tts, response_text, wake_word=wake_word
    )

    await websocket.send_text(dumps("state", value="idle"))
    await websocket.send_text(dumps("audio", rms=0, bands=[]))


async def _emit_speech_audio(
    websocket: WebSocket,
    executor: ThreadPoolExecutor,
    tts: Any,
    response_text: str,
    *,
    wake_word: Any = None,
) -> None:
    """Envia o envelope ``audio`` com os valores reais do WAV (D-008).

    Sem TTS ou sem áudio, nenhum valor é inventado: a esfera fica em repouso.
    Enquanto o JARVIS fala, a Wake Word fica pausada para o próprio TTS não
    ativar o detector (D-021).
    """
    if tts is None or not response_text.strip():
        return

    synthesize = getattr(tts, "synthesize_bytes", None)
    if synthesize is None:
        return

    loop = asyncio.get_running_loop()
    if wake_word is not None:
        wake_word.set_assistant_speaking(True)
    try:
        try:
            wav_bytes = await loop.run_in_executor(executor, synthesize, response_text)
        except Exception as exc:  # noqa: BLE001 - voz é opcional
            logger.warning("Falha no TTS do WebSocket (%s).", type(exc).__name__)
            return

        for frame in envelope_from_wav(wav_bytes, n_bands=AUDIO_BANDS):
            rms = float(frame["rms"])  # type: ignore[arg-type]
            bands = [float(value) for value in frame["bands"]]  # type: ignore[union-attr]
            if not math.isfinite(rms) or rms <= 0:
                continue
            await websocket.send_text(dumps("audio", rms=rms, bands=bands))
            await asyncio.sleep(AUDIO_FRAME_SECONDS)
    finally:
        if wake_word is not None:
            wake_word.set_assistant_speaking(False)


async def _relay_stream(
    websocket: WebSocket,
    conversation_manager: ConversationManager,
    executor: ThreadPoolExecutor,
    session_id: str,
    text: str,
) -> dict[str, str] | None:
    """Consome ``chat_stream`` em uma thread e repassa cada delta ao cliente.

    O gerador faz I/O bloqueante (HTTP do provedor), então roda no executor; o
    resultado volta pela fila assíncrona sem bloquear o event loop.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    finished = object()

    def worker() -> None:
        try:
            for event in conversation_manager.chat_stream(
                session_id=session_id, message=text
            ):
                loop.call_soon_threadsafe(queue.put_nowait, event)
        except Exception as exc:  # noqa: BLE001 - repassado ao endpoint
            loop.call_soon_threadsafe(queue.put_nowait, exc)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, finished)

    future = loop.run_in_executor(executor, worker)
    accumulated = ""
    result: dict[str, str] | None = None

    try:
        while True:
            event = await queue.get()
            if event is finished:
                break
            if isinstance(event, BaseException):
                raise event
            if event["type"] == "delta":
                accumulated += event["text"]
                await websocket.send_text(
                    dumps("caption", text=accumulated, final=False)
                )
            elif event["type"] == "done":
                result = event["result"]
    finally:
        # A thread já terminou quando o sentinela foi enfileirado.
        await future

    return result


async def _close_quietly(websocket: WebSocket) -> None:
    try:
        await websocket.close()
    except Exception:  # noqa: BLE001 - já fechado
        pass
