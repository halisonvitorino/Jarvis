"""Comandos de automação em linguagem natural no chat (Fase 5).

O cérebro chama ``AutomationCommands.handle`` antes do provedor de IA. Quando a
mensagem é um comando conhecido, a ação roda pela mesma ``SafetyPolicy`` das
rotas HTTP e a resposta é curta e em português. Quando não é um comando, o
método devolve ``None`` e a conversa segue normal.

Ações destrutivas não rodam direto: ficam pendentes na sessão e só rodam
depois de um "sim" do usuário, como manda
``JARVIS_AUTOMATION_REQUIRE_CONFIRMATION``.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from threading import Lock
from typing import Any, Callable
from urllib.parse import urlparse

from jarvis.automation import browser, files, input_control, processes, windows
from jarvis.automation.safety import AutomationError, SafetyPolicy
from jarvis.core.config import Settings
from jarvis.core.logger import get_logger

logger = get_logger(__name__)

#: Palavras que confirmam a ação pendente. Somente palavras fortes.
_CONFIRM_WORDS = frozenset({"sim", "confirmo", "autorizo"})
#: Tempo de vida da pendência de confirmação no chat, em segundos.
_PENDING_TTL_SECONDS = 120.0
#: Palavras que cancelam a ação pendente.
_CANCEL_WORDS = frozenset({"nao", "n", "cancela", "cancelar", "deixa", "para"})

_SITE = re.compile(r"^(?:abra|abrir|abre|acesse|acessar)\s+(?:o\s+)?site\s+(.+)$")
_LIST_FILES = re.compile(
    r"^(?:liste|listar|mostre|mostrar|veja)\s+(?:os\s+|as\s+)?arquivos?"
    r"(?:\s+(?:em|de|da|do)\s+(.+))?$"
)
_LIST_PROCESSES = re.compile(
    r"^(?:liste|listar|mostre|mostrar|veja)\s+(?:os\s+)?processos$"
)
_LIST_WINDOWS = re.compile(
    r"^(?:liste|listar|mostre|mostrar|veja)\s+(?:as\s+)?janelas$"
)
_OPEN_FOLDER = re.compile(
    r"^(?:abra|abrir|abre|mostre|mostrar|exiba|exibir)\s+"
    r"(?:a\s+|o\s+)?pasta(?:\s+(?:de\s+)?(.+))?$"
)
_OPEN = re.compile(
    r"^(?:abra|abrir|abre|inicie|iniciar|execute|executar|rode|rodar)\s+"
    r"(?:o\s+|a\s+|programa\s+)?(.+)$"
)
_CLOSE = re.compile(r"^(?:feche|fechar|encerre|encerrar)\s+(?:o\s+|a\s+|programa\s+)?(.+)$")
_CREATE = re.compile(
    r"^(?:crie|criar)\s+(?:o\s+|um\s+)?arquivo\s+(\S+)"
    r"(?:\s+com\s+(?:o\s+)?(?:conteudo|texto)\s+(.+))?$"
)
_DELETE = re.compile(r"^(?:apague|apagar|exclua|excluir|delete|deletar)\s+(?:o\s+|a\s+)?(?:arquivo\s+)?(.+)$")
_DOWNLOAD = re.compile(r"^(?:baixe|baixar)\s+(\S+)(?:\s+como\s+(\S+))?$")
_MOUSE_MOVE = re.compile(
    r"^(?:mova|mover)\s+(?:o\s+)?mouse\s+para\s+(-?\d+)\s*[x, ]\s*(-?\d+)$"
)
_CLICK = re.compile(r"^(?:clique|clicar)\s+(?:em\s+)?(-?\d+)\s*[x, ]\s*(-?\d+)$")
_TYPE = re.compile(r"^(?:digite|digitar|escreva|escrever)\s+(.+)$")
_HOTKEY = re.compile(r"^(?:atalho|pressione|pressionar)\s+(.+)$")
_SCROLL = re.compile(r"^(?:role|rolar)\s+(-?\d+)$")
_FOCUS = re.compile(r"^(?:foque|focar|focalize|focalizar)\s+(?:a\s+)?janela\s+(.+)$")


def _normalize(text: str) -> str:
    """Minúsculas, sem acentos e com espaço simples."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip(" .!?")


def _size(value: int) -> str:
    """Tamanho curto e legível."""
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value / (1024 * 1024):.1f} MB"


@dataclass(slots=True)
class PendingAction:
    """Ação que espera confirmação do usuário."""

    description: str
    run: Callable[[], Any]
    expires_at: float = 0.0


class AutomationCommands:
    """Transforma comandos do chat em ações da Fase 5."""

    def __init__(
        self, settings: Settings, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.settings = settings
        self.policy = SafetyPolicy(settings)
        self._clock = clock
        self._pending: dict[str, PendingAction] = {}
        self._lock = Lock()

    # ------------------------------------------------------------------
    # Entrada principal
    # ------------------------------------------------------------------
    def handle(self, session_id: str, message: str) -> str | None:
        """Executa um comando. Devolve ``None`` quando não é comando."""
        if not self.settings.automation_enabled:
            return None
        text = _normalize(message)
        if not text:
            return None

        pending = self._take_pending(session_id)
        if pending is not None:
            if text in _CANCEL_WORDS:
                return "Ação cancelada."
            if self._clock() >= pending.expires_at:
                if text in _CONFIRM_WORDS:
                    return "A confirmação expirou. Repita o comando."
                logger.info("Ação pendente expirada na sessão %s", session_id)
            elif text in _CONFIRM_WORDS:
                return self._run_pending(pending)
            else:
                # Outra mensagem: a ação pendente expira e o texto segue normal.
                logger.info("Ação pendente descartada na sessão %s", session_id)

        try:
            return self._dispatch(session_id, text)
        except AutomationError as exc:
            return str(exc)
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Comando de automação falhou (%s).", type(exc).__name__)
            return f"Não consegui fazer isso: {exc}"

    # ------------------------------------------------------------------
    # Pendências
    # ------------------------------------------------------------------
    def _take_pending(self, session_id: str) -> PendingAction | None:
        with self._lock:
            return self._pending.pop(session_id, None)

    def _ask(
        self, session_id: str, description: str, run: Callable[[], Any]
    ) -> str:
        """Guarda a ação e devolve o pedido de confirmação."""
        if not self.settings.automation_require_confirmation:
            return self._run_pending(PendingAction(description, run))
        expires_at = self._clock() + _PENDING_TTL_SECONDS
        with self._lock:
            self._pending[session_id] = PendingAction(description, run, expires_at)
        sentence = description[:1].upper() + description[1:]
        return f"{sentence}. Responda 'sim' para confirmar."

    @staticmethod
    def _run_pending(pending: PendingAction) -> str:
        try:
            pending.run()
        except AutomationError as exc:
            return str(exc)
        except (OSError, ValueError, TypeError) as exc:
            return f"Não consegui fazer isso: {exc}"
        return f"Feito: {pending.description}."

    # ------------------------------------------------------------------
    # Comandos
    # ------------------------------------------------------------------
    def _dispatch(self, session_id: str, text: str) -> str | None:
        match = _SITE.match(text)
        if match:
            result = browser.open_site(match.group(1).strip(), self.policy)
            return f"Abri o site {result['url']}."

        match = _LIST_FILES.match(text)
        if match:
            return self._list_files(match.group(1))

        if _LIST_PROCESSES.match(text):
            items = processes.list_processes(limit=20)
            if not items:
                return "Nenhum processo encontrado."
            lines = [f"- {item['name']} (PID {item['pid']})" for item in items]
            return "Processos:\n" + "\n".join(lines)

        if _LIST_WINDOWS.match(text):
            items = windows.list_windows(self.policy)["windows"]
            if not items:
                return "Nenhuma janela aberta."
            lines = [f"- {item['title']}" for item in items[:20]]
            return "Janelas:\n" + "\n".join(lines)

        match = _FOCUS.match(text)
        if match:
            return self._focus_window(match.group(1).strip())

        match = _CREATE.match(text)
        if match:
            result = files.create_file(
                match.group(1), (match.group(2) or "").strip(), self.policy
            )
            return f"Criei o arquivo {result['path']}."

        match = _DELETE.match(text)
        if match:
            return self._delete_file(session_id, match.group(1).strip())

        match = _DOWNLOAD.match(text)
        if match:
            url = match.group(1).strip()
            name = (match.group(2) or "").strip() or self._filename_from_url(url)
            result = browser.download_file(url, name, self.policy)
            return f"Baixei {result['bytes']} bytes em {result['path']}."

        match = _MOUSE_MOVE.match(text)
        if match:
            result = input_control.move_mouse(
                int(match.group(1)), int(match.group(2)), self.policy
            )
            return f"Movi o mouse para ({result['x']}, {result['y']})."

        match = _CLICK.match(text)
        if match:
            result = input_control.click(
                int(match.group(1)), int(match.group(2)), self.policy
            )
            return f"Cliquei em ({result['x']}, {result['y']})."

        match = _TYPE.match(text)
        if match:
            result = input_control.type_text(match.group(1).strip(), self.policy)
            return f"Digitei {result['characters']} caracteres."

        match = _HOTKEY.match(text)
        if match:
            keys = [item for item in re.split(r"[+\s]+", match.group(1)) if item]
            result = input_control.hotkey(keys, self.policy)
            return f"Pressionei {'+'.join(result['keys'])}."

        match = _SCROLL.match(text)
        if match:
            result = input_control.scroll(int(match.group(1)), self.policy)
            return f"Rolei {result['amount']}."

        match = _OPEN_FOLDER.match(text)
        if match:
            result = files.open_folder((match.group(1) or "").strip(), self.policy)
            return f"Abri a pasta {result['path']}."

        match = _CLOSE.match(text)
        if match:
            return self._close_program(session_id, match.group(1).strip())

        match = _OPEN.match(text)
        if match:
            target = match.group(1).strip()
            if self._looks_like_url(target):
                result = browser.open_site(target, self.policy)
                return f"Abri o site {result['url']}."
            result = processes.open_program(target, self.policy)
            return f"Abri o {result['program']}."

        return None

    # ------------------------------------------------------------------
    # Auxiliares
    # ------------------------------------------------------------------
    def _list_files(self, path: str | None) -> str:
        result = files.list_directory(path or ".", self.policy)
        entries = result["entries"]
        if not entries:
            return f"A pasta {result['path']} está vazia."
        lines = [
            f"- {item['name']} (pasta)" if item["is_dir"] else f"- {item['name']} ({_size(item['size'])})"
            for item in entries
        ]
        return f"Arquivos em {result['path']}:\n" + "\n".join(lines)

    def _focus_window(self, query: str) -> str:
        wanted = _normalize(query)
        items = windows.list_windows(self.policy)["windows"]
        for item in items:
            if wanted in _normalize(item["title"]):
                windows.focus_window(item["id"], self.policy)
                return f"Foquei a janela {item['title']}."
        return f"Nenhuma janela com o título '{query}'."

    @staticmethod
    def _process_key(raw_name: str) -> str:
        """Nome normalizado do processo, sem sufixo .exe/.com."""
        text = _normalize(raw_name)
        for extension in (".exe", ".com"):
            if text.endswith(extension):
                text = text[: -len(extension)]
                break
        return text

    def _close_program(self, session_id: str, name: str) -> str:
        # O nome pedido precisa passar pela allowlist/apelido: programa fora
        # dela nunca vira alvo, e correspondência é exata (sem substring).
        program = self.policy.ensure_program(_normalize(name))
        wanted = self._process_key(program)
        # A lista precisa varrer todos os processos: o programa pedido pode
        # estar depois dos primeiros 200.
        matches = [
            item
            for item in processes.list_processes(limit=1000)
            if self._process_key(str(item["name"])) == wanted
        ]
        if not matches:
            return f"Não encontrei o processo '{name}'."
        if len(matches) > 1:
            pids = ", ".join(str(int(item["pid"])) for item in matches)
            return (
                f"Há vários processos {program} abertos (PIDs: {pids}). "
                "Informe o PID exato para fechar."
            )
        pid = int(matches[0]["pid"])
        description = f"fechar o {program} (PID {pid})"
        return self._ask(
            session_id,
            description,
            lambda: processes.close_program(pid, self.policy, confirm=True),
        )

    def _delete_file(self, session_id: str, path: str) -> str:
        target = self.policy.resolve_path(path)
        if not target.exists():
            return f"O arquivo {path} não existe."
        description = f"apagar {target.name}"
        return self._ask(
            session_id,
            description,
            lambda: files.delete_path(path, self.policy, confirm=True),
        )

    @staticmethod
    def _looks_like_url(text: str) -> bool:
        parsed = urlparse(text)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    @staticmethod
    def _filename_from_url(url: str) -> str:
        name = urlparse(url).path.rsplit("/", 1)[-1]
        if not name or "." not in name:
            raise ValueError("Informe o nome do arquivo com 'como <nome>'.")
        return name
