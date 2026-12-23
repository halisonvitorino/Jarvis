"""Rotas HTTP de controle do computador (Fase 5).

As rotas existem sempre. Quando ``JARVIS_AUTOMATION_ENABLED`` está desligada,
elas devolvem 403 com ``automation_disabled``. Cada rota aplica a política de
``jarvis.automation.safety`` e grava um evento em ``system_events``.

Os erros de domínio viram respostas estáveis:

- ``AutomationDisabled`` e ``InputDisabled``: 403.
- ``ConfirmationRequired``: 400.
- ``PathNotAllowed`` e ``ProgramNotAllowed``: 422.
- ``CapabilityUnavailable``: 503.
"""

from __future__ import annotations

from typing import Any, Callable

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


def _file_action(payload: AutomationFileRequest, policy: SafetyPolicy) -> Any:
    if payload.action == "create":
        return files.create_file(
            payload.path,
            payload.content,
            policy,
            overwrite=payload.overwrite,
            confirm=payload.confirm,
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
    def list_processes() -> Any:
        def run() -> dict[str, object]:
            policy.ensure_enabled()
            return {"processes": processes.list_processes()}

        return _call(run)

    @router.post("/processes/open")
    def open_process(payload: AutomationProcessOpenRequest) -> Any:
        return _call(lambda: processes.open_program(payload.program, policy, args=payload.args))

    @router.post("/processes/close")
    def close_process(payload: AutomationProcessCloseRequest) -> Any:
        return _call(
            lambda: processes.close_program(payload.pid, policy, confirm=payload.confirm)
        )

    @router.post("/files")
    def file_action(payload: AutomationFileRequest) -> Any:
        return _call(lambda: _file_action(payload, policy))

    @router.get("/windows")
    def list_windows() -> Any:
        return _call(lambda: windows.list_windows(policy))

    @router.post("/windows")
    def window_action(payload: AutomationWindowRequest) -> Any:
        return _call(lambda: _window_action(payload, policy))

    @router.post("/input")
    def input_action(payload: AutomationInputRequest) -> Any:
        return _call(
            lambda: input_control.dispatch(payload.action, payload.model_dump(), policy)
        )

    @router.post("/browser")
    def browser_action(payload: AutomationBrowserRequest) -> Any:
        return _call(lambda: _browser_action(payload, policy))

    return router
