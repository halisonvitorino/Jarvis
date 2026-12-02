"""Endpoints WebSocket da API local (protocolo atual, sem versionamento)."""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.ui.middlewares import is_allowed_ws_origin
from jarvis.ui.voice_analysis import compute_bands, compute_volume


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

        voice_state = {
            "volume": 0.0,
            "bands": [0.0] * 16,
            "speaking": False,
            "thinking": False,
        }

        try:
            while True:
                data = await websocket.receive_text()
                try:
                    audio_chunk = json.loads(data)
                    if "audio" in audio_chunk:
                        samples = np.array(audio_chunk["audio"], dtype=np.float32)
                        if len(samples) > 0:
                            voice_state["volume"] = compute_volume(samples)
                            voice_state["bands"] = compute_bands(samples)
                            voice_state["speaking"] = voice_state["volume"] > 0.3
                except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                    pass

                await websocket.send_text(json.dumps(voice_state))
                await asyncio.sleep(0.03)  # ~30fps

        except Exception as exc:  # noqa: BLE001 - o socket não pode derrubar o servidor
            print(f"WebSocket error: {exc}")
        finally:
            await websocket.close()

    @router.websocket("/ws/chat")
    async def websocket_chat(websocket: WebSocket):
        """WebSocket endpoint for the TanStack Start frontend.

        Protocol (frontend -> backend):
          { "type": "user_text", "text": "..." }

        Protocol (backend -> frontend):
          { "type": "state", "value": "idle|listening|thinking|speaking" }
          { "type": "audio", "rms": 0.5, "bands": [...], "pitch": 170 }
          { "type": "caption", "text": "...", "final": true }
          { "type": "transcript", "text": "..." }
        """
        if not is_allowed_ws_origin(websocket.headers.get("origin")):
            await websocket.close(code=1008)
            return

        await websocket.accept()

        session_id: str | None = None

        try:
            while True:
                data = await websocket.receive_text()
                try:
                    msg = json.loads(data)
                except json.JSONDecodeError:
                    continue

                if msg.get("type") != "user_text":
                    continue

                text = (msg.get("text") or "").strip()
                if not text:
                    continue

                if session_id is None:
                    msg_session_id = msg.get("session_id")
                    if msg_session_id:
                        session_id = msg_session_id
                    else:
                        session = conversation_manager.create_session("Nova conversa")
                        session_id = session.id

                await websocket.send_text(
                    json.dumps({"type": "state", "value": "thinking"})
                )
                await websocket.send_text(
                    json.dumps({"type": "transcript", "text": text})
                )

                try:
                    loop = asyncio.get_event_loop()
                    result = await loop.run_in_executor(
                        executor,
                        lambda: conversation_manager.chat(
                            session_id=session_id,
                            message=text,
                        ),
                    )
                    response_text = result.get("response", "")
                except Exception as exc:  # noqa: BLE001 - reportado ao cliente
                    response_text = f"Erro: {exc}"

                await websocket.send_text(
                    json.dumps({"type": "state", "value": "speaking"})
                )
                await websocket.send_text(
                    json.dumps(
                        {"type": "caption", "text": response_text, "final": True}
                    )
                )

                await _stream_simulated_audio(websocket, response_text)

                await websocket.send_text(
                    json.dumps({"type": "state", "value": "idle"})
                )
                await websocket.send_text(
                    json.dumps({"type": "audio", "rms": 0, "bands": []})
                )

        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001 - o socket não pode derrubar o servidor
            print(f"WebSocket chat error: {exc}")
        finally:
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001 - já fechado
                pass

    return router


async def _stream_simulated_audio(websocket: WebSocket, response_text: str) -> None:
    """Simula o áudio do orb enquanto a resposta é 'falada'.

    O TTS real não entrega áudio por este WebSocket (Onda 3); aqui só geramos
    um envelope com o mesmo formato esperado pelo frontend.
    """
    words = response_text.split()
    duration = max(1.0, len(words) * 0.15)  # ~150ms por palavra
    start_time = time.time()

    while time.time() - start_time < duration:
        elapsed = time.time() - start_time
        env = max(
            0,
            math.sin(elapsed * 9) * 0.5 + math.sin(elapsed * 23) * 0.3 + 0.35,
        )
        rms = min(1.0, env * (0.6 + random.random() * 0.4))

        pitch = 170  # default "medio" pitch
        bands = []
        for indice in range(8):
            center = 3.5
            peso = math.exp(-((indice - center) ** 2) / 4)
            bands.append(min(1.0, rms * peso * (0.75 + random.random() * 0.35)))

        await websocket.send_text(
            json.dumps(
                {"type": "audio", "rms": rms, "bands": bands, "pitch": pitch}
            )
        )
        await asyncio.sleep(0.033)  # ~30fps
