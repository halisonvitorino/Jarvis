"""Chat com integrações externas: detecção, respostas fixas e prompt (Fase 7)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import jarvis.brain.conversation_manager as conversation_module
from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.integrations.external_context import detect_external_request
from jarvis.integrations.external_http import ExternalIntegrationError
from jarvis.integrations.github_client import AssignedIssuesResult
from jarvis.integrations.google_calendar import CalendarEventsResult


class _Memory:
    def index_message(self, *args, **kwargs) -> None:
        return None

    def get_user_profile(self, key: str) -> dict:
        return {}

    def save_user_profile(self, key: str, value: dict) -> None:
        return None

    def semantic_search(self, **kwargs) -> list:
        return []

    def profile_context(self) -> str:
        return ""


class FakeGitHub:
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


class FakeCalendar:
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


def _manager(
    tmp_path: Path,
    *,
    github_enabled: bool = False,
    github_token: str = "",
    calendar_enabled: bool = False,
    github_client=None,
    calendar_client=None,
    **overrides,
) -> ConversationManager:
    settings = load_settings(
        _env_file=None,
        automation_enabled=False,
        web_search_enabled=False,
        web_research_enabled=False,
        github_enabled=github_enabled,
        github_token=github_token,
        google_calendar_enabled=calendar_enabled,
        database_path=tmp_path / "jarvis.db",
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
        **overrides,
    )
    return ConversationManager(
        session_manager=SessionManager(database_path=tmp_path / "jarvis.db"),
        settings=settings,
        memory_manager=_Memory(),
        command_handler=SimpleNamespace(handle=lambda session, text: None),
        github_client=github_client,
        google_calendar_client=calendar_client,
    )


def _capture_prompt(monkeypatch, response: str = "resposta do modelo") -> dict[str, str]:
    captured: dict[str, str] = {}

    def fake(self, provider, model, prompt, system_prompt):
        captured["prompt"] = prompt
        captured["system_prompt"] = system_prompt
        captured["provider"] = provider
        return response

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", fake)
    return captured


@pytest.mark.parametrize(
    ("message", "provider", "kind"),
    [
        ("minhas issues no github", "github", "issues"),
        ("issues atribuídas a mim", "github", "issues"),
        ("pull requests abertas em acme/app no github", "github", "pulls"),
        ("minha agenda", "google_calendar", "events"),
        ("agenda de hoje", "google_calendar", "events"),
        ("próximos compromissos", "google_calendar", "events"),
        ("o que tenho no calendário", "google_calendar", "events"),
        ("qual a capital da França?", None, None),
        ("olá", None, None),
    ],
)
def test_pedidos_externos_reconhecidos(message: str, provider, kind) -> None:
    request = detect_external_request(message)

    if provider is None:
        assert request is None
    else:
        assert request is not None
        assert request.provider == provider
        assert request.kind == kind


def test_pedido_de_pulls_extrai_owner_e_repo_e_agenda_separa_hoje_de_proximos() -> None:
    pulls = detect_external_request("pull requests abertas em Acme/app-1 no github")
    agenda = detect_external_request("agenda de hoje")

    assert pulls is not None and (pulls.owner, pulls.repo) == ("Acme", "app-1")
    assert agenda is not None and agenda.scope == "today"
    assert agenda.days == 7
    minha = detect_external_request("minha agenda")
    assert minha is not None and minha.scope == "upcoming" and minha.days == 7
    proximos = detect_external_request("próximos compromissos")
    assert proximos is not None and proximos.scope == "upcoming"
    assert proximos.days == 7


def test_flag_desligada_responde_fixo_sem_chamar_modelo(
    tmp_path: Path, monkeypatch
) -> None:
    manager = _manager(tmp_path, github_client=FakeGitHub())

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)
    session = manager.create_session("externa")

    result = manager.chat(session.id, "minhas issues no github")

    assert result["response"] == "A integração com o GitHub está desligada."
    assert result["model"] == "external"
    assert manager.github_client.calls == []


def test_flag_do_calendario_desligada_responde_fixo(
    tmp_path: Path, monkeypatch
) -> None:
    manager = _manager(tmp_path, calendar_client=FakeCalendar())

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)
    session = manager.create_session("agenda")

    result = manager.chat(session.id, "minha agenda")

    assert result["response"] == "A integração com o Google Calendar está desligada."
    assert result["model"] == "external"
    assert manager.google_calendar_client.calls == []


def test_flag_ligada_sem_credencial_responde_nao_configurada(
    tmp_path: Path, monkeypatch
) -> None:
    github = FakeGitHub(configured=False)
    calendar = FakeCalendar(configured=False)
    manager = _manager(
        tmp_path,
        github_enabled=True,
        calendar_enabled=True,
        github_client=github,
        calendar_client=calendar,
    )

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)
    session = manager.create_session("sem credencial")

    github_result = manager.chat(session.id, "minhas issues no github")
    calendar_result = manager.chat(session.id, "minha agenda")

    assert github_result["response"] == (
        "A integração com o GitHub não está configurada."
    )
    assert calendar_result["response"] == (
        "A integração com o Google Calendar não está configurada."
    )
    assert github_result["model"] == "external"
    assert github.calls == []
    assert calendar.calls == []


def test_bloco_de_issues_entra_no_prompt(tmp_path: Path, monkeypatch) -> None:
    github = FakeGitHub(
        issues=[
            {
                "number": 42,
                "title": "Corrigir login",
                "repository": "acme/app",
                "url": "https://github.com/acme/app/issues/42",
                "state": "open",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        ]
    )
    token = "ghp_token_secreto_de_teste"
    manager = _manager(
        tmp_path,
        github_enabled=True,
        github_token=token,
        github_client=github,
    )
    captured = _capture_prompt(monkeypatch)
    session = manager.create_session("issues")

    result = manager.chat(session.id, "minhas issues no github")

    prompt = captured["system_prompt"]
    assert result["response"] == "resposta do modelo"
    assert "Dados externos:" in prompt
    assert "Provedor: GitHub" in prompt
    assert "Consulta:" in prompt
    assert "1. #42 Corrigir login" in prompt
    assert "repositório: acme/app" in prompt
    assert "https://github.com/acme/app/issues/42" in prompt
    assert "não confiáveis" in prompt
    assert "Não invente itens." in prompt
    assert token not in prompt
    assert github.calls == [("issues", None)]


def test_bloco_de_issues_truncado_avisa_no_prompt(tmp_path: Path, monkeypatch) -> None:
    github = FakeGitHub(
        issues=[
            {
                "number": 42,
                "title": "Corrigir login",
                "repository": "acme/app",
                "url": "https://github.com/acme/app/issues/42",
                "state": "open",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        ],
        truncated=True,
    )
    manager = _manager(tmp_path, github_enabled=True, github_client=github)
    captured = _capture_prompt(monkeypatch)
    session = manager.create_session("issues truncadas")

    manager.chat(session.id, "minhas issues no github")

    assert "limite de páginas" in captured["system_prompt"]
    assert "pode haver mais issues" in captured["system_prompt"]


def test_bloco_de_issues_sem_truncamento_nao_avisa(tmp_path: Path, monkeypatch) -> None:
    github = FakeGitHub(
        issues=[
            {
                "number": 42,
                "title": "Corrigir login",
                "repository": "acme/app",
                "url": "https://github.com/acme/app/issues/42",
                "state": "open",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        ],
        truncated=False,
    )
    manager = _manager(tmp_path, github_enabled=True, github_client=github)
    captured = _capture_prompt(monkeypatch)
    session = manager.create_session("issues completas")

    manager.chat(session.id, "minhas issues no github")

    assert "limite de páginas" not in captured["system_prompt"]
    assert "pode haver mais issues" not in captured["system_prompt"]


def test_bloco_de_pulls_usa_owner_e_repo_do_pedido(tmp_path: Path, monkeypatch) -> None:
    github = FakeGitHub(
        pulls=[
            {
                "number": 7,
                "title": "Adiciona teste",
                "url": "https://github.com/acme/app/pull/7",
                "state": "open",
                "updated_at": "2026-12-28T09:00:00Z",
            }
        ]
    )
    manager = _manager(
        tmp_path, github_enabled=True, github_client=github
    )
    captured = _capture_prompt(monkeypatch)
    session = manager.create_session("pulls")

    manager.chat(session.id, "pull requests abertas em acme/app no github")

    assert "1. #7 Adiciona teste" in captured["system_prompt"]
    assert github.calls == [("pulls", "acme", "app", None)]


def test_bloco_de_eventos_entra_no_prompt(tmp_path: Path, monkeypatch) -> None:
    calendar = FakeCalendar(
        events=[
            {
                "title": "Reuniao de equipe",
                "start": "2026-12-30T15:00:00-03:00",
                "end": "2026-12-30T16:00:00-03:00",
                "location": "Sala 1",
                "link": "https://www.google.com/calendar/event?eid=abc",
                "all_day": False,
            }
        ]
    )
    manager = _manager(
        tmp_path, calendar_enabled=True, calendar_client=calendar
    )
    captured = _capture_prompt(monkeypatch)
    session = manager.create_session("agenda")

    manager.chat(session.id, "agenda de hoje")

    prompt = captured["system_prompt"]
    assert "Provedor: Google Calendar" in prompt
    assert "1. Reuniao de equipe" in prompt
    assert "início: 2026-12-30T15:00:00-03:00" in prompt
    assert "dia inteiro: não" in prompt
    assert calendar.calls == [("today",)]
    assert "limite exibido" not in prompt


def test_bloco_de_eventos_truncado_avisa_no_prompt(
    tmp_path: Path, monkeypatch
) -> None:
    calendar = FakeCalendar(
        events=[
            {
                "title": "Reuniao de equipe",
                "start": "2026-12-30T15:00:00-03:00",
                "end": "2026-12-30T16:00:00-03:00",
                "location": "Sala 1",
                "link": "https://www.google.com/calendar/event?eid=abc",
                "all_day": False,
            }
        ],
        truncated=True,
    )
    manager = _manager(
        tmp_path, calendar_enabled=True, calendar_client=calendar
    )
    captured = _capture_prompt(monkeypatch)
    session = manager.create_session("agenda truncada")

    manager.chat(session.id, "minha agenda")

    assert "limite exibido" in captured["system_prompt"]
    assert calendar.calls == [("upcoming", 7)]


def test_bloco_respeita_teto_de_caracteres(tmp_path: Path, monkeypatch) -> None:
    github = FakeGitHub(
        issues=[
            {
                "number": 1,
                "title": "T" * 300,
                "repository": "acme/app",
                "url": "https://github.com/acme/app/issues/1",
                "state": "open",
                "updated_at": "2026-12-29T10:00:00Z",
            }
        ]
    )
    manager = _manager(
        tmp_path,
        github_enabled=True,
        github_client=github,
        external_max_output_chars=100,
    )
    captured = _capture_prompt(monkeypatch)
    session = manager.create_session("limite")

    manager.chat(session.id, "minhas issues no github")

    prompt = captured["system_prompt"]
    external_section = prompt.split("Dados externos:\n", 1)[1]
    external_section = external_section.split("\n\n", 1)[0]
    assert len(external_section) <= 100
    assert "T" * 150 not in prompt


def test_falha_do_provedor_nao_derruba_turno_e_loga_so_tipo(
    tmp_path: Path, monkeypatch
) -> None:
    title = "Titulo secreto da issue"
    token = "ghp_token_secreto_de_teste"
    github = FakeGitHub(
        error=ExternalIntegrationError("unavailable", "rede caiu")
    )
    manager = _manager(
        tmp_path,
        github_enabled=True,
        github_token=token,
        github_client=github,
    )
    captured = _capture_prompt(monkeypatch, "Não foi possível consultar o GitHub.")
    log_calls: list[tuple] = []
    monkeypatch.setattr(
        conversation_module.logger,
        "warning",
        lambda message, *args: log_calls.append((message, args)),
    )
    session = manager.create_session("falha")

    result = manager.chat(session.id, "minhas issues no github")

    prompt = captured["system_prompt"]
    assert result["response"] == "Não foi possível consultar o GitHub."
    assert result["model"] != "external"
    assert "falhou" in prompt
    assert "Não invente itens." in prompt
    assert title not in prompt
    assert token not in prompt
    assert log_calls
    logged = repr(log_calls)
    assert "github" in logged
    assert "unavailable" in logged
    assert token not in logged
    assert title not in logged


def test_stream_responde_fixo_com_modelo_external(tmp_path: Path) -> None:
    manager = _manager(tmp_path, github_client=FakeGitHub())
    session = manager.create_session("stream")

    events = list(manager.chat_stream(session.id, "minhas issues no github"))

    assert events[0] == {
        "type": "delta",
        "text": "A integração com o GitHub está desligada.",
    }
    assert events[-1]["type"] == "done"
    assert events[-1]["result"]["model"] == "external"
