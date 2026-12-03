"""CORS e CSP para o frontend de desenvolvimento (C-001).

O frontend roda em outra porta do loopback (Vite). A API precisa responder ao
preflight dessas origens sem liberar origem externa.
"""

from __future__ import annotations

from typing import Any

from jarvis.ui.api import create_app
from jarvis.ui.middlewares import SECURITY_HEADERS


class _ManagerOk:
    def list_sessions(self) -> list[Any]:
        return []


def _app() -> Any:
    return create_app(manager=_ManagerOk(), load_tts=False)


def _preflight(client: Any, origin: str) -> Any:
    return client.options(
        "/api/chat",
        headers={
            "origin": origin,
            "access-control-request-method": "POST",
            "access-control-request-headers": "content-type",
        },
    )


def test_preflight_de_origem_local_recebe_cors(make_client) -> None:
    client = make_client(_app())
    resposta = _preflight(client, "http://localhost:5173")

    assert resposta.status_code == 200
    assert resposta.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "POST" in resposta.headers["access-control-allow-methods"]


def test_preflight_de_127_loopback_em_outra_porta_recebe_cors(make_client) -> None:
    client = make_client(_app())
    resposta = _preflight(client, "http://127.0.0.1:3000")

    assert resposta.status_code == 200
    assert resposta.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"


def test_origem_desconhecida_nao_recebe_cors(make_client) -> None:
    client = make_client(_app())
    resposta = _preflight(client, "http://evil.com")

    assert "access-control-allow-origin" not in resposta.headers


def test_origem_parecida_com_loopback_nao_recebe_cors(make_client) -> None:
    """``localhost.evil.com`` não é loopback só por conter a palavra."""
    client = make_client(_app())
    resposta = _preflight(client, "http://localhost.evil.com")

    assert "access-control-allow-origin" not in resposta.headers


def test_csp_libera_conexoes_do_frontend_local() -> None:
    csp = SECURITY_HEADERS["Content-Security-Policy"]

    for origem in (
        "http://localhost:*",
        "http://127.0.0.1:*",
        "ws://localhost:*",
        "ws://127.0.0.1:*",
    ):
        assert origem in csp
    assert "connect-src 'self'" in csp
