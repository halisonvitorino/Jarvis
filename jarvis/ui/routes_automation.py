"""Rotas HTTP de controle do computador (Fase 5).

As rotas existem sempre. Quando ``JARVIS_AUTOMATION_ENABLED`` está desligada,
elas devolvem 403 com ``automation_disabled``. Cada rota aplica a política de
``jarvis.automation.safety`` e grava um evento em ``system_events``.
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter
from fastapi.responses import JSONResponse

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
from jarvis.ui.schemas import (
    AutomationBrowserRequest,
    AutomationFileRequest,
    AutomationInputRequest,
    AutomationProcessCloseRequest,
    AutomationProcessOpenRequest,
    AutomationWindowRequest,
)

logger = get_logger(__name__)

_ERROR_STATUS = {
    AutomationDisabled.code: 403,
    InputDisabled.code: 403,
    ConfirmationRequired.code: 400,
    PathNotAllowed.code: 422,
    ProgramNotAllowed.code: 422,
    CapabilityUnavailable.code: 503,
}


def _error(exc: AutomationError) -> JSONResponse:
    status = _ERROR_STATUS.get(exc.code, 400)
    return JSONResponse(
        status_code=status,
        content={"error": exc.code, "message": str(exc)},
    )


def _value_error(exc: ValueError) -> JSONResponse:
    return JSONResponse(
        status_code=422, content={"error": "invalid_request", "message": str(exc)}
    )


def build_automation_router(settings: Settings) -> APIRouter:
    """Cria o router de automação com a configuração resolvida."""
    router = APIRouter(prefix="/api/automation")
    policy = SafetyPolicy(settings)

    @router.get("/status")
    def status() -> dict[str, object]:
        return {
            "enabled": settings.automation_enabled,
            "input_enabled": settings.automation_input_enabled,
            "require_confirmation": settings.automation_require_confirmation,
            "allowed_dirs": [str(item) for item in policy.allowed_dirs()],
            "allowed_programs": list(settings.automation_allowed_programs),
            "max_download_bytes": settings.automation_max_download_bytes,
        }

    @router.get("/processes")
    def list_processes() -> object:
        try:
            policy.ensure_enabled()
            return {"processes": processes.list_processes()}
        except AutomationError as exc:
            return _error(exc)
        except (OSError, sqlite3.Error) as exc:
            logger.exception("Falha ao listar processos.")
            return JSONResponse(
                status_code=503,
                content={"error": "capability_unavailable", "message": str(exc)},
            )

    @router.post("/processes/open")
    def open_process(payload: AutomationProcessOpenRequest) -> object:
        try:
            return processes.open_program(
                payload.program, policy, args=payload.args
            )
        except AutomationError as exc:
            return _error(exc)
        except ValueError as exc:
            return _value_error(exc)

    @router.post("/processes/close")
    def close_process(payload: AutomationProcessCloseRequest) -> object:
        try:
            return processes.close_program(
                payload.pid, policy, confirm=payload.confirm
            )
        except AutomationError as exc:
            return _error(exc)
        except ValueError as exc:
            return _value_error(exc)

    @router.post("/files")
    def file_action(payload: AutomationFileRequest) -> object:
        try:
            if payload.action == "create":
                return files.create_file(
                    payload.path,
                    payload.content,
                    policy,
                    overwrite=payload.overwrite,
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
                return files.delete_path(payload.path, policy, confirm=payload.confirm)
            if payload.action == "list":
                return files.list_directory(payload.path, policy)
            raise ValueError(f"Ação de arquivo desconhecida: {payload.action}")
        except AutomationError as exc:
            return _error(exc)
        except (OSError, ValueError) as exc:
            return _value_error(exc) if isinstance(exc, ValueError) else JSONResponse(
                status_code=422, content={"error": "file_error", "message": str(exc)}
            )

    @router.get("/windows")
    def list_windows() -> object:
        try:
            return windows.list_windows(policy)
        except AutomationError as exc:
            return _error(exc)

    @router.post("/windows")
    def window_action(payload: AutomationWindowRequest) -> object:
        try:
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
        except AutomationError as exc:
            return _error(exc)
        except ValueError as exc:
            return _value_error(exc)

    @router.post("/input")
    def input_action(payload: AutomationInputRequest) -> object:
        try:
            return input_control.dispatch(payload.action, payload.model_dump(), policy)
        except AutomationError as exc:
            return _error(exc)
        except (ValueError, TypeError) as exc:
            return _value_error(ValueError(str(exc)))

    @router.post("/browser")
    def browser_action(payload: AutomationBrowserRequest) -> object:
        try:
            if payload.action == "open":
                return browser.open_site(payload.url, policy)
            if payload.action == "download":
                if not payload.filename:
                    raise ValueError("Informe o nome do arquivo.")
                return browser.download_file(payload.url, payload.filename, policy)
            raise ValueError(f"Ação de navegador desconhecida: {payload.action}")
        except AutomationError as exc:
            return _error(exc)
        except ValueError as exc:
            return _value_error(exc)
        except OSError as exc:
            logger.warning("Falha no navegador (%s).", type(exc).__name__)
            return JSONResponse(
                status_code=503,
                content={"error": "capability_unavailable", "message": str(exc)},
            )

    return router
