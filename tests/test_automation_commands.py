"""Comandos de automação pelo chat (Fase 5)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.automation import chat
from jarvis.automation.chat import AutomationCommands
from jarvis.automation.safety import CapabilityUnavailable
from jarvis.core.config import load_settings


def _commands(
    tmp_path: Path,
    *,
    enabled: bool = True,
    require_confirmation: bool = True,
    input_enabled: bool = True,
    clock=None,
    programs: list[str] | None = None,
) -> AutomationCommands:
    settings = load_settings(
        _env_file=None,
        automation_enabled=enabled,
        automation_input_enabled=input_enabled,
        automation_require_confirmation=require_confirmation,
        automation_allowed_dirs=[tmp_path / "auto"],
        automation_allowed_programs=programs or ["notepad"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    if clock is None:
        return AutomationCommands(settings)
    return AutomationCommands(settings, clock=clock)


def test_automacao_desligada_nao_intercepta(tmp_path: Path) -> None:
    assert _commands(tmp_path, enabled=False).handle("s1", "abra o notepad") is None


def test_texto_comum_nao_e_comando(tmp_path: Path) -> None:
    assert _commands(tmp_path).handle("s1", "qual a capital da Franca?") is None


def test_abre_programa(tmp_path: Path, monkeypatch) -> None:
    chamadas: list[str] = []

    def fake_open(program: str, policy) -> dict:
        chamadas.append(program)
        return {"program": "notepad", "pid": 42}

    monkeypatch.setattr(chat.processes, "open_program", fake_open)

    assert _commands(tmp_path).handle("s1", "Abra o notepad") == "Abri o notepad."
    assert chamadas == ["notepad"]


def test_lista_arquivos(tmp_path: Path) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    (pasta / "nota.txt").write_text("oi", encoding="utf-8")

    resposta = _commands(tmp_path).handle("s1", "liste os arquivos")

    assert resposta is not None
    assert "nota.txt" in resposta


def test_cria_arquivo_com_conteudo(tmp_path: Path) -> None:
    resposta = _commands(tmp_path).handle("s1", "crie o arquivo nota.txt com conteudo oi")

    assert resposta is not None
    assert (tmp_path / "auto" / "nota.txt").read_text(encoding="utf-8") == "oi"


def test_apagar_pede_confirmacao(tmp_path: Path) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    commands = _commands(tmp_path)

    pedido = commands.handle("s1", "apague o arquivo nota.txt")

    assert pedido is not None and "sim" in pedido
    assert alvo.exists()
    assert commands.handle("s1", "sim") == "Feito: apagar nota.txt."
    assert not alvo.exists()


def test_cancelar_apagar_mantem_arquivo(tmp_path: Path) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    commands = _commands(tmp_path)

    commands.handle("s1", "apague o arquivo nota.txt")

    assert commands.handle("s1", "nao") == "Ação cancelada."
    assert alvo.exists()


def test_fecha_programa_apos_confirmacao(tmp_path: Path, monkeypatch) -> None:
    fechados: list[tuple[int, bool]] = []
    monkeypatch.setattr(
        chat.processes,
        "list_processes",
        lambda limit=200: [{"name": "Notepad.exe", "pid": 9180}],
    )
    monkeypatch.setattr(
        chat.processes,
        "close_program",
        lambda pid, policy, confirm=False: (
            fechados.append((pid, confirm))
            or {"action": "close", "pid": pid, "program": "notepad"}
        ),
    )
    commands = _commands(tmp_path)

    pedido = commands.handle("s1", "feche o notepad")

    assert pedido is not None
    assert "notepad" in pedido and "9180" in pedido
    assert "sim" in pedido
    assert fechados == []
    assert commands.handle("s1", "sim") == "Feito: fechar o notepad (PID 9180)."
    assert fechados == [(9180, True)]


def test_chat_fecha_apelido_com_exato(tmp_path: Path, monkeypatch) -> None:
    fechados: list[tuple[int, bool]] = []
    monkeypatch.setattr(
        chat.processes,
        "list_processes",
        lambda limit=200: [{"name": "Notepad.exe", "pid": 777}],
    )
    monkeypatch.setattr(
        chat.processes,
        "close_program",
        lambda pid, policy, confirm=False: fechados.append((pid, confirm))
        or {"action": "close", "pid": pid, "program": "notepad"},
    )
    commands = _commands(tmp_path)

    pedido = commands.handle("s1", "feche bloco de notas")

    assert pedido is not None and "notepad" in pedido and "777" in pedido
    assert commands.handle("s1", "sim") == "Feito: fechar o notepad (PID 777)."
    assert fechados == [(777, True)]


def test_chat_substring_nao_fecha_outro_processo(
    tmp_path: Path, monkeypatch
) -> None:
    fechados: list[tuple[int, bool]] = []
    monkeypatch.setattr(
        chat.processes,
        "list_processes",
        lambda limit=200: [{"name": "Notepad.exe", "pid": 9180}],
    )
    monkeypatch.setattr(
        chat.processes,
        "close_program",
        lambda pid, policy, confirm=False: fechados.append((pid, confirm))
        or {"pid": pid},
    )
    commands = _commands(tmp_path, programs=["notepad", "note"])

    resposta = commands.handle("s1", "feche note")

    assert resposta == "Não encontrei o processo 'note'."
    assert commands.handle("s1", "sim") is None
    assert fechados == []


def test_chat_ambiguo_lista_pids_e_nao_cria_pendencia(
    tmp_path: Path, monkeypatch
) -> None:
    fechados: list[tuple[int, bool]] = []
    monkeypatch.setattr(
        chat.processes,
        "list_processes",
        lambda limit=200: [
            {"name": "Notepad.exe", "pid": 111},
            {"name": "notepad.exe", "pid": 222},
        ],
    )
    monkeypatch.setattr(
        chat.processes,
        "close_program",
        lambda pid, policy, confirm=False: fechados.append((pid, confirm))
        or {"pid": pid},
    )
    commands = _commands(tmp_path)

    resposta = commands.handle("s1", "feche notepad")

    assert resposta is not None
    assert "111" in resposta and "222" in resposta
    assert "PID" in resposta
    assert "sim" not in resposta
    assert commands.handle("s1", "sim") is None
    assert fechados == []


def test_chat_fora_da_allowlist_nao_vira_alvo(
    tmp_path: Path, monkeypatch
) -> None:
    fechados: list[tuple[int, bool]] = []
    monkeypatch.setattr(
        chat.processes,
        "list_processes",
        lambda limit=200: [{"name": "firefox.exe", "pid": 500}],
    )
    monkeypatch.setattr(
        chat.processes,
        "close_program",
        lambda pid, policy, confirm=False: fechados.append((pid, confirm))
        or {"pid": pid},
    )
    commands = _commands(tmp_path)

    resposta = commands.handle("s1", "feche firefox")

    assert resposta is not None
    assert "não permitido" in resposta
    assert commands.handle("s1", "sim") is None
    assert fechados == []


def test_sim_sem_pendencia_nao_e_comando(tmp_path: Path) -> None:
    assert _commands(tmp_path).handle("s1", "sim") is None


def test_outra_mensagem_descarta_pendencia(tmp_path: Path) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    commands = _commands(tmp_path)

    pedido = commands.handle("s1", "apague o arquivo nota.txt")
    assert pedido is not None and "sim" in pedido

    assert commands.handle("s1", "qual e a capital da Franca?") is None
    assert alvo.exists()
    assert commands.handle("s1", "sim") is None
    assert alvo.exists()


def test_confirmacao_desligada_apaga_na_hora(tmp_path: Path) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    commands = _commands(tmp_path, require_confirmation=False)

    assert commands.handle("s1", "apague o arquivo nota.txt") == "Feito: apagar nota.txt."
    assert not alvo.exists()


def test_fecha_programa_permitido_ausente(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        chat.processes,
        "list_processes",
        lambda limit=200: [{"name": "calc.exe", "pid": 9180}],
    )

    resposta = _commands(tmp_path).handle("s1", "feche o notepad")

    assert resposta == "Não encontrei o processo 'notepad'."


def test_fecha_programa_inexistente_nao_e_allowlist(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        chat.processes,
        "list_processes",
        lambda limit=200: [{"name": "Notepad.exe", "pid": 9180}],
    )

    resposta = _commands(tmp_path).handle("s1", "feche o firefox")

    assert resposta is not None and "não permitido" in resposta


def test_abre_site(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        chat.browser,
        "open_site",
        lambda url, policy: {"url": url},
    )

    assert (
        _commands(tmp_path).handle("s1", "abra o site https://example.com")
        == "Abri o site https://example.com."
    )


def test_erro_de_capacidade_vira_mensagem(tmp_path: Path, monkeypatch) -> None:
    def falhar(program: str, policy) -> dict:
        raise CapabilityUnavailable("Programa não encontrado: notepad")

    monkeypatch.setattr(chat.processes, "open_program", falhar)

    assert (
        _commands(tmp_path).handle("s1", "abra o notepad")
        == "Programa não encontrado: notepad"
    )


class _Memory:
    """Memória mínima para o turno do chat não carregar embeddings."""

    def index_message(self, *args, **kwargs) -> None:
        return None

    def get_user_profile(self, key: str) -> dict:
        return {}

    def save_user_profile(self, key: str, value: dict) -> None:
        return None

    def semantic_search(self, **kwargs) -> list:
        return []

    def profile_context(self) -> str:
        return ""


def test_chat_usa_o_comando_e_nao_o_modelo(tmp_path: Path) -> None:
    from jarvis.brain.conversation_manager import ConversationManager
    from jarvis.brain.session_manager import SessionManager

    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        database_path=tmp_path / "jarvis.db",
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    manager = ConversationManager(
        session_manager=SessionManager(database_path=tmp_path / "jarvis.db"),
        settings=settings,
        memory_manager=_Memory(),
        command_handler=SimpleNamespace(handle=lambda session, text: "Listei 0 arquivos."),
    )
    session = manager.create_session("teste")

    result = manager.chat(session.id, "liste os arquivos")

    assert result["response"] == "Listei 0 arquivos."
    assert result["model"] == "automation"


def test_chat_stream_usa_o_comando(tmp_path: Path) -> None:
    from jarvis.brain.conversation_manager import ConversationManager
    from jarvis.brain.session_manager import SessionManager

    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        database_path=tmp_path / "jarvis.db",
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    manager = ConversationManager(
        session_manager=SessionManager(database_path=tmp_path / "jarvis.db"),
        settings=settings,
        memory_manager=_Memory(),
        command_handler=SimpleNamespace(handle=lambda session, text: "Abri o notepad."),
    )
    session = manager.create_session("teste")

    events = list(manager.chat_stream(session.id, "abra o notepad"))

    assert events == [
        {"type": "delta", "text": "Abri o notepad."},
        {
            "type": "done",
            "result": {
                "session_id": session.id,
                "title": "teste",
                "response": "Abri o notepad.",
                "model": "automation",
            },
        },
    ]


def test_apagar_pede_confirmacao(tmp_path: Path) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    commands = _commands(tmp_path)

    pedido = commands.handle("s1", "apague o arquivo nota.txt")

    assert pedido is not None and "sim" in pedido
    assert alvo.exists()
    assert commands.handle("s1", "sim") == "Feito: apagar nota.txt."
    assert not alvo.exists()


@pytest.mark.parametrize("palavra", ["sim", "confirmo", "autorizo"])
def test_palavras_fortes_confirmam_dentro_do_ttl(
    tmp_path: Path, palavra: str
) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    agora = [1000.0]
    commands = _commands(tmp_path, clock=lambda: agora[0])

    assert commands.handle("s1", "apague o arquivo nota.txt") is not None
    agora[0] += 119.0

    assert commands.handle("s1", palavra) == "Feito: apagar nota.txt."
    assert not alvo.exists()


@pytest.mark.parametrize(
    "palavra", ["ok", "pode", "s", "confirme", "prossiga", "yes"]
)
def test_palavras_fracas_nao_confirmam(tmp_path: Path, palavra: str) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    commands = _commands(tmp_path)

    assert commands.handle("s1", "apague o arquivo nota.txt") is not None

    assert commands.handle("s1", palavra) is None
    assert alvo.exists()
    # A pendência foi descartada; confirmação tardia não executa.
    assert commands.handle("s1", "sim") is None
    assert alvo.exists()


def test_pendencia_expirada_nao_executa_em_120s(tmp_path: Path) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    alvo = pasta / "nota.txt"
    alvo.write_text("oi", encoding="utf-8")
    agora = [1000.0]
    commands = _commands(tmp_path, clock=lambda: agora[0])

    assert commands.handle("s1", "apague o arquivo nota.txt") is not None
    agora[0] += 120.0

    assert commands.handle("s1", "sim") == "A confirmação expirou. Repita o comando."
    assert alvo.exists()
    assert commands.handle("s1", "sim") is None
    assert alvo.exists()


def test_falha_do_interpretador_nao_derruba_o_turno(tmp_path: Path) -> None:
    from jarvis.brain.conversation_manager import ConversationManager

    settings = load_settings(
        _env_file=None,
        database_path=tmp_path / "jarvis.db",
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )

    def explode(session: str, text: str) -> str:
        raise RuntimeError("quebrou")

    manager = ConversationManager(
        settings=settings,
        memory_manager=_Memory(),
        command_handler=SimpleNamespace(handle=explode),
    )

    assert manager._automation_reply("s1", "teste") is None


@pytest.mark.parametrize(
    "mensagem",
    [
        "abra chrome https://exemplo",
        "abra code C:\\projeto",
        "abra chrome exemplo.com",
        "abra notepad --flag",
    ],
)
def test_chat_nao_abre_programa_com_alvo(
    tmp_path: Path, monkeypatch, mensagem: str
) -> None:
    def proibido(*args, **kwargs):
        raise AssertionError("não deveria procurar executável")

    monkeypatch.setattr(chat.processes, "_find_executable", proibido)
    commands = _commands(tmp_path, programs=["notepad", "chrome", "code"])

    resposta = commands.handle("s1", mensagem)

    assert resposta is not None
    assert not resposta.startswith("Abri")
    assert "não permitido" in resposta


def test_chat_abre_apelido_valido(tmp_path: Path, monkeypatch) -> None:
    chamadas: list[str] = []

    def fake_open(program: str, policy) -> dict:
        chamadas.append(policy.ensure_program(program))
        return {"program": "notepad", "pid": 42}

    monkeypatch.setattr(chat.processes, "open_program", fake_open)

    resposta = _commands(tmp_path).handle("s1", "abra bloco de notas")

    assert resposta == "Abri o notepad."
    assert chamadas == ["notepad"]
