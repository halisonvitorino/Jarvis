"""Cliente do GitHub: cabeçalhos, parsing, limites e erros (Fase 7)."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.error import HTTPError

import pytest

from jarvis.core.config import load_settings
from jarvis.integrations import github_client as github_module
from jarvis.integrations.external_http import ExternalHttpClient, ExternalIntegrationError
from jarvis.integrations.github_client import GitHubClient

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "ghp_token_secreto_de_teste_123"


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _settings(**overrides):
    values = {
        "github_enabled": True,
        "github_token": TOKEN,
        "github_api_url": "https://api.github.com",
        "external_max_items": 2,
        "external_timeout_seconds": 5.0,
        "external_max_response_bytes": 1024,
    }
    values.update(overrides)
    return load_settings(_env_file=None, **values)


class FakeHttp:
    def __init__(self, payload=None, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls: list[dict[str, object]] = []

    def request_json(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if self.error is not None:
            raise self.error
        return self.payload


def test_headers_token_e_url_das_issues() -> None:
    http = FakeHttp(payload=_fixture("github_issues.json"))
    client = GitHubClient(_settings(), http=http)

    client.list_assigned_issues()

    call = http.calls[0]
    assert call["method"] == "GET"
    assert call["url"].startswith("https://api.github.com/issues?")
    assert "filter=assigned" in call["url"]
    assert "state=open" in call["url"]
    assert "per_page=2" in call["url"]
    headers = call["headers"]
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert headers["Accept"] == "application/vnd.github+json"
    assert headers["X-GitHub-Api-Version"] == "2022-11-28"


def test_issues_usam_lista_fechada_e_ignoram_pull_request() -> None:
    http = FakeHttp(payload=_fixture("github_issues.json"))
    client = GitHubClient(_settings(), http=http)

    items = client.list_assigned_issues()

    assert len(items) == 2
    assert set(items[0]) == {
        "number",
        "title",
        "repository",
        "url",
        "state",
        "updated_at",
    }
    assert items[0] == {
        "number": 42,
        "title": "Corrigir login",
        "repository": "acme/app",
        "url": "https://github.com/acme/app/issues/42",
        "state": "open",
        "updated_at": "2026-12-29T10:00:00Z",
    }
    assert items[1]["repository"] == "acme/outro"
    assert all("PR aberta" not in item["title"] for item in items)


def test_limite_de_itens_cortado_e_limit_explicito() -> None:
    http = FakeHttp(payload=_fixture("github_issues.json"))
    client = GitHubClient(_settings(external_max_items=5), http=http)

    items = client.list_assigned_issues(limit=1)

    assert len(items) == 1
    assert "per_page=1" in http.calls[0]["url"]


@pytest.mark.parametrize("limit", [0, 3, -1, True, "2"])
def test_limit_invalido_nao_chama_rede(limit) -> None:
    http = FakeHttp(payload=[])
    client = GitHubClient(_settings(external_max_items=2), http=http)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_assigned_issues(limit=limit)

    assert exc.value.code == "invalid_request"
    assert http.calls == []


def test_pulls_usa_repositorio_e_campos_fechados() -> None:
    http = FakeHttp(payload=_fixture("github_pulls.json"))
    client = GitHubClient(_settings(), http=http)

    items = client.list_open_pull_requests("acme", "app")

    assert http.calls[0]["url"] == (
        "https://api.github.com/repos/acme/app/pulls?state=open&per_page=2"
    )
    assert len(items) == 2
    assert set(items[0]) == {"number", "title", "url", "state", "updated_at"}
    assert items[0]["title"] == "Adiciona teste"
    assert items[0]["url"] == "https://github.com/acme/app/pull/7"


@pytest.mark.parametrize(
    ("owner", "repo"),
    [("", "app"), ("acme", ""), ("acme/x", "app"), ("acme", "app?x=1"), ("ac me", "app")],
)
def test_owner_ou_repo_invalido_nao_chama_rede(owner: str, repo: str) -> None:
    http = FakeHttp(payload=[])
    client = GitHubClient(_settings(), http=http)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_open_pull_requests(owner, repo)

    assert exc.value.code == "invalid_request"
    assert http.calls == []


def test_flag_desligada_da_code_disabled_sem_rede() -> None:
    http = FakeHttp(payload=[])
    client = GitHubClient(_settings(github_enabled=False), http=http)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_assigned_issues()

    assert exc.value.code == "disabled"
    assert http.calls == []


def test_token_ausente_da_code_not_configured_sem_rede() -> None:
    http = FakeHttp(payload=[])
    client = GitHubClient(_settings(github_token="   "), http=http)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_assigned_issues()

    assert exc.value.code == "not_configured"
    assert http.calls == []


def test_status_nao_expoe_token() -> None:
    client = GitHubClient(_settings(), http=FakeHttp(payload=[]))
    status = client.status()

    assert status == {"enabled": True, "configured": True}
    assert TOKEN not in json.dumps(status)


def test_token_nao_aparece_em_erro() -> None:
    http = FakeHttp(error=ExternalIntegrationError("unauthorized", "recusado"))
    client = GitHubClient(_settings(), http=http)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_assigned_issues()

    assert TOKEN not in str(exc.value)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "unauthorized"),
        (403, "unauthorized"),
        (429, "rate_limited"),
    ],
)
def test_respostas_http_do_provider_mapeadas(status: int, expected: str) -> None:
    def handler(request, timeout=10):
        raise HTTPError(request.full_url, status, "erro", None, None)

    http_client = ExternalHttpClient({"api.github.com"}, opener=handler)
    client = GitHubClient(_settings(), http=http_client)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_assigned_issues()
    assert exc.value.code == expected


def test_resposta_sem_json_vira_invalid_response() -> None:
    class FakeResponse:
        status = 200
        headers = {"Content-Type": "text/html"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit=-1):
            return b"<html></html>"

    http_client = ExternalHttpClient(
        {"api.github.com"}, opener=lambda request, timeout=10: FakeResponse()
    )
    client = GitHubClient(_settings(), http=http_client)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_open_pull_requests("acme", "app")
    assert exc.value.code == "invalid_response"


def test_payload_de_issues_fora_do_formato_vira_invalid_response() -> None:
    http = FakeHttp(payload={"message": "erro"})
    client = GitHubClient(_settings(), http=http)

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_assigned_issues()
    assert exc.value.code == "invalid_response"
    assert github_module.PROVIDER == "github"
