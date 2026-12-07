"""Contrato HTTP da API: ordem dos ``except``, middlewares e headers.

Cobrem o A-002 (503 vs 500), o limite de corpo (413), o loopback (403) e os
headers de segurança. Nenhum teste usa rede, chave de API ou ``data/`` real:
os managers são fakes e o app é construído com ``load_tts=False``.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from jarvis.brain.conversation_manager import IdempotencyConflictError
from jarvis.integrations.ai_client import AllProvidersUnavailableError
from jarvis.integrations.gemini_client import GeminiError
from jarvis.ui.api import MAX_REQUEST_BODY_BYTES, create_app


class _ManagerProvedorIndisponivel:
    def chat(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        raise GeminiError("gemini caiu")


class _ManagerErroDeConfiguracao:
    def chat(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        raise RuntimeError("sentence-transformers ausente")


class _ManagerConflito:
    def chat(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        raise IdempotencyConflictError("request_id já usado")


class _ManagerSessaoInexistente:
    def chat(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        raise KeyError("Sessão 's' não encontrada")

    def get_session(self, session_id: str) -> Any:
        raise KeyError(f"Sessão '{session_id}' não encontrada")

    def create_session(self, title: str = "Nova conversa") -> Any:
        raise AssertionError("não deveria criar sessão neste teste")


class _ManagerVazio:
    def list_sessions(self) -> list[Any]:
        return []

    def create_session(self, title: str = "Nova conversa") -> Any:
        raise AssertionError("validação deveria falhar antes do handler")


def _app(manager: Any) -> Any:
    return create_app(manager=manager, load_tts=False)


def _payload(message: str = "oi") -> dict[str, str]:
    return {"session_id": "s", "message": message}


def test_falha_de_provedor_da_503(make_client) -> None:
    client = make_client(_app(_ManagerProvedorIndisponivel()))
    resposta = client.post("/api/chat", json=_payload())

    assert resposta.status_code == 503
    assert "indisponível" in resposta.json()["detail"]


def test_erro_inesperado_da_500_sem_detalhe_interno(make_client) -> None:
    """B-05: erro interno é 500 e não expõe o texto da exceção."""
    client = make_client(_app(_ManagerErroDeConfiguracao()))
    resposta = client.post("/api/chat", json=_payload())

    assert resposta.status_code == 500
    assert resposta.json()["detail"] == "Erro interno ao processar a mensagem."
    assert "sentence-transformers" not in resposta.text


class _ManagerProvedoresEsgotados:
    def chat(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        raise AllProvidersUnavailableError("todos caíram")


def test_todos_os_provedores_indisponiveis_da_503(make_client) -> None:
    """B-05: erro de domínio de indisponibilidade resulta em 503."""
    client = make_client(_app(_ManagerProvedoresEsgotados()))
    resposta = client.post("/api/chat", json=_payload())

    assert resposta.status_code == 503
    assert "indisponível" in resposta.json()["detail"]
    assert "todos caíram" not in resposta.text


def test_conflito_de_idempotencia_da_409(make_client) -> None:
    client = make_client(_app(_ManagerConflito()))
    resposta = client.post("/api/chat", json=_payload())

    assert resposta.status_code == 409


def test_sessao_inexistente_no_chat_da_404(make_client) -> None:
    client = make_client(_app(_ManagerSessaoInexistente()))
    resposta = client.post("/api/chat", json=_payload())

    assert resposta.status_code == 404


def test_sessao_inexistente_no_detalhe_da_404(make_client) -> None:
    client = make_client(_app(_ManagerSessaoInexistente()))
    resposta = client.get("/api/sessions/nao-existe")

    assert resposta.status_code == 404


def test_mensagem_vazia_da_422(make_client) -> None:
    client = make_client(_app(_ManagerVazio()))
    resposta = client.post("/api/chat", json=_payload("   "))

    assert resposta.status_code == 422


def test_corpo_acima_do_limite_da_413(make_client) -> None:
    client = make_client(_app(_ManagerVazio()))
    enorme = "x" * (MAX_REQUEST_BODY_BYTES + 1)
    resposta = client.post("/api/chat", json=_payload(enorme))

    assert resposta.status_code == 413
    assert "excede o limite" in resposta.json()["detail"]


def test_cliente_fora_do_loopback_da_403(make_external_client) -> None:
    client = make_external_client(_app(_ManagerVazio()))
    resposta = client.get("/api/sessions")

    assert resposta.status_code == 403
    assert "apenas conexões locais" in resposta.json()["detail"]


def test_resposta_tem_headers_de_seguranca(make_client) -> None:
    client = make_client(_app(_ManagerVazio()))
    resposta = client.get("/api/sessions")

    assert resposta.status_code == 200
    assert resposta.json() == {"sessions": []}
    assert "default-src 'self'" in resposta.headers["Content-Security-Policy"]
    assert "ws://localhost:*" in resposta.headers["Content-Security-Policy"]
    assert resposta.headers["X-Content-Type-Options"] == "nosniff"
    assert resposta.headers["X-Frame-Options"] == "DENY"


def test_importar_api_nao_cria_o_app_de_producao() -> None:
    """O app de módulo é preguiçoso: importar não abre o banco real."""
    import jarvis.ui.api as api

    assert "app" not in vars(api)


def test_app_de_modulo_e_resolvido_sob_demanda(monkeypatch) -> None:
    """``from jarvis.ui.api import app`` continua funcionando (PEP 562)."""
    import jarvis.ui.api as api

    sentinela = object()
    monkeypatch.setattr(api, "create_app", lambda *a, **k: sentinela)
    monkeypatch.delitem(vars(api), "app", raising=False)

    from jarvis.ui.api import app as resolvido

    assert resolvido is sentinela
    monkeypatch.delitem(vars(api), "app", raising=False)
