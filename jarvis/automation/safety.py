"""Política de segurança das ações de controle do computador.

Toda ação da Fase 5 passa por esta camada. Ela aplica quatro regras:

1. A automação precisa estar ligada em ``JARVIS_AUTOMATION_ENABLED``.
2. A troca de arquivos fica restrita às pastas permitidas.
3. Programas precisam estar na lista permitida.
4. Ações destrutivas exigem confirmação explícita.

Cada ação é registrada em ``system_events`` e no log da aplicação.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from jarvis.core.config import PROJECT_ROOT, Settings
from jarvis.core.errors import JarvisError
from jarvis.core.logger import get_logger
from jarvis.database.connection import connect
from jarvis.database.events import record_event

logger = get_logger(__name__)

#: Ações de arquivo aceitas pela API.
FILE_ACTIONS = frozenset({"create", "move", "rename", "delete"})
#: Ações de entrada aceitas pela API.
INPUT_ACTIONS = frozenset({"move", "click", "type", "hotkey", "scroll"})
#: Ações de janela aceitas pela API.
WINDOW_ACTIONS = frozenset({"focus", "move"})
#: Ações de navegador aceitas pela API.
BROWSER_ACTIONS = frozenset({"open", "download"})


class AutomationError(Exception):
    """Erro de domínio da automação. ``code`` é estável para o cliente."""

    code = "automation_error"


class AutomationDisabled(AutomationError):
    """A automação está desligada nas configurações."""

    code = "automation_disabled"


class InputDisabled(AutomationError):
    """O controle de mouse e teclado está desligado."""

    code = "input_disabled"


class ConfirmationRequired(AutomationError):
    """A ação destrutiva precisa da confirmação do usuário."""

    code = "confirmation_required"


class PathNotAllowed(AutomationError):
    """O caminho está fora das pastas permitidas."""

    code = "path_not_allowed"


class ProgramNotAllowed(AutomationError):
    """O programa não está na lista permitida."""

    code = "program_not_allowed"


class CapabilityUnavailable(AutomationError):
    """O recurso do sistema operacional ou o pacote opcional não existe."""

    code = "capability_unavailable"


@dataclass(frozen=True)
class SafetyPolicy:
    """Regras de segurança derivadas de ``Settings``."""

    settings: Settings

    def ensure_enabled(self, *, input_control: bool = False) -> None:
        """Recusa a ação quando a automação não está ligada."""
        if not self.settings.automation_enabled:
            raise AutomationDisabled("A automação está desligada nas configurações.")
        if input_control and not self.settings.automation_input_enabled:
            raise InputDisabled(
                "O controle de mouse e teclado está desligado nas configurações."
            )

    def ensure_confirmation(self, confirmed: bool) -> None:
        """Exige confirmação quando a configuração pede."""
        if self.settings.automation_require_confirmation and not confirmed:
            raise ConfirmationRequired("Confirme a ação antes do pedido.")

    def allowed_dirs(self) -> list[Path]:
        """Pastas permitidas, resolvidas contra a raiz do projeto."""
        dirs: list[Path] = []
        for item in self.settings.automation_allowed_dirs:
            base = item if item.is_absolute() else PROJECT_ROOT / item
            dirs.append(base.resolve())
        return dirs

    def resolve_path(self, value: str | Path) -> Path:
        """Resolve o caminho e recusa o que fica fora das pastas permitidas.

        Raises:
            PathNotAllowed: Caminho vazio, inválido ou fora das pastas.
        """
        text = str(value).strip()
        if not text:
            raise PathNotAllowed("O caminho não pode ficar vazio.")
        bases = self.allowed_dirs()
        if not bases:
            raise PathNotAllowed("Nenhuma pasta de automação está permitida.")
        raw = Path(text)
        # Caminho relativo = dentro da primeira pasta permitida.
        candidate = raw.resolve() if raw.is_absolute() else (bases[0] / raw).resolve()

        for base in bases:
            if candidate == base or base in candidate.parents:
                return candidate
        raise PathNotAllowed(
            "O caminho está fora das pastas permitidas: "
            + ", ".join(str(item) for item in self.allowed_dirs())
        )

    def ensure_program(self, program: str) -> str:
        """Recusa programas fora da lista permitida.

        Raises:
            ProgramNotAllowed: Nome vazio ou fora da lista.
        """
        name = Path(program.strip()).name.lower()
        if name.endswith(".exe"):
            name = name[:-4]
        allowed = {item.lower().removesuffix(".exe") for item in self.settings.automation_allowed_programs}
        if not name or name not in allowed:
            raise ProgramNotAllowed(
                f"Programa '{program}' não permitido. Permitidos: "
                + ", ".join(sorted(allowed))
            )
        return name

    def log(self, action: str, detail: str, level: str = "INFO") -> None:
        """Registra a ação no log e em ``system_events``. Nunca levanta erro."""
        logger.info("automação: %s - %s", action, detail)
        try:
            with connect(self.settings.database_path) as connection:
                record_event(connection, level, f"automation.{action}", detail)
        except (JarvisError, sqlite3.Error, OSError) as exc:  # banco é melhor esforço
            logger.warning("Não foi possível registrar o evento de automação (%s).", type(exc).__name__)
