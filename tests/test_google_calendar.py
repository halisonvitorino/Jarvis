"""Cliente do Google Calendar: token em memória, eventos e campos (Fase 7)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from jarvis.core.config import load_settings
from jarvis.integrations.external_http import ExternalIntegrationError
from jarvis.integrations.google_calendar import (
    CalendarEventsResult,
    GoogleCalendarClient,
)

FIXTURES = Path(__file__).parent / "fixtures"
SECRET = "client_secret_de_teste"
REFRESH = "refresh_token_de_teste"
ACCESS = "access_token_de_teste"


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _settings(**overrides):
    values = {
        "google_calendar_enabled": True,
        "google_client_id": "client-id",
        "google_client_secret": SECRET,
        "google_refresh_token": REFRESH,
        "google_calendar_id": "primary",
        "external_max_items": 5,
        "external_timeout_seconds": 5.0,
        "external_max_response_bytes": 4096,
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


class Clock:
    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def _now() -> datetime:
    return datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone(timedelta(hours=-3)))


def _token_http() -> FakeHttp:
    return FakeHttp(payload={"access_token": ACCESS, "expires_in": 3600})


def test_troca_refresh_token_e_consulta_eventos() -> None:
    token_http = _token_http()
    api_http = FakeHttp(payload=_fixture("calendar_events.json"))
    client = GoogleCalendarClient(
        _settings(),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    events = client.list_upcoming_events(3)

    token_call = token_http.calls[0]
    assert token_call["method"] == "POST"
    assert token_call["url"] == "https://oauth2.googleapis.com/token"
    body = parse_qs(token_call["body"].decode("utf-8"))
    assert body["grant_type"] == ["refresh_token"]
    assert body["client_id"] == ["client-id"]
    assert body["client_secret"] == [SECRET]
    assert body["refresh_token"] == [REFRESH]
    assert token_call["headers"]["Content-Type"] == "application/x-www-form-urlencoded"

    api_call = api_http.calls[0]
    assert api_call["method"] == "GET"
    parts = urlsplit(str(api_call["url"]))
    assert parts.scheme == "https"
    assert parts.netloc == "www.googleapis.com"
    assert parts.path == "/calendar/v3/calendars/primary/events"
    query = parse_qs(parts.query)
    assert query["singleEvents"] == ["true"]
    assert query["orderBy"] == ["startTime"]
    assert query["maxResults"] == ["6"]
    assert query["timeMin"] == ["2026-12-30T12:00:00-03:00"]
    assert query["timeMax"] == ["2027-01-02T12:00:00-03:00"]
    assert api_call["headers"]["Authorization"] == f"Bearer {ACCESS}"
    assert isinstance(events, CalendarEventsResult)
    assert len(events.items) == 2
    assert events.truncated is False


def test_access_token_fica_em_memoria() -> None:
    token_http = _token_http()
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    client.list_upcoming_events()
    client.list_upcoming_events()

    assert len(token_http.calls) == 1
    assert len(api_http.calls) == 2


def test_token_e_renovado_quando_falta_menos_de_60_segundos() -> None:
    clock = Clock()
    token_http = FakeHttp(payload={"access_token": ACCESS, "expires_in": 3600})
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(),
        token_http=token_http,
        api_http=api_http,
        monotonic=clock,
        now=_now,
    )

    client.list_upcoming_events()
    clock.value = 1000.0 + 3000.0
    client.list_upcoming_events()
    assert len(token_http.calls) == 1

    clock.value = 1000.0 + 3550.0
    client.list_upcoming_events()
    assert len(token_http.calls) == 2


def test_parsing_de_evento_com_data_e_dia_inteiro_com_lista_fechada() -> None:
    api_http = FakeHttp(payload=_fixture("calendar_events.json"))
    client = GoogleCalendarClient(
        _settings(),
        token_http=_token_http(),
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    result = client.list_upcoming_events()
    events = result.items

    assert events[0] == {
        "title": "Reuniao de equipe",
        "start": "2026-12-30T15:00:00-03:00",
        "end": "2026-12-30T16:00:00-03:00",
        "location": "Sala 1",
        "link": "https://www.google.com/calendar/event?eid=abc",
        "all_day": False,
    }
    assert all(
        set(event) == {"title", "start", "end", "location", "link", "all_day"}
        for event in events
    )
    assert events[1]["all_day"] is True
    assert events[1]["start"] == "2026-12-31"
    assert events[1]["location"] == ""
    serialized = json.dumps(events)
    assert "descricao privada" not in serialized
    assert "pessoa@example.com" not in serialized
    assert "a.pdf" not in serialized


def test_eventos_limitados_ao_maximo_de_itens() -> None:
    api_http = FakeHttp(payload=_fixture("calendar_events.json"))
    client = GoogleCalendarClient(
        _settings(external_max_items=1),
        token_http=_token_http(),
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    result = client.list_upcoming_events()

    assert len(result.items) == 1
    assert result.truncated is True


@pytest.mark.parametrize("days", [0, 31, -1, True, "7"])
def test_days_invalido_nao_chama_rede(days) -> None:
    token_http = _token_http()
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_upcoming_events(days)

    assert exc.value.code == "invalid_request"
    assert token_http.calls == []
    assert api_http.calls == []


@pytest.mark.parametrize(
    "calendar_id", ["", "primary/x", "nao-e-email", "a@b", "primary?x=1"]
)
def test_calendar_id_invalido_nao_chama_rede(calendar_id: str) -> None:
    token_http = _token_http()
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(google_calendar_id=calendar_id),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_upcoming_events()

    assert exc.value.code == "invalid_request"
    assert token_http.calls == []
    assert api_http.calls == []


def test_calendar_id_email_valido_e_codificado() -> None:
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(google_calendar_id="dono@example.com"),
        token_http=_token_http(),
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    client.list_upcoming_events()

    assert "/calendar/v3/calendars/dono%40example.com/events" in str(
        api_http.calls[0]["url"]
    )


def test_flag_desligada_da_code_disabled() -> None:
    token_http = _token_http()
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(google_calendar_enabled=False),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_upcoming_events()
    assert exc.value.code == "disabled"
    assert token_http.calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"google_client_id": ""},
        {"google_client_secret": ""},
        {"google_refresh_token": ""},
    ],
)
def test_credencial_ausente_da_code_not_configured(overrides) -> None:
    token_http = _token_http()
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(**overrides),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_upcoming_events()
    assert exc.value.code == "not_configured"
    assert token_http.calls == []
    assert api_http.calls == []


def test_status_nao_expoe_segredos() -> None:
    client = GoogleCalendarClient(
        _settings(),
        token_http=_token_http(),
        api_http=FakeHttp(payload={"items": []}),
    )
    status = json.dumps(client.status())

    assert client.status() == {"enabled": True, "configured": True}
    assert SECRET not in status
    assert REFRESH not in status
    assert ACCESS not in status


def test_falha_na_renovacao_propaga_erro() -> None:
    token_http = FakeHttp(error=ExternalIntegrationError("unauthorized", "recusado"))
    api_http = FakeHttp(payload={"items": []})
    client = GoogleCalendarClient(
        _settings(),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_upcoming_events()
    assert exc.value.code == "unauthorized"
    assert api_http.calls == []


def test_falha_da_api_propaga_erro() -> None:
    api_http = FakeHttp(error=ExternalIntegrationError("rate_limited", "limite"))
    client = GoogleCalendarClient(
        _settings(),
        token_http=_token_http(),
        api_http=api_http,
        monotonic=Clock(),
        now=_now,
    )

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_upcoming_events()
    assert exc.value.code == "rate_limited"


def test_resposta_sem_access_token_vira_invalid_response() -> None:
    token_http = FakeHttp(payload={"token_type": "Bearer"})
    client = GoogleCalendarClient(
        _settings(),
        token_http=token_http,
        api_http=FakeHttp(payload={"items": []}),
        monotonic=Clock(),
        now=_now,
    )

    with pytest.raises(ExternalIntegrationError) as exc:
        client.list_upcoming_events()
    assert exc.value.code == "invalid_response"


_TZ_MINUS_3 = timezone(timedelta(hours=-3))


def _client_at(now_value: datetime, payload, **overrides):
    token_http = _token_http()
    api_http = FakeHttp(payload=payload)
    client = GoogleCalendarClient(
        _settings(**overrides),
        token_http=token_http,
        api_http=api_http,
        monotonic=Clock(),
        now=lambda: now_value,
    )
    return client, api_http, token_http


def _query(api_http: FakeHttp) -> dict[str, list[str]]:
    parts = urlsplit(str(api_http.calls[0]["url"]))
    return parse_qs(parts.query)


def _event(summary: str) -> dict:
    return {
        "summary": summary,
        "start": {"dateTime": "2027-01-01T15:00:00-03:00"},
        "end": {"dateTime": "2027-01-01T16:00:00-03:00"},
    }


def test_hoje_a_tarde_termina_na_proxima_meia_noite_local() -> None:
    now = datetime(2027, 1, 1, 14, 30, 0, tzinfo=_TZ_MINUS_3)
    client, api_http, _ = _client_at(now, {"items": []})

    client.list_today_events()

    query = _query(api_http)
    assert query["timeMin"] == ["2027-01-01T14:30:00-03:00"]
    assert query["timeMax"] == ["2027-01-02T00:00:00-03:00"]


def test_hoje_perto_da_meia_noite_nao_estende_24_horas() -> None:
    now = datetime(2027, 1, 1, 23, 59, 30, tzinfo=_TZ_MINUS_3)
    client, api_http, _ = _client_at(now, {"items": []})

    client.list_today_events()

    query = _query(api_http)
    assert query["timeMin"] == ["2027-01-01T23:59:30-03:00"]
    assert query["timeMax"] == ["2027-01-02T00:00:00-03:00"]


class _TransitionTz(tzinfo):
    """Fuso de teste: -03:00 até 01/01/2027 e -02:00 depois."""

    def utcoffset(self, dt):
        offset = -3 if dt is not None and dt.date() <= date(2027, 1, 1) else -2
        return timedelta(hours=offset)

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "TEST"


def test_hoje_usa_data_civil_local_e_nao_mais_24_horas() -> None:
    now = datetime(2027, 1, 1, 14, 30, 0, tzinfo=_TransitionTz())
    client, api_http, _ = _client_at(now, {"items": []})

    client.list_today_events()

    query = _query(api_http)
    assert query["timeMin"] == ["2027-01-01T14:30:00-03:00"]
    assert query["timeMax"] == ["2027-01-02T00:00:00-02:00"]


def test_truncamento_por_item_extra() -> None:
    now = datetime(2027, 1, 1, 14, 30, 0, tzinfo=_TZ_MINUS_3)
    payload = {"items": [_event("A"), _event("B"), _event("C")]}
    client, api_http, _ = _client_at(
        now, payload, external_max_items=2
    )

    result = client.list_upcoming_events()

    assert _query(api_http)["maxResults"] == ["3"]
    assert [item["title"] for item in result.items] == ["A", "B"]
    assert result.truncated is True


def test_sem_truncamento_no_limite_exato() -> None:
    now = datetime(2027, 1, 1, 14, 30, 0, tzinfo=_TZ_MINUS_3)
    payload = {"items": [_event("A"), _event("B")]}
    client, api_http, _ = _client_at(now, payload, external_max_items=2)

    result = client.list_upcoming_events()

    assert _query(api_http)["maxResults"] == ["3"]
    assert len(result.items) == 2
    assert result.truncated is False


def test_truncamento_por_next_page_token_sem_expor_token() -> None:
    now = datetime(2027, 1, 1, 14, 30, 0, tzinfo=_TZ_MINUS_3)
    payload = {
        "items": [_event("A"), _event("B")],
        "nextPageToken": "token_secreto_de_pagina",
    }
    client, _, _ = _client_at(now, payload, external_max_items=2)

    result = client.list_upcoming_events()

    assert len(result.items) == 2
    assert result.truncated is True
    serialized = json.dumps({"items": result.items, "truncated": result.truncated})
    assert "token_secreto_de_pagina" not in serialized
    assert "nextPageToken" not in serialized


def test_entrada_nao_dict_nao_conta_para_truncamento() -> None:
    now = datetime(2027, 1, 1, 14, 30, 0, tzinfo=_TZ_MINUS_3)
    payload = {"items": [_event("A"), "lixo", _event("B")]}
    client, _, _ = _client_at(now, payload, external_max_items=2)

    result = client.list_upcoming_events()

    assert len(result.items) == 2
    assert result.truncated is False


def test_resultado_nao_expoe_campos_fechados_nem_segredos() -> None:
    now = datetime(2027, 1, 1, 14, 30, 0, tzinfo=_TZ_MINUS_3)
    event = dict(_event("A"))
    event.update(
        {
            "description": "descricao privada",
            "attendees": [{"email": "pessoa@example.com"}],
            "attachments": [{"fileUrl": "https://example.com/a.pdf"}],
        }
    )
    payload = {"items": [event], "nextPageToken": "p1"}
    client, _, _ = _client_at(now, payload, external_max_items=2)

    result = client.list_today_events()
    serialized = json.dumps(
        {"items": result.items, "truncated": result.truncated, "status": client.status()}
    )

    assert result.truncated is True
    for forbidden in (
        "descricao privada",
        "pessoa@example.com",
        "a.pdf",
        "p1",
        "nextPageToken",
        SECRET,
        REFRESH,
        ACCESS,
    ):
        assert forbidden not in serialized
