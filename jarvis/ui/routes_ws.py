"""Endpoints WebSocket da API local — protocolo versionado v1 (C-005).

A especificação está em ``docs/protocolo-ws.md``. Toda mensagem usa o envelope
``{"v": 1, "type": "...", ...}``; mensagem malformada vira evento ``error`` e a
conexão continua aberta (C-005/C-008).
"""

from __future__ import annotations

import asyncio
import math
import random
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionLimitError
from jarvis.ui.middlewares import is_allowed_ws_origin
from jarvis.ui.voice_analysis import compute_bands, compute_volume
from jarvis.ui.ws_protocol import (
    PROTOCOL_VERSION,
    ProtocolError,
    dumps,
    parse_client_message,
)


def build_ws_router(
    conversation_manager: ConversationManager,
    executor: ThreadPoolExecutor,
) -> APIRouter:
    router = APIRouter()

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
                await asyncio.sleep(0.03)  # ~30fps

        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001 - o socket não pode derrubar o servidor
            print(f"WebSocket voice error: {exc}")
        finally:
            await _close_quietly(websocket)

    @router.websocket("/ws/chat")
    async def websocket_chat(websocket: WebSocket):
        """Chat por WebSocket com streaming real de resposta (C-006)."""
        if not is_allowed_ws_origin(websocket.headers.get("origin")):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        await websocket.send_text(dumps("hello", protocol=PROTOCOL_VERSION))

        session_id: str | None = None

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
                if message["type"] != "user_text":
                    await websocket.send_text(
                        dumps(
                            "error",
                            code="unknown_type",
                            message=f"Tipo não suportado em /ws/chat: {message['type']}",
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

                if session_id is None:
                    try:
                        session_id = _resolve_session(
                            conversation_manager, message.get("session_id")
                        )
                    except KeyError:
                        # C-008: sessão inexistente vira erro estruturado e a
                        # conexão continua aberta para o cliente tentar outra.
                        await websocket.send_text(
                            dumps(
                                "error",
                                code="session_not_found",
                                message=(
                                    f"Sessão '{message.get('session_id')}' não "
                                    "encontrada."
                                ),
                            )
                        )
                        continue
                    except SessionLimitError as exc:
                        # Limite de sessões: erro estruturado, sem derrubar o
                        # socket (antes virava exceção não tratada no handler).
                        await websocket.send_text(
                            dumps("error", code="session_limit", message=str(exc))
                        )
                        continue

                client_id = message.get("client_id")
                await websocket.send_text(dumps("state", value="thinking", session_id=session_id))
                await websocket.send_text(
                    dumps("transcript", text=text, client_id=client_id)
                )

                try:
                    result = await _relay_stream(
                        websocket, conversation_manager, executor, session_id, text
                    )
                except Exception as exc:  # noqa: BLE001 - reportado ao cliente
                    await websocket.send_text(
                        dumps(
                            "error",
                            code="provider_unavailable",
                            message=f"Erro: {exc}",
                        )
                    )
                    await websocket.send_text(dumps("state", value="idle"))
                    continue

                response_text = result.get("response", "") if result else ""
                # Ordem do protocolo: fecha o caption e só então muda de estado.
                await websocket.send_text(
                    dumps("caption", text=response_text, final=True)
                )
                await websocket.send_text(dumps("state", value="speaking"))

                await _stream_simulated_audio(websocket, response_text)

                await websocket.send_text(dumps("state", value="idle"))
                await websocket.send_text(dumps("audio", rms=0, bands=[]))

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


async def _stream_simulated_audio(websocket: WebSocket, response_text: str) -> None:
    """Simula o áudio do orb enquanto a resposta é 'falada'.

    O TTS real não entrega áudio por este WebSocket (fase futura); aqui só
    geramos um envelope com o mesmo formato esperado pelo frontend.
    """
    duration = max(1.0, len(response_text.split()) * 0.15)  # ~150ms por palavra
    deadline = time.monotonic() + duration

    while (elapsed := deadline - time.monotonic()) > 0:
        t = duration - elapsed
        env = max(0.0, math.sin(t * 9) * 0.5 + math.sin(t * 23) * 0.3 + 0.35)
        rms = min(1.0, env * (0.6 + random.random() * 0.4))
        bands = [
            min(
                1.0,
                rms
                * math.exp(-((i - 3.5) ** 2) / 4)
                * (0.75 + random.random() * 0.35),
            )
            for i in range(8)
        ]

        await websocket.send_text(dumps("audio", rms=rms, bands=bands, pitch=170))
        await asyncio.sleep(0.033)  # ~30fps
