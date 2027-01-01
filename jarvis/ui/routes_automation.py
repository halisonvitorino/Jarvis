"""Rotas HTTP de controle do computador (Fase 5).

As rotas exigem token local configurado em ``JARVIS_AUTOMATION_TOKEN`` e
origem local. Sem token configurado, respondem ``503`` com
``automation_token_not_configured``. Token ausente ou errado responde ``401``
com ``automation_unauthorized``. Origem externa responde ``403`` com
``automation_origin_forbidden``.

Quando ``JARVIS_AUTOMATION_ENABLED`` está desligada, as ações devolvem 403 com
``automation_disabled``. Ações destrutivas usam confirmação emitida pelo
servidor (``409`` com ``confirmation_token`` de uso único, curto e vinculado ao
payload exato); o chamador não escolhe ``confirm``.

Os erros de domínio viram respostas estáveis:

- ``AutomationDisabled`` e ``InputDisabled``: 403.
- ``ConfirmationRequired``: 409.
- ``PathNotAllowed`` e ``ProgramNotAllowed``: 422.
- ``CapabilityUnavailable``: 503.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from threading import Lock
from typing import Any, Callable
from urllib.parse import urlparse

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from jarvis.automation import browser, files, input_control, processes, windows
from jarvis.automation.safety import (
    AutomationDisabled,
    AutomationError,
    CapabilityUnavailable,
    ConfirmationRequired,
    InputDisabled,
    PathNotAllowed,
    ProgramNotAllowed,
    SafetyPolicy,
)
from jarvis.core.config import Settings
from jarvis.core.logger import get_logger
from jarvis.ui.middlewares import is_local_origin
from jarvis.ui.schemas import (
    AutomationBrowserRequest,
    AutomationFileRequest,
    AutomationInputRequest,
    AutomationProcessCloseRequest,
    AutomationProcessOpenRequest,
    AutomationWindowRequest,
)

logger = get_logger(__name__)

#: Nome do header que carrega o token local das rotas de automação.
AUTOMATION_TOKEN_HEADER = "X-JARVIS-Automation-Token"
#: Tempo de vida de um token de confirmação, em segundos.
CONFIRMATION_TTL_SECONDS = 60.0
#: Teto de confirmações pendentes em memória.
MAX_PENDING_CONFIRMATIONS = 128

_ERROR_STATUS = {
    AutomationDisabled.code: 403,
    InputDisabled.code: 403,
    ConfirmationRequired.code: 409,
    PathNotAllowed.code: 422,
    ProgramNotAllowed.code: 422,
    CapabilityUnavailable.code: 503,
}

#: Erros de arquivo que são culpa do pedido, não falha do sistema.
_FILE_ERRORS = (
    FileExistsError,
    FileNotFoundError,
    IsADirectoryError,
    NotADirectoryError,
)


def _json(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"error": code, "message": message}
    )


def _call(action: Callable[[], Any]) -> Any:
    """Executa a ação e converte as exceções conhecidas em resposta HTTP."""
    try:
        return action()
    except AutomationError as exc:
        return _json(_ERROR_STATUS.get(exc.code, 400), exc.code, str(exc))
    except _FILE_ERRORS as exc:
        return _json(422, "file_error", str(exc))
    except (ValueError, TypeError) as exc:
        return _json(422, "invalid_request", str(exc))
    except OSError as exc:
        logger.warning("Falha na automação (%s).", type(exc).__name__)
        return _json(503, "capability_unavailable", str(exc))


def _origin_forbidden(request: Request) -> bool:
    """Recusa origem externa e pedido marcado como cross-site pelo navegador."""
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site and fetch_site.strip().lower() == "cross-site":
        return True
    origin = request.headers.get("origin")
    if origin is not None:
        return not is_local_origin(origin)
    referer = request.headers.get("referer")
    if referer:
        return not is_local_origin(referer)
    return False


def _check_access(request: Request, settings: Settings) -> JSONResponse | None:
    """Ordem: origem externa -> token configurado -> token válido."""
    if _origin_forbidden(request):
        return _json(
            403,
            "automation_origin_forbidden",
            "Origem não permitida para a automação.",
        )
    configured = settings.automation_token.strip()
    if not configured:
        return _json(
            503,
            "automation_token_not_configured",
            "Token local da automação não configurado.",
        )
    provided = request.headers.get(AUTOMATION_TOKEN_HEADER) or ""
    if not provided or not secrets.compare_digest(
        provided.encode("utf-8"), configured.encode("utf-8")
    ):
        return _json(
            401,
            "automation_unauthorized",
            "Token de automação ausente ou inválido.",
        )
    return None


class _ConfirmationStore:
    """Tokens de confirmação de uso único, vinculados ao payload e com TTL."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = Lock()
        # hash(token) -> (hash(payload canônico), expires_at)
        self._pending: dict[str, tuple[str, float]] = {}

    def _purge(self) -> None:
        now = self._clock()
        expired = [key for key, (_, expires) in self._pending.items() if expires <= now]
        for key in expired:
            self._pending.pop(key, None)

    def issue(self, payload_digest: str) -> str:
        token = secrets.token_urlsafe(32)
        token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._lock:
            self._purge()
            while len(self._pending) >= MAX_PENDING_CONFIRMATIONS:
                oldest = next(iter(self._pending))
                self._pending.pop(oldest, None)
            self._pending[token_digest] = (
                payload_digest,
                self._clock() + CONFIRMATION_TTL_SECONDS,
            )
        return token

    def consume(self, token: str, payload_digest: str) -> bool:
        token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._lock:
            self._purge()
            entry = self._pending.pop(token_digest, None)
        if entry is None:
            return False
        stored_digest, expires_at = entry
        if expires_at <= self._clock():
            return False
        return secrets.compare_digest(stored_digest, payload_digest)


def _payload_digest(route: str, payload: BaseModel) -> str:
    """Vincula o token à rota e ao payload canônico, sem o próprio token."""
    data = payload.model_dump(exclude={"confirmation_token"})
    canonical = json.dumps(
        {"route": route, "payload": data},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _confirmation_gate(
    store: _ConfirmationStore, route: str, payload: BaseModel
) -> JSONResponse | None:
    """Devolve ``None`` quando o token recebido é válido; senão emite outro."""
    digest = _payload_digest(route, payload)
    token = payload.confirmation_token  # type: ignore[attr-defined]
    if token and store.consume(token, digest):
        return None
    new_token = store.issue(digest)
    return JSONResponse(
        status_code=409,
        content={
            "error": "confirmation_required",
            "message": "Confirme a ação destrutiva para continuar.",
            "confirmation_token": new_token,
            "expires_in_seconds": int(CONFIRMATION_TTL_SECONDS),
        },
    )


def _file_destructive(
    payload: AutomationFileRequest, policy: SafetyPolicy, settings: Settings
) -> bool:
    """Ações destrutivas HTTP de arquivo: delete e create com sobrescrita."""
    if not settings.automation_require_confirmation:
        return False
    if payload.action == "delete":
        return True
    if payload.action == "create" and payload.overwrite:
        return policy.resolve_path(payload.path).exists()
    return False


def _file_action(
    payload: AutomationFileRequest, policy: SafetyPolicy, *, confirmed: bool = False
) -> Any:
    if payload.action == "create":
        return files.create_file(
            payload.path,
            payload.content,
            policy,
            overwrite=payload.overwrite,
            confirm=confirmed,
        )
    if payload.action == "move":
        if not payload.destination:
            raise ValueError("Informe o destino da movimentação.")
        return files.move_path(payload.path, payload.destination, policy)
    if payload.action == "rename":
        if not payload.name:
            raise ValueError("Informe o nome novo.")
        return files.rename_path(payload.path, payload.name, policy)
    if payload.action == "delete":
        return files.delete_path(payload.path, policy, confirm=confirmed)
    if payload.action == "list":
        return files.list_directory(payload.path, policy)
    if payload.action == "open_folder":
        return files.open_folder(payload.path, policy)
    raise ValueError(f"Ação de arquivo desconhecida: {payload.action}")


def _window_action(payload: AutomationWindowRequest, policy: SafetyPolicy) -> Any:
    if payload.action == "focus":
        return windows.focus_window(payload.id, policy)
    if payload.action == "move":
        return windows.move_window(
            payload.id,
            payload.x,
            payload.y,
            payload.width,
            payload.height,
            policy,
        )
    raise ValueError(f"Ação de janela desconhecida: {payload.action}")


def _browser_action(payload: AutomationBrowserRequest, policy: SafetyPolicy) -> Any:
    if payload.action == "open":
        return browser.open_site(payload.url, policy)
    if payload.action == "download":
        if not payload.filename:
            raise ValueError("Informe o nome do arquivo.")
        return browser.download_file(payload.url, payload.filename, policy)
    raise ValueError(f"Ação de navegador desconhecida: {payload.action}")


def build_automation_router(
    settings: Settings, *, clock: Callable[[], float] = time.monotonic
) -> APIRouter:
    """Cria o router de automação com a configuração resolvida."""
    router = APIRouter(prefix="/api/automation")
    policy = SafetyPolicy(settings)
    confirmations = _ConfirmationStore(clock)

    @router.get("/status")
    def status(request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        return {
            "enabled": settings.automation_enabled,
            "input_enabled": settings.automation_input_enabled,
            "require_confirmation": settings.automation_require_confirmation,
            "allowed_dirs": [str(item) for item in policy.allowed_dirs()],
            "allowed_programs": list(settings.automation_allowed_programs),
            "max_download_bytes": settings.automation_max_download_bytes,
        }

    @router.get("/processes")
    def list_processes(request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied

        def run() -> dict[str, object]:
            policy.ensure_enabled()
            return {"processes": processes.list_processes()}

        return _call(run)

    @router.post("/processes/open")
    def open_process(payload: AutomationProcessOpenRequest, request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        return _call(lambda: processes.open_program(payload.program, policy))

    @router.post("/processes/close")
    def close_process(payload: AutomationProcessCloseRequest, request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        blocked = _call(policy.ensure_enabled)
        if blocked is not None:
            return blocked
        # Pré-valida o alvo antes de emitir confirmação: PID inexistente,
        # protegido ou fora da allowlist não recebe token.
        prevalidated = _call(
            lambda: processes.validate_close_target(payload.pid, policy)
        )
        if isinstance(prevalidated, JSONResponse):
            return prevalidated
        if settings.automation_require_confirmation:
            gate = _confirmation_gate(confirmations, "processes.close", payload)
            if gate is not None:
                return gate
        return _call(
            lambda: processes.close_program(payload.pid, policy, confirm=True)
        )

    @router.post("/files")
    def file_action(payload: AutomationFileRequest, request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        try:
            destructive = _file_destructive(payload, policy, settings)
        except AutomationError as exc:
            return _json(_ERROR_STATUS.get(exc.code, 400), exc.code, str(exc))
        if destructive:
            blocked = _call(policy.ensure_enabled)
            if blocked is not None:
                return blocked
            gate = _confirmation_gate(confirmations, "files", payload)
            if gate is not None:
                return gate
            return _call(lambda: _file_action(payload, policy, confirmed=True))
        return _call(lambda: _file_action(payload, policy, confirmed=False))

    @router.get("/windows")
    def list_windows(request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        return _call(lambda: windows.list_windows(policy))

    @router.post("/windows")
    def window_action(payload: AutomationWindowRequest, request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        return _call(lambda: _window_action(payload, policy))

    @router.post("/input")
    def input_action(payload: AutomationInputRequest, request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        return _call(
            lambda: input_control.dispatch(payload.action, payload.model_dump(), policy)
        )

    @router.post("/browser")
    def browser_action(payload: AutomationBrowserRequest, request: Request) -> Any:
        denied = _check_access(request, settings)
        if denied is not None:
            return denied
        return _call(lambda: _browser_action(payload, policy))

    return router
