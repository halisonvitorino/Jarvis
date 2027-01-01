"""Middlewares de segurança da API local."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: Limite do corpo HTTP. Cobre uma imagem de 5 MiB em base64 (D-007).
MAX_REQUEST_BODY_BYTES = 8 * 1024 * 1024
ALLOWED_WS_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# O frontend roda em servidor de desenvolvimento (Vite) em outra porta do
# loopback; sem estas origens o CSP bloqueia fetch e WebSocket (C-001).
LOCAL_DEV_ORIGIN_REGEX = r"^https?://(?:localhost|127\.0\.0\.1)(?::\d+)?$"

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; "
        "media-src 'self' blob:; "
        "connect-src 'self' http://localhost:* http://127.0.0.1:* "
        "ws://localhost:* ws://127.0.0.1:*; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def is_local_origin(origin: str | None) -> bool:
    """Aceita somente origem http(s) de loopback (localhost, 127.0.0.1, ::1)."""
    if not origin:
        return False
    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    return (parsed.hostname or "") in ALLOWED_WS_ORIGIN_HOSTS


def is_allowed_ws_origin(origin: str | None) -> bool:
    """Aceita apenas handshakes vindos de páginas locais (A-017)."""
    return is_local_origin(origin)


async def security_headers(request: Request, call_next):  # noqa: ANN001
    """Adiciona os headers de segurança a toda resposta HTTP."""
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                request_size = int(content_length)
            except ValueError:
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "Cabeçalho de tamanho inválido."},
                )
                await response(scope, receive, send)
                return
            if request_size < 0 or request_size > self.max_body_bytes:
                await self._send_too_large(scope, receive, send)
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue

            chunk = message.get("body", b"")
            if len(chunk) > self.max_body_bytes - len(body):
                await self._send_too_large(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        body_sent = False

        async def replay_receive() -> Message:
            nonlocal body_sent
            if body_sent:
                return await receive()
            body_sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay_receive, send)

    async def _send_too_large(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            status_code=413,
            content={"detail": "O corpo da solicitação excede o limite permitido."},
        )
        await response(scope, receive, send)


class LoopbackClientMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        try:
            is_loopback = bool(client and ipaddress.ip_address(client[0]).is_loopback)
        except ValueError:
            is_loopback = False
        if not is_loopback:
            response = JSONResponse(
                status_code=403,
                content={"detail": "A API aceita apenas conexões locais."},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
