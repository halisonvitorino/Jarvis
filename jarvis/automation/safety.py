"""Política de segurança das ações de controle do computador.

Toda ação da Fase 5 passa por esta camada. Ela aplica quatro regras:

1. A automação precisa estar ligada em ``JARVIS_AUTOMATION_ENABLED``.
2. A troca de arquivos fica restrita às pastas permitidas.
3. Programas precisam estar na lista permitida e não podem trazer caminho.
4. Ações destrutivas exigem confirmação explícita.

Cada ação é registrada em ``system_events`` e no log da aplicação.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from jarvis.core.config import PROJECT_ROOT, Settings
from jarvis.core.errors import JarvisError
from jarvis.core.logger import get_logger
from jarvis.database.connection import connect
from jarvis.database.events import record_event

logger = get_logger(__name__)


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
    """O programa não está na lista permitida ou traz um caminho."""

    code = "program_not_allowed"


#: Apelidos das pastas do usuário. "" é a pasta pessoal.
FOLDER_ALIASES = {
    "downloads": "Downloads",
    "download": "Downloads",
    "arquivos baixados": "Downloads",
    "documentos": "Documents",
    "documento": "Documents",
    "meus documentos": "Documents",
    "area de trabalho": "Desktop",
    "desktop": "Desktop",
    "imagens": "Pictures",
    "imagem": "Pictures",
    "fotos": "Pictures",
    "musica": "Music",
    "musicas": "Music",
    "videos": "Videos",
    "video": "Videos",
    "pasta pessoal": "",
    "pessoal": "",
    "home": "",
    "usuario": "",
    "perfil": "",
}


def _fold(text: str) -> str:
    """Minúsculas, sem acentos e com espaço simples."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip()


#: Apelidos em português (e nomes comuns) para o executável da lista.
PROGRAM_ALIASES = {
    "calculadora": "calc",
    "bloco de notas": "notepad",
    "bloco de nota": "notepad",
    "notas": "notepad",
    "editor de texto": "notepad",
    "paint": "mspaint",
    "explorador": "explorer",
    "explorador de arquivos": "explorer",
    "gerenciador de tarefas": "taskmgr",
    "painel de controle": "control",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "visual studio code": "code",
    "vscode": "code",
    "navegador edge": "msedge",
    "edge": "msedge",
    "chrome": "chrome",
}


#: Extensões de executável aceitas no nome do programa. Scripts (``.bat``,
#: ``.cmd``, ``.ps1``, ...) e qualquer outra extensão são recusados.
PROGRAM_EXECUTABLE_EXTS = ("exe", "com")

#: Caracteres proibidos no nome do programa: separadores, drive/URL, aspas,
#: crase e metacaracteres de shell.
_PROGRAM_FORBIDDEN_CHARS = frozenset(":/\\;\"'`&|<>^%$")


def _normalize_program(value: str) -> str | None:
    """Normaliza o nome do programa ou devolve ``None`` quando é inválido.

    Aparência de flag (``-`` ou ``/``), caminho, URL, metacaractere de shell,
    caractere de controle e extensão diferente de ``.exe``/``.com`` são
    recusados. Remove somente o sufixo ``.exe`` ou ``.com`` e depois resolve
    o apelido conhecido.
    """
    text = value.strip().lower()
    if not text or text.startswith(("-", "/")):
        return None
    if any(char in _PROGRAM_FORBIDDEN_CHARS for char in text):
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        return None
    last_token = text.rsplit(None, 1)[-1]
    if "." in last_token:
        extension = last_token.rsplit(".", 1)[1]
        if extension not in PROGRAM_EXECUTABLE_EXTS:
            return None
        text = text.removesuffix("." + extension)
    if not text:
        return None
    return PROGRAM_ALIASES.get(text, text)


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
        if not raw.is_absolute() and ".." in re.split(r"[\\/]+", text):
            raise PathNotAllowed("O caminho não pode conter '..'.")
        try:
            if raw.is_absolute():
                candidate = raw.resolve()
            else:
                # Caminho relativo já ancorado na raiz do projeto: usa como
                # está quando cai dentro de uma pasta permitida. Assim
                # ``data/automation/nota.txt`` não duplica a pasta.
                from_root = (PROJECT_ROOT / raw).resolve()
                if any(from_root == base or base in from_root.parents for base in bases):
                    candidate = from_root
                # Caminho relativo simples = dentro da primeira pasta permitida.
                else:
                    candidate = (bases[0] / raw).resolve()
        except (OSError, ValueError) as exc:
            raise PathNotAllowed("O caminho informado não é válido.") from exc

        if any(candidate == base or base in candidate.parents for base in bases):
            return candidate
        raise PathNotAllowed(
            "O caminho está fora das pastas permitidas: "
            + ", ".join(str(item) for item in bases)
        )

    def resolve_folder(self, value: str | Path) -> Path:
        """Resolve uma pasta existente para abrir no explorador.

        Aceita somente os apelidos conhecidos das pastas do usuário
        (downloads, documentos, ...), subpastas desses apelidos e caminhos
        dentro das pastas permitidas. Texto vazio e os apelidos da pasta
        pessoal abrem apenas a raiz da home; uma subpasta arbitrária da home
        não é permitida só por estar dentro dela.

        Raises:
            PathNotAllowed: A pasta não existe ou está fora do permitido.
        """
        home = Path.home().resolve()
        text = str(value).strip().strip('"\'')
        if text.lower().startswith("pasta "):
            text = text[6:].strip()
        filtered = _fold(text)
        if not filtered or filtered in {".", "pasta", "pasta pessoal"}:
            return home

        alias_roots = {
            (home / folder).resolve()
            for folder in set(FOLDER_ALIASES.values())
            if folder
        }
        allowed_bases = [*self.allowed_dirs(), *alias_roots]
        raw = Path(text).expanduser()
        candidates: list[Path] = []

        alias = FOLDER_ALIASES.get(filtered)
        if alias is not None:
            candidates.append(home / alias if alias else home)

        # Apelido com subpasta: "downloads/projeto" ou
        # "documentos\\projeto". O apelido precisa ser o primeiro trecho;
        # o restante continua preso à raiz conhecida pelos testes de base.
        parts = [part for part in re.split(r"[\\/]+", text) if part]
        if len(parts) > 1:
            first_alias = FOLDER_ALIASES.get(_fold(parts[0]))
            if first_alias:
                candidates.append(home / first_alias / Path(*parts[1:]))

        if raw.is_absolute():
            candidates.append(raw)
        else:
            for base in self.allowed_dirs():
                candidates.append(base / raw)
                candidates.append(base.parent / raw)
            candidates.append(PROJECT_ROOT / raw)

        for candidate in candidates:
            try:
                resolved = candidate.resolve()
            except (OSError, ValueError):
                continue
            if not resolved.is_dir():
                continue
            if resolved == home and alias == "":
                return resolved
            if any(
                resolved == base or base in resolved.parents
                for base in allowed_bases
            ):
                return resolved
        raise PathNotAllowed(
            "A pasta não existe ou está fora das pastas permitidas: " + text
        )

    def ensure_program(self, program: str) -> str:
        """Recusa programas fora da lista permitida.

        O nome não pode trazer diretório, caminho, URL, flag, metacaractere
        de shell, aspas, controle nem extensão diferente de ``.exe``/``.com``.
        Entradas inválidas da allowlist são ignoradas, para que ``evil.bat``
        não autorize ``evil``.

        Raises:
            ProgramNotAllowed: Nome inválido ou fora da lista.
        """
        name = _normalize_program(program)
        if name is None:
            raise ProgramNotAllowed(
                f"Programa '{program}' não permitido. Informe só o nome do programa."
            )
        allowed = {
            normalized
            for item in self.settings.automation_allowed_programs
            if (normalized := _normalize_program(item)) is not None
        }
        if name not in allowed:
            raise ProgramNotAllowed(
                f"Programa '{program}' não permitido. "
                "Permitidos: " + ", ".join(sorted(allowed)) + "."
            )
        return name

    def log(self, action: str, detail: str, level: str = "INFO") -> None:
        """Registra a ação no log e em ``system_events``. Nunca levanta erro."""
        logger.info("automação: %s - %s", action, detail)
        try:
            with connect(self.settings.database_path) as connection:
                record_event(connection, level, f"automation.{action}", detail)
        except (JarvisError, sqlite3.Error, OSError) as exc:  # banco é melhor esforço
            logger.warning(
                "Não foi possível registrar o evento de automação (%s).",
                type(exc).__name__,
            )
