"""Rotas HTTP das integrações externas (Fase 7)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarvis.core.config import load_settings
from jarvis.integrations.external_http import ExternalIntegrationError
from jarvis.integrations.github_client import AssignedIssuesResult
from jarvis.integrations.google_calendar import CalendarEventsResult
from jarvis.ui.api import create_app

LOOPBACK = ("127.0.0.1", 50000)


def _settings(tmp_path: Path, **overrides):
    values = {
        "github_enabled": False,
        "github_token": "",
        "google_calendar_enabled": False,
        "google_client_id": "",
        "google_client_secret": "",
        "google_refresh_token": "",
        "database_path": tmp_path / "jarvis.db",
        "log_dir": tmp_path / "logs",
        "data_dir": tmp_path,
    }
    values.update(overrides)
    return load_settings(_env_file=None, **values)


def _client(tmp_path: Path, manager: Any = None, **overrides):
    from fastapi.testclient import TestClient

    settings = _settings(tmp_path, **overrides)
    app = create_app(
        manager=manager if manager is not None else object(),
        settings=settings,
        load_tts=False,
    )
    return TestClient(app, base_url="http://127.0.0.1", client=LOOPBACK)


class FakeGitHubRoute:
    def __init__(
        self,
        *,
        configured: bool = True,
        issues: list[dict[str, Any]] | None = None,
        pulls: list[dict[str, Any]] | None = None,
        error: Exception | None = None,
        truncated: bool = False,
    ) -> None:
        self.configured = configured
        self.issues = issues or []
        self.pulls = pulls or []
        self.error = error
        self.truncated = truncated
        self.calls: list[tuple] = []

    def status(self) -> dict[str, bool]:
        return {"enabled": True, "configured": self.configured}

    def list_assigned_issues(self, limit=None):
        self.calls.append(("issues", limit))
        if self.error is not None:
            raise self.error
        return AssignedIssuesResult(items=list(self.issues), truncated=self.truncated)

    def list_open_pull_requests(self, owner, repo, limit=None):
        self.calls.append(("pulls", owner, repo, limit))
        if self.error is not None:
            raise self.error
        return list(self.pulls)


class FakeCalendarRoute:
    def __init__(
        self,
        *,
        configured: bool = True,
        events: list[dict[str, Any]] | None = None,
        error: Exception | None = None,
        truncated: bool = False,
    ) -> None:
        self.configured = configured
        self.events = events or []
        self.error = error
        self.truncated = truncated
        self.calls: list[tuple] = []

    def status(self) -> dict[str, bool]:
        return {"enabled": True, "configured": self.configured}

    def list_upcoming_events(self, days: int = 7):
        self.calls.append(("upcoming", days))
        if self.error is not None:
            raise self.error
        return CalendarEventsResult(
            items=list(self.events), truncated=self.truncated
        )

    def list_today_events(self):
        self.calls.append(("today",))
        if self.error is not None:
            raise self.error
        return CalendarEventsResult(
            items=list(self.events), truncated=self.truncated
        )


def test_status_com_flags_desligadas_e_limites(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        github_token="ghp_segredo_github",
        google_client_id="id_google",
        google_client_secret="segredo_google",
        google_refresh_token="refresh_google",
    )

    resposta = client.get("/api/integrations/status")

    assert resposta.status_code == 200
    body = resposta.json()
    assert body == {
        "github": {"enabled": False, "configured": True},
        "google_calendar": {"enabled": False, "configured": True},
        "limits": {
            "timeout_seconds": 10.0,
            "max_items": 5,
            "max_output_chars": 4000,
        },
    }
    assert "ghp_segredo_github" not in resposta.text
    assert "segredo_google" not in resposta.text
    assert "refresh_google" not in resposta.text


def test_status_com_credencial_vazia(tmp_path: Path) -> None:
    resposta = _client(tmp_path).get("/api/integrations/status")

    assert resposta.status_code == 200
    assert resposta.json()["github"] == {"enabled": False, "configured": False}
    assert resposta.json()["google_calendar"] == {
        "enabled": False,
        "configured": False,
    }


def test_flag_desligada_devolve_403_nas_rotas_de_dados(tmp_path: Path) -> None:
    client = _client(tmp_path, github_token="x", google_refresh_token="y")

    rotas = [
        "/api/integrations/github/issues",
        "/api/integrations/github/repos/acme/app/pulls",
        "/api/integrations/calendar/events",
    ]
    for rota in rotas:
        resposta = client.get(rota)
        assert resposta.status_code == 403
        assert resposta.json()["error"] == "integration_disabled"


def test_sem_credencial_com_flag_ligada_devolve_503(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        github_enabled=True,
        google_calendar_enabled=True,
        google_client_id="",
    )

    issues = client.get("/api/integrations/github/issues")
    events = client.get("/api/integrations/calendar/events")

    assert issues.status_code == 503
    assert issues.json()["error"] == "integration_not_configured"
    assert events.status_code == 503
    assert events.json()["error"] == "integration_not_configured"


def test_parametros_invalidos_devolvem_422(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        github_enabled=True,
        github_token="x",
        google_calendar_enabled=True,
        google_client_id="id",
        google_client_secret="segredo",
        google_refresh_token="refresh",
    )

    casos = [
        "/api/integrations/github/issues?limit=0",
        "/api/integrations/github/issues?limit=abc",
        "/api/integrations/github/repos/acme/bad%20repo/pulls",
        "/api/integrations/github/repos/acme/app/pulls?limit=99",
        "/api/integrations/calendar/events?days=0",
        "/api/integrations/calendar/events?days=31",
        "/api/integrations/calendar/events?days=abc",
    ]
    for rota in casos:
        resposta = client.get(rota)
        assert resposta.status_code == 422, rota
        assert resposta.json()["error"] == "invalid_request"


def test_calendar_id_invalido_nas_configuracoes_devolve_422(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        google_calendar_enabled=True,
        google_client_id="id",
        google_client_secret="segredo",
        google_refresh_token="refresh",
        google_calendar_id="calendar?x=1",
    )

    resposta = client.get("/api/integrations/calendar/events")

    assert resposta.status_code == 422
    assert resposta.json()["error"] == "invalid_request"


def test_sucesso_de_issues_e_pulls(tmp_path: Path) -> None:
    github = FakeGitHubRoute(
        issues=[
            {
                "number": 1,
                "title": "Corrigir login",
                "repository": "acme/app",
                "url": "https://github.com/acme/app/issues/1",
                "state": "open",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        ],
        pulls=[
            {
                "number": 7,
                "title": "Adiciona teste",
                "url": "https://github.com/acme/app/pull/7",
                "state": "open",
                "updated_at": "2026-12-28T09:00:00Z",
            }
        ],
    )
    manager = SimpleNamespace(github_client=github, google_calendar_client=FakeCalendarRoute())
    client = _client(tmp_path, manager=manager)

    issues = client.get("/api/integrations/github/issues?limit=2")
    pulls = client.get("/api/integrations/github/repos/acme/app/pulls")

    assert issues.status_code == 200
    assert issues.json()["truncated"] is False
    assert issues.json()["items"][0]["number"] == 1
    assert set(issues.json()["items"][0]) == {
        "number",
        "title",
        "repository",
        "url",
        "state",
        "updated_at",
    }
    assert pulls.status_code == 200
    assert set(pulls.json()["items"][0]) == {
        "number",
        "title",
        "url",
        "state",
        "updated_at",
    }
    assert github.calls == [("issues", 2), ("pulls", "acme", "app", None)]


def test_rota_de_issues_propaga_truncamento(tmp_path: Path) -> None:
    github = FakeGitHubRoute(
        issues=[
            {
                "number": 1,
                "title": "Corrigir login",
                "repository": "acme/app",
                "url": "https://github.com/acme/app/issues/1",
                "state": "open",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        ],
        truncated=True,
    )
    manager = SimpleNamespace(github_client=github, google_calendar_client=FakeCalendarRoute())
    client = _client(tmp_path, manager=manager)

    resposta = client.get("/api/integrations/github/issues")

    assert resposta.status_code == 200
    assert resposta.json()["truncated"] is True
    assert resposta.json()["items"][0]["number"] == 1


def test_sucesso_de_eventos(tmp_path: Path) -> None:
    calendar = FakeCalendarRoute(
        events=[
            {
                "title": "Reuniao",
                "start": "2026-12-30T15:00:00-03:00",
                "end": "2026-12-30T16:00:00-03:00",
                "location": "Sala 1",
                "link": "https://www.google.com/calendar/event?eid=abc",
                "all_day": False,
            }
        ]
    )
    manager = SimpleNamespace(github_client=FakeGitHubRoute(), google_calendar_client=calendar)
    client = _client(tmp_path, manager=manager)

    resposta = client.get("/api/integrations/calendar/events?days=3")

    assert resposta.status_code == 200
    assert resposta.json()["items"][0]["title"] == "Reuniao"
    assert resposta.json()["truncated"] is False
    assert set(resposta.json()["items"][0]) == {
        "title",
        "start",
        "end",
        "location",
        "link",
        "all_day",
    }
    assert calendar.calls == [("upcoming", 3)]


def test_rota_de_eventos_scope_e_truncamento(tmp_path: Path) -> None:
    calendar = FakeCalendarRoute(
        events=[
            {
                "title": "Reuniao",
                "start": "2026-12-30T15:00:00-03:00",
                "end": "2026-12-30T16:00:00-03:00",
                "location": "Sala 1",
                "link": "https://www.google.com/calendar/event?eid=abc",
                "all_day": False,
            }
        ],
        truncated=True,
    )
    manager = SimpleNamespace(github_client=FakeGitHubRoute(), google_calendar_client=calendar)
    client = _client(tmp_path, manager=manager)

    padrao = client.get("/api/integrations/calendar/events")
    hoje = client.get("/api/integrations/calendar/events?scope=today")
    upcoming = client.get("/api/integrations/calendar/events?scope=upcoming&days=2")
    days = client.get("/api/integrations/calendar/events?days=4")

    assert padrao.status_code == 200
    assert padrao.json()["truncated"] is True
    assert padrao.json()["items"][0]["title"] == "Reuniao"
    assert hoje.status_code == 200
    assert hoje.json()["truncated"] is True
    assert upcoming.status_code == 200
    assert days.status_code == 200
    assert calendar.calls == [
        ("upcoming", 7),
        ("today",),
        ("upcoming", 2),
        ("upcoming", 4),
    ]


    for rota in (
        "/api/integrations/calendar/events?scope=invalido",
        "/api/integrations/calendar/events?scope=today&days=2",
    ):
        resposta = client.get(rota)
        assert resposta.status_code == 422, rota
        assert resposta.json()["error"] == "invalid_request"


def test_falha_do_provedor_vira_503_sem_detalhe(tmp_path: Path) -> None:
    github = FakeGitHubRoute(
        error=ExternalIntegrationError("unavailable", "detalhe interno")
    )
    calendar = FakeCalendarRoute(
        error=ExternalIntegrationError("timeout", "detalhe interno")
    )
    manager = SimpleNamespace(github_client=github, google_calendar_client=calendar)
    client = _client(tmp_path, manager=manager)

    issues = client.get("/api/integrations/github/issues")
    events = client.get("/api/integrations/calendar/events")

    assert issues.status_code == 503
    assert issues.json()["error"] == "integration_unavailable"
    assert "detalhe interno" not in issues.text
    assert events.status_code == 503
    assert events.json()["error"] == "integration_timeout"


def test_rate_limit_vira_429(tmp_path: Path) -> None:
    github = FakeGitHubRoute(
        error=ExternalIntegrationError("rate_limited", "limite")
    )
    manager = SimpleNamespace(github_client=github, google_calendar_client=FakeCalendarRoute())
    client = _client(tmp_path, manager=manager)

    resposta = client.get("/api/integrations/github/issues")

    assert resposta.status_code == 429
    assert resposta.json()["error"] == "integration_rate_limited"


def test_nao_existe_rota_de_escrita_nas_integracoes(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    settings = _settings(tmp_path)
    app = create_app(manager=object(), settings=settings, load_tts=False)
    client = TestClient(app, base_url="http://127.0.0.1", client=LOOPBACK)

    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith("/api/integrations"):
            methods = set(getattr(route, "methods", set()) or set())
            assert methods <= {"GET", "HEAD"}, (path, methods)

    resposta = client.post("/api/integrations/github/issues")
    assert resposta.status_code == 405
