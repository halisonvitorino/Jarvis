"""Cliente do Google Calendar: token em memória, eventos e campos (Fase 7)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from jarvis.core.config import load_settings
from jarvis.integrations.external_http import ExternalIntegrationError
from jarvis.integrations.google_calendar import GoogleCalendarClient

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
    assert query["maxResults"] == ["5"]
    assert query["timeMin"] == ["2026-12-30T12:00:00-03:00"]
    assert query["timeMax"] == ["2027-01-02T12:00:00-03:00"]
    assert api_call["headers"]["Authorization"] == f"Bearer {ACCESS}"
    assert len(events) == 2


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

    events = client.list_upcoming_events()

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

    assert len(client.list_upcoming_events()) == 1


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
