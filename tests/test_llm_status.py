"""Status da LLM ativa na sessão (rodapé da interface)."""

from __future__ import annotations

from api_fixtures import create_test_manager
from jarvis.ui.api import create_app


def _client(make_client):
    return make_client(create_app(manager=create_test_manager(), tts=None, load_tts=False))


def test_status_antes_do_turno_usa_o_provedor_padrao(make_client) -> None:
    with _client(make_client) as client:
        resposta = client.get("/api/llm/status")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["provider"] == "gemini"
    assert corpo["model"]
    assert corpo["source"] == "default"


def test_status_da_sessao_mostra_o_provedor_do_ultimo_turno(make_client) -> None:
    with _client(make_client) as client:
        sessao = client.post("/api/sessions", json={"title": "Teste LLM"}).json()
        sessao_id = sessao["session_id"]
        chat = client.post(
            "/api/chat",
            json={"session_id": sessao_id, "message": "Olá"},
        )
        assert chat.status_code == 200
        resposta = client.get(f"/api/llm/status?session_id={sessao_id}")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["provider"] == "gemini"
    assert corpo["model"] == chat.json()["model"]
    assert corpo["source"] == "session"
