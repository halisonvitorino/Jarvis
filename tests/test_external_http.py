"""Cliente HTTP externo: host, HTTPS, redirecionamento, prazo e bytes (Fase 7)."""

from __future__ import annotations

import json
import socket
from urllib.error import HTTPError, URLError

import pytest

from jarvis.integrations.external_http import ExternalHttpClient, ExternalIntegrationError

URL = "https://api.github.com/issues"


class FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        content_type: str = "application/json",
        headers: dict[str, str] | None = None,
    ) -> None:
        self._body = body
        self.status = status
        self.headers = {"Content-Type": content_type}
        if headers:
            self.headers.update(headers)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args) -> None:
        return None

    def read(self, limit: int = -1) -> bytes:
        return self._body[:limit] if limit >= 0 else self._body


def _json_response(payload: object) -> FakeResponse:
    return FakeResponse(json.dumps(payload).encode("utf-8"))


def _client(handler, hosts=("api.github.com",)) -> ExternalHttpClient:
    return ExternalHttpClient(hosts, opener=handler)


def test_get_em_host_permitido_devolve_json() -> None:
    seen: dict[str, object] = {}

    def handler(request, timeout=10):
        seen["method"] = request.get_method()
        seen["headers"] = {k.lower(): v for k, v in request.header_items()}
        seen["timeout"] = timeout
        return _json_response({"ok": True})

    payload = _client(handler).request_json("GET", URL, timeout=3.0)

    assert payload == {"ok": True}
    assert seen["method"] == "GET"
    headers = seen["headers"]
    assert isinstance(headers, dict)
    assert headers["user-agent"] == "Jarvis/0.1"
    assert "cookie" not in headers
    assert seen["timeout"] == 3.0


def test_post_envia_corpo() -> None:
    seen: dict[str, object] = {}

    def handler(request, timeout=10):
        seen["body"] = request.data
        seen["method"] = request.get_method()
        return _json_response({"access_token": "x"})

    payload = _client(handler).request_json("POST", URL, body=b"grant_type=x")

    assert payload == {"access_token": "x"}
    assert seen["method"] == "POST"
    assert seen["body"] == b"grant_type=x"


def test_metodo_nao_permitido_e_recusado() -> None:
    client = _client(lambda request, timeout=10: _json_response({}))
    with pytest.raises(ExternalIntegrationError) as exc:
        client.request_json("DELETE", URL)
    assert exc.value.code == "invalid_request"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/issues",
        "http://api.github.com/issues",
        "https://user:senha@api.github.com/issues",
        "https://api.github.com:8443/issues",
        "ftp://api.github.com/issues",
    ],
)
def test_url_recusada_antes_de_qualquer_chamada(url: str) -> None:
    calls: list[str] = []

    def handler(request, timeout=10):
        calls.append(request.full_url)
        return _json_response({})

    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", url)
    assert exc.value.code == "invalid_request"
    assert calls == []


def test_redirecionamento_recusado() -> None:
    handler = lambda request, timeout=10: FakeResponse(  # noqa: E731
        b"", status=302, headers={"Location": "https://api.github.com/outro"}
    )
    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "invalid_response"


def test_redirecionamento_via_http_error_recusado() -> None:
    def handler(request, timeout=10):
        raise HTTPError(URL, 302, "Found", None, None)

    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "invalid_response"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "unauthorized"),
        (403, "unauthorized"),
        (429, "rate_limited"),
        (500, "unavailable"),
        (404, "invalid_response"),
    ],
)
def test_erros_http_mapeados(status: int, code: str) -> None:
    def handler(request, timeout=10):
        raise HTTPError(URL, status, "erro", None, None)

    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == code


def test_timeout_vira_code_timeout() -> None:
    def handler(request, timeout=10):
        raise socket.timeout("lento")

    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "timeout"


def test_url_error_com_timeout_vira_timeout() -> None:
    def handler(request, timeout=10):
        raise URLError(socket.timeout("lento"))

    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "timeout"


def test_falha_de_rede_vira_unavailable() -> None:
    def handler(request, timeout=10):
        raise URLError(OSError("sem rede"))

    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "unavailable"


def test_resposta_acima_do_limite_de_bytes_e_recusada() -> None:
    body = json.dumps({"data": "x" * 200}).encode("utf-8")
    handler = lambda request, timeout=10: FakeResponse(body)  # noqa: E731

    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL, max_bytes=50)
    assert exc.value.code == "invalid_response"


def test_tipo_de_conteudo_nao_json_e_recusado() -> None:
    handler = lambda request, timeout=10: FakeResponse(  # noqa: E731
        b"<html></html>", content_type="text/html"
    )
    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "invalid_response"


def test_json_invalido_e_recusado() -> None:
    handler = lambda request, timeout=10: FakeResponse(b"{nao-json")  # noqa: E731
    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "invalid_response"


def test_json_primitivo_e_recusado() -> None:
    handler = lambda request, timeout=10: FakeResponse(b"\"texto\"")  # noqa: E731
    with pytest.raises(ExternalIntegrationError) as exc:
        _client(handler).request_json("GET", URL)
    assert exc.value.code == "invalid_response"


def test_lista_json_e_aceita() -> None:
    handler = lambda request, timeout=10: _json_response([1, 2])  # noqa: E731
    assert _client(handler).request_json("GET", URL) == [1, 2]
