"""Segurança dos WebSockets: validação de ``Origin`` (A-017).

O assistente é local, então só páginas servidas de loopback podem abrir
``/ws/chat`` e ``/ws/voice``. Handshake sem ``Origin`` também é recusado (não é
um browser legítimo e não temos outro autenticador).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from starlette.websockets import WebSocketDisconnect

from jarvis.ui.api import create_app

ORIGEM_LOCAL = "http://127.0.0.1:8000"
ORIGEM_EXTERNA = "http://evil.com"


class _ManagerOk:
    def list_sessions(self) -> list[Any]:
        return []


def _app() -> Any:
    return create_app(manager=_ManagerOk(), load_tts=False)


def _conectar(client: Any, caminho: str, headers: dict[str, str] | None = None):
    # O TestClient não envia ``Host`` quando headers são passados à mão;
    # sem ele o ``TrustedHostMiddleware`` responde "Invalid host header".
    cabecalhos = {"host": "127.0.0.1", **(headers or {})}
    return client.websocket_connect(caminho, headers=cabecalhos)


@pytest.mark.parametrize("caminho", ["/ws/chat", "/ws/voice"])
def test_ws_rejeita_origem_externa(make_client, caminho: str) -> None:
    client = make_client(_app())

    with pytest.raises(WebSocketDisconnect):
        with _conectar(client, caminho, {"origin": ORIGEM_EXTERNA}) as ws:
            ws.receive_text()


@pytest.mark.parametrize("caminho", ["/ws/chat", "/ws/voice"])
def test_ws_rejeita_handshake_sem_origem(make_client, caminho: str) -> None:
    client = make_client(_app())

    with pytest.raises(WebSocketDisconnect):
        with _conectar(client, caminho) as ws:
            ws.receive_text()


def test_ws_rejeita_origem_com_host_parecido(make_client) -> None:
    """``evil-localhost.com`` não é loopback só por conter a palavra."""
    client = make_client(_app())

    with pytest.raises(WebSocketDisconnect):
        with _conectar(
            client, "/ws/chat", {"origin": "http://127.0.0.1.evil.com"}
        ) as ws:
            ws.receive_text()


def test_ws_chat_aceita_origem_local(make_client) -> None:
    client = make_client(_app())

    with _conectar(client, "/ws/chat", {"origin": ORIGEM_LOCAL}) as ws:
        assert ws is not None


def test_ws_voice_aceita_origem_local_e_responde_estado(make_client) -> None:
    client = make_client(_app())

    with _conectar(client, "/ws/voice", {"origin": ORIGEM_LOCAL}) as ws:
        # Protocolo v1 (C-005): o handshake começa com ``hello``.
        assert json.loads(ws.receive_text())["type"] == "hello"
        ws.send_text(json.dumps({"v": 1, "type": "audio", "audio": [0.0] * 512}))
        estado = json.loads(ws.receive_text())

    assert estado["v"] == 1
    assert estado["type"] == "audio"
    assert {"rms", "bands", "speaking", "thinking"} <= set(estado)
    assert len(estado["bands"]) == 16
    assert 0.0 <= estado["rms"] <= 1.0
