"""Cliente somente leitura do Google Calendar (Fase 7).

Troca o refresh token por access token no endpoint de token do Google. O
access token fica só em memória e é renovado quando faltar menos de 60 s para
expirar. Só devolve a lista fechada de campos de evento: sem descrição,
participantes ou anexos.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, time as datetime_time, timedelta
from typing import Any, Callable
from urllib.parse import quote, urlencode

from jarvis.core.config import Settings
from jarvis.integrations.external_http import ExternalHttpClient, ExternalIntegrationError

PROVIDER = "google_calendar"
TOKEN_HOST = "oauth2.googleapis.com"
TOKEN_URL = f"https://{TOKEN_HOST}/token"
CALENDAR_HOST = "www.googleapis.com"
CALENDAR_API_URL = f"https://{CALENDAR_HOST}/calendar/v3/calendars"
ACCESS_TOKEN_MARGIN_SECONDS = 60.0
_CALENDAR_ID_RE = re.compile(
    r"^(?:primary|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})$"
)


@dataclass(frozen=True, slots=True)
class CalendarEventsResult:
    """Resultado da listagem de eventos, com sinal de truncamento."""

    items: list[dict[str, Any]]
    truncated: bool = False


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def _local_now() -> datetime:
    return datetime.now().astimezone()


class GoogleCalendarClient:
    """Lista próximos eventos da agenda, sem escrita."""

    def __init__(
        self,
        settings: Settings,
        *,
        token_http: ExternalHttpClient | None = None,
        api_http: ExternalHttpClient | None = None,
        monotonic: Callable[[], float] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._client_id = str(getattr(settings, "google_client_id", "") or "").strip()
        self._client_secret = str(
            getattr(settings, "google_client_secret", "") or ""
        ).strip()
        self._refresh_token = str(
            getattr(settings, "google_refresh_token", "") or ""
        ).strip()
        self._calendar_id = str(
            getattr(settings, "google_calendar_id", "primary") or ""
        ).strip()
        self._timeout = float(getattr(settings, "external_timeout_seconds", 10.0))
        self._max_items = int(getattr(settings, "external_max_items", 5))
        self._max_bytes = int(
            getattr(settings, "external_max_response_bytes", 262144)
        )
        self._token_http = token_http or ExternalHttpClient({TOKEN_HOST})
        self._api_http = api_http or ExternalHttpClient({CALENDAR_HOST})
        self._monotonic = monotonic or time.monotonic
        self._now = now or _local_now
        self._access_token = ""
        self._expires_at = 0.0

    @property
    def enabled(self) -> bool:
        return bool(getattr(self._settings, "google_calendar_enabled", False))

    @property
    def configured(self) -> bool:
        return bool(self._client_id and self._client_secret and self._refresh_token)

    def status(self) -> dict[str, bool]:
        """Estado sem expor client secret ou refresh token."""
        return {"enabled": self.enabled, "configured": self.configured}

    def list_upcoming_events(self, days: int = 7) -> CalendarEventsResult:
        """Lista eventos entre agora e ``days`` dias à frente (janela móvel)."""
        self._ensure_ready()
        if (
            isinstance(days, bool)
            or not isinstance(days, int)
            or days < 1
            or days > 30
        ):
            raise ExternalIntegrationError(
                "invalid_request", "days deve estar entre 1 e 30.", provider=PROVIDER
            )
        self._validate_calendar_id()
        current = self._local_now()
        return self._list_events(current, current + timedelta(days=days))

    def list_today_events(self) -> CalendarEventsResult:
        """Lista eventos do restante do dia civil local, até a próxima meia-noite."""
        self._ensure_ready()
        self._validate_calendar_id()
        current = self._local_now()
        next_midnight = datetime.combine(
            current.date() + timedelta(days=1), datetime_time.min, tzinfo=current.tzinfo
        )
        return self._list_events(current, next_midnight)

    def _local_now(self) -> datetime:
        current = self._now()
        if current.tzinfo is None:
            current = current.astimezone()
        return current

    def _validate_calendar_id(self) -> None:
        if not _CALENDAR_ID_RE.match(self._calendar_id):
            raise ExternalIntegrationError(
                "invalid_request", "calendar_id inválido.", provider=PROVIDER
            )

    def _list_events(
        self, time_min: datetime, time_max: datetime
    ) -> CalendarEventsResult:
        """Consulta eventos na janela dada e sinaliza truncamento."""
        token = self._access()
        start = time_min.isoformat(timespec="seconds")
        end = time_max.isoformat(timespec="seconds")
        params = urlencode(
            {
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": self._max_items + 1,
                "timeMin": start,
                "timeMax": end,
            }
        )
        url = (
            f"{CALENDAR_API_URL}/{quote(self._calendar_id, safe='')}/events?{params}"
        )
        payload = self._api_http.request_json(
            "GET",
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            timeout=self._timeout,
            max_bytes=self._max_bytes,
            provider=PROVIDER,
        )
        if not isinstance(payload, dict):
            raise ExternalIntegrationError(
                "invalid_response", "Resposta inválida do Google Calendar.", provider=PROVIDER
            )
        entries = payload.get("items", [])
        if entries is None:
            entries = []
        if not isinstance(entries, list):
            raise ExternalIntegrationError(
                "invalid_response", "Resposta inválida do Google Calendar.", provider=PROVIDER
            )
        items: list[dict[str, Any]] = []
        truncated = bool(str(payload.get("nextPageToken") or "").strip())
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if len(items) >= self._max_items:
                truncated = True
                break
            start_raw = entry.get("start")
            end_raw = entry.get("end")
            start_data = start_raw if isinstance(start_raw, dict) else {}
            end_data = end_raw if isinstance(end_raw, dict) else {}
            all_day = "date" in start_data
            items.append(
                {
                    "title": _text(entry.get("summary")),
                    "start": _text(start_data.get("dateTime") or start_data.get("date")),
                    "end": _text(end_data.get("dateTime") or end_data.get("date")),
                    "location": _text(entry.get("location")),
                    "link": _text(entry.get("htmlLink")),
                    "all_day": all_day,
                }
            )
        return CalendarEventsResult(items=items, truncated=truncated)

    def _ensure_ready(self) -> None:
        if not self.enabled:
            raise ExternalIntegrationError(
                "disabled",
                "A integração com o Google Calendar está desligada.",
                provider=PROVIDER,
            )
        if not self.configured:
            raise ExternalIntegrationError(
                "not_configured",
                "A integração com o Google Calendar não está configurada.",
                provider=PROVIDER,
            )

    def _access(self) -> str:
        if self._access_token and (
            self._monotonic() < self._expires_at - ACCESS_TOKEN_MARGIN_SECONDS
        ):
            return self._access_token
        body = urlencode(
            {
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "refresh_token": self._refresh_token,
                "grant_type": "refresh_token",
            }
        ).encode("utf-8")
        payload = self._token_http.request_json(
            "POST",
            TOKEN_URL,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            body=body,
            timeout=self._timeout,
            max_bytes=self._max_bytes,
            provider=PROVIDER,
        )
        if not isinstance(payload, dict):
            raise ExternalIntegrationError(
                "invalid_response", "Resposta inválida do provedor de token.", provider=PROVIDER
            )
        token = str(payload.get("access_token") or "").strip()
        if not token:
            raise ExternalIntegrationError(
                "invalid_response", "Resposta sem access token.", provider=PROVIDER
            )
        try:
            expires_in = int(payload.get("expires_in", 3600))
        except (TypeError, ValueError):
            expires_in = 3600
        if expires_in <= 0:
            expires_in = 3600
        self._access_token = token
        self._expires_at = self._monotonic() + expires_in
        return token
