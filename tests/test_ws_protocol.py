"""Protocolo WebSocket v1: envelope, erros e streaming (C-005/C-006/C-008)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from starlette.websockets import WebSocketDisconnect

from jarvis.brain.session_manager import SessionLimitError
from jarvis.ui.api import create_app

ORIGEM_LOCAL = "http://127.0.0.1:8000"


class _Sessao:
    def __init__(self, session_id: str, title: str = "Nova conversa") -> None:
        self.id = session_id
        self.title = title
        self.messages: list[Any] = []


class _ManagerChat:
    def __init__(self) -> None:
        self.criadas = 0
        self.chat_recebido: list[tuple[str, str]] = []

    def list_sessions(self) -> list[Any]:
        return []

    def get_session(self, session_id: str) -> _Sessao:
        if session_id != "sess-ok":
            raise KeyError(f"Sessão '{session_id}' não encontrada")
        return _Sessao(session_id)

    def create_session(self, title: str = "Nova conversa") -> _Sessao:
        self.criadas += 1
        return _Sessao(f"nova-{self.criadas}", title)

    def chat_stream(self, session_id: str, message: str):
        self.chat_recebido.append((session_id, message))
        yield {"type": "delta", "text": "Olá"}
        yield {"type": "delta", "text": ", mundo"}
        yield {
            "type": "done",
            "result": {
                "session_id": session_id,
                "title": "Nova conversa",
                "response": "Olá, mundo",
                "model": "fake",
            },
        }


class _ManagerNoLimite(_ManagerChat):
    """Manager cujo limite de sessões já foi atingido."""

    def create_session(self, title: str = "Nova conversa") -> _Sessao:
        raise SessionLimitError("Limite de conversas atingido. Reinicie o serviço local.")


def _app(manager: Any = None) -> Any:
    return create_app(manager=manager or _ManagerChat(), load_tts=False)


def _conectar(client: Any, caminho: str = "/ws/chat"):
    return client.websocket_connect(
        caminho, headers={"host": "127.0.0.1", "origin": ORIGEM_LOCAL}
    )


def _receber(ws: Any) -> dict[str, Any]:
    return json.loads(ws.receive_text())


def _enviar(ws: Any, **mensagem: Any) -> None:
    ws.send_text(json.dumps({"v": 1, **mensagem}))


def test_conexao_recebe_hello_versionado(make_client) -> None:
    with _conectar(make_client(_app())) as ws:
        hello = _receber(ws)

    assert hello == {"v": 1, "type": "hello", "protocol": 1}


def test_turno_transmite_caption_incremental_e_final(make_client) -> None:
    manager = _ManagerChat()
    with _conectar(make_client(_app(manager))) as ws:
        assert _receber(ws)["type"] == "hello"
        _enviar(
            ws,
            type="user_text",
            text="oi",
            session_id="sess-ok",
            client_id="c-1",
        )

        eventos = [_receber(ws) for _ in range(6)]

    assert manager.chat_recebido == [("sess-ok", "oi")]
    assert [evento["type"] for evento in eventos] == [
        "state",
        "transcript",
        "caption",
        "caption",
        "caption",
        "state",
    ]
    assert all(evento["v"] == 1 for evento in eventos)
    assert eventos[0]["value"] == "thinking"
    assert eventos[1] == {"v": 1, "type": "transcript", "text": "oi", "client_id": "c-1"}
    assert eventos[2]["text"] == "Olá"
    assert eventos[2]["final"] is False
    assert eventos[3]["text"] == "Olá, mundo"
    assert eventos[3]["final"] is False
    # O terceiro caption fecha o turno com o texto completo.
    assert eventos[4]["text"] == "Olá, mundo"
    assert eventos[4]["final"] is True
    assert eventos[5]["value"] == "speaking"


def test_mensagem_malformada_gera_erro_e_mantem_conexao(make_client) -> None:
    manager = _ManagerChat()
    with _conectar(make_client(_app(manager))) as ws:
        assert _receber(ws)["type"] == "hello"
        ws.send_text("isto não é json")
        erro = _receber(ws)
        assert erro["type"] == "error"
        assert erro["code"] == "invalid_json"

        # A conexão continua utilizável depois do erro.
        _enviar(ws, type="user_text", text="depois do erro", session_id="sess-ok")
        assert _receber(ws)["type"] == "state"

    assert manager.chat_recebido == [("sess-ok", "depois do erro")]


def test_versao_de_protocolo_desconhecida_gera_erro(make_client) -> None:
    with _conectar(make_client(_app())) as ws:
        assert _receber(ws)["type"] == "hello"
        ws.send_text(json.dumps({"v": 2, "type": "user_text", "text": "oi"}))
        erro = _receber(ws)

    assert erro["code"] == "unsupported_version"


def test_tipo_desconhecido_gera_erro_sem_fechar(make_client) -> None:
    with _conectar(make_client(_app())) as ws:
        assert _receber(ws)["type"] == "hello"
        _enviar(ws, type="inexistente")
        erro = _receber(ws)
        _enviar(ws, type="ping")
        pong = _receber(ws)

    assert erro["code"] == "unknown_type"
    assert pong == {"v": 1, "type": "pong"}


def test_mensagem_grande_demais_gera_erro_e_mantem_conexao(make_client) -> None:
    """Limite de tamanho do socket: erro estruturado, sem derrubar a conexão."""
    from jarvis.ui.ws_protocol import MAX_WS_MESSAGE_BYTES

    manager = _ManagerChat()
    with _conectar(make_client(_app(manager))) as ws:
        assert _receber(ws)["type"] == "hello"
        ws.send_text("x" * (MAX_WS_MESSAGE_BYTES + 1))
        erro = _receber(ws)

        assert erro["type"] == "error"
        assert erro["code"] == "message_too_large"

        _enviar(ws, type="ping")
        assert _receber(ws) == {"v": 1, "type": "pong"}

    assert manager.chat_recebido == []


def test_versao_nao_suportada_informa_as_aceitas(make_client) -> None:
    with _conectar(make_client(_app())) as ws:
        assert _receber(ws)["type"] == "hello"
        ws.send_text(json.dumps({"v": 2, "type": "user_text", "text": "oi"}))
        erro = _receber(ws)

    assert erro["code"] == "unsupported_version"
    assert "v=1" in erro["message"]
    assert "v=2" not in erro["message"]


def test_sessao_inexistente_gera_erro_estruturado(make_client) -> None:
    manager = _ManagerChat()
    with _conectar(make_client(_app(manager))) as ws:
        assert _receber(ws)["type"] == "hello"
        _enviar(ws, type="user_text", text="oi", session_id="nao-existe")
        erro = _receber(ws)

        assert erro["type"] == "error"
        assert erro["code"] == "session_not_found"

        # A conexão segue aberta e aceita uma sessão válida na sequência.
        _enviar(ws, type="user_text", text="oi", session_id="sess-ok")
        assert _receber(ws)["type"] == "state"

    assert manager.chat_recebido == [("sess-ok", "oi")]
    assert manager.criadas == 0


def test_sem_session_id_cria_sessao_nova(make_client) -> None:
    manager = _ManagerChat()
    with _conectar(make_client(_app(manager))) as ws:
        assert _receber(ws)["type"] == "hello"
        _enviar(ws, type="user_text", text="primeira")
        estado = _receber(ws)

    assert estado["type"] == "state"
    assert estado["session_id"] == "nova-1"


def test_limite_de_sessoes_gera_erro_estruturado(make_client) -> None:
    """Sessão nova além do limite vira `error`/`session_limit`, sem fechar o socket."""
    with _conectar(make_client(_app(_ManagerNoLimite()))) as ws:
        assert _receber(ws)["type"] == "hello"
        _enviar(ws, type="user_text", text="oi")
        erro = _receber(ws)

        assert erro["type"] == "error"
        assert erro["code"] == "session_limit"
        assert "Limite de conversas" in erro["message"]

        # A conexão continua utilizável.
        _enviar(ws, type="ping")
        assert _receber(ws) == {"v": 1, "type": "pong"}


def test_texto_vazio_gera_erro_de_mensagem(make_client) -> None:
    manager = _ManagerChat()
    with _conectar(make_client(_app(manager))) as ws:
        assert _receber(ws)["type"] == "hello"
        _enviar(ws, type="user_text", text="   ", session_id="sess-ok")
        erro = _receber(ws)

    assert erro["code"] == "invalid_message"
    assert manager.chat_recebido == []


def test_voice_envia_audio_versionado(make_client) -> None:
    with _conectar(make_client(_app()), "/ws/voice") as ws:
        assert _receber(ws)["type"] == "hello"
        _enviar(ws, type="audio", audio=[0.0] * 512)
        estado = _receber(ws)

    assert estado["v"] == 1
    assert estado["type"] == "audio"
    assert set(estado) >= {"rms", "bands", "speaking", "thinking"}
    assert len(estado["bands"]) == 16
    assert 0.0 <= estado["rms"] <= 1.0


def test_voice_rejeita_origem_externa(make_client) -> None:
    client = make_client(_app())
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            "/ws/voice",
            headers={"host": "127.0.0.1", "origin": "http://evil.com"},
        ) as ws:
            ws.receive_text()
