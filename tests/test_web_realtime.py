"""Busca na web e data/hora local no chat."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.prompt_builder import PromptBuilder
from jarvis.brain.realtime import datetime_reply, is_datetime_question, now_context
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.integrations.web_search import (
    WebResult,
    WebSearch,
    extract_search_query,
    format_web_context,
    needs_web_search,
)


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args) -> None:
        return None

    def read(self, limit: int = -1) -> bytes:
        return self._body[:limit] if limit >= 0 else self._body


def _ddg_html() -> bytes:
    return (
        "<html><body><table><tr><td>1.</td><td>"
        "<a rel='nofollow' href='https://ge.globo.com/flamengo/' class='result-link'>"
        "Próximos jogos do <b>Flamengo</b></a>"
        "</td></tr><tr><td></td><td class='result-snippet'>"
        "Veja a agenda de jogos do <b>Flamengo</b>.</td></tr>"
        "<tr><td>2.</td><td>"
        "<a rel='nofollow' href='https://duckduckgo.com/l/?uddg="
        "https%3A%2F%2Fwww.flamengo.com.br%2F' class='result-link'>"
        "Flamengo oficial</a></td></tr>"
        "<tr><td></td><td class='result-snippet'>Site oficial do clube.</td></tr>"
        "</table></body></html>"
    ).encode("utf-8")


def test_web_search_parseia_resultados_do_duckduckgo() -> None:
    seen: dict[str, object] = {}

    def opener(request, timeout=10):
        seen["url"] = request.full_url
        seen["data"] = request.data
        seen["timeout"] = timeout
        return _FakeResponse(_ddg_html())

    search = WebSearch(
        base_url="https://lite.duckduckgo.com/lite/", timeout=7, opener=opener
    )

    results = search.search("jogo do flamengo hoje")

    assert [item.title for item in results] == [
        "Próximos jogos do Flamengo",
        "Flamengo oficial",
    ]
    assert results[0].url == "https://ge.globo.com/flamengo/"
    assert results[0].snippet == "Veja a agenda de jogos do Flamengo."
    assert results[1].url == "https://www.flamengo.com.br/"
    assert seen["url"] == "https://lite.duckduckgo.com/lite/"
    assert b"q=jogo+do+flamengo+hoje" in seen["data"]  # type: ignore[operator]
    assert seen["timeout"] == 7


def test_web_search_falha_de_rede_devolve_vazio() -> None:
    def opener(request, timeout=10):
        raise OSError("sem rede")

    search = WebSearch(opener=opener)

    assert search.search("flamengo") == []


def test_web_search_ignora_consulta_vazia() -> None:
    def opener(request, timeout=10):
        raise AssertionError("não deve chamar a rede")

    assert WebSearch(opener=opener).search("   ") == []


@pytest.mark.parametrize(
    "message",
    [
        "tem jogo do flamengo hoje?",
        "qual o resultado do jogo?",
        "pesquise sobre inteligência artificial",
        "busque na internet notícias de hoje",
        "qual a previsão do tempo para amanhã?",
    ],
)
def test_mensagens_que_precisam_de_busca(message: str) -> None:
    assert needs_web_search(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "qual a capital da França?",
        "escreva um poema sobre o mar",
        "explique o teorema de Bayes",
    ],
)
def test_mensagens_comuns_nao_disparam_busca(message: str) -> None:
    assert needs_web_search(message) is False


def test_extrai_assunto_do_comando_explicito() -> None:
    assert extract_search_query("pesquise sobre jogo do flamengo") == "jogo do flamengo"
    assert extract_search_query("tem jogo do flamengo hoje?") == "tem jogo do flamengo hoje"


def test_contexto_web_para_prompt() -> None:
    results = [WebResult("Título", "https://example.com", "Resumo útil")]
    text = format_web_context("flamengo", results, "23/12/2026 10:00")

    assert "flamengo" in text
    assert "Título" in text
    assert "https://example.com" in text
    assert "Resumo útil" in text
    assert "Informe o domínio ou a URL" in text
    assert "Nenhum resultado" in format_web_context("x", [], "23/12/2026 10:00")


@pytest.mark.parametrize(
    "message",
    [
        "que horas são?",
        "Que horas são agora?",
        "que dia é hoje?",
        "qual a data de hoje",
        "hoje é que dia",
        "qual a hora atual",
        "data e hora",
    ],
)
def test_perguntas_de_data_e_hora(message: str) -> None:
    assert is_datetime_question(message) is True


@pytest.mark.parametrize(
    "message",
    ["que horas abre o mercado?", "qual a data de nascimento do autor?", "que dia foi a prova?"],
)
def test_outras_perguntas_de_tempo_nao_sao_diretas(message: str) -> None:
    assert is_datetime_question(message) is False


def test_resposta_de_data_e_hora_usa_relogio_local() -> None:
    momento = datetime(2026, 12, 23, 14, 35, tzinfo=timezone.utc)

    reply = datetime_reply(momento)
    contexto = now_context(momento)

    assert "14:35" in reply
    assert "23/12/2026" in reply
    assert "quarta-feira" in reply
    assert "23/12/2026" in contexto
    assert "14:35" in contexto


def test_system_prompt_inclui_data_hora_e_busca() -> None:
    prompt = PromptBuilder.build_system_prompt(
        profile="nome: Halison",
        now_text="quarta-feira, 23/12/2026, 14:35 (UTC-03:00)",
        web_context="1. Jogo do Flamengo\nResumo: hoje às 21h",
    )

    assert "Data e hora atuais:" in prompt
    assert "23/12/2026" in prompt
    assert "Resultados da busca na web:" in prompt
    assert "Jogo do Flamengo" in prompt
    assert "Você tem acesso à internet" in prompt
    assert PromptBuilder.build_system_prompt() == PromptBuilder.system_prompt


class _Memory:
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


def _manager(tmp_path: Path, web_search=None) -> ConversationManager:
    settings = load_settings(
        _env_file=None,
        automation_enabled=False,
        database_path=tmp_path / "jarvis.db",
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    return ConversationManager(
        session_manager=SessionManager(database_path=tmp_path / "jarvis.db"),
        settings=settings,
        memory_manager=_Memory(),
        command_handler=SimpleNamespace(handle=lambda session, text: None),
        web_search=web_search,
    )


def test_chat_responde_hora_sem_chamar_o_provedor(
    tmp_path: Path, monkeypatch
) -> None:
    manager = _manager(tmp_path)

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)
    session = manager.create_session("hora")

    result = manager.chat(session.id, "que horas são?")

    assert result["response"].startswith("Agora são ")
    assert "Hoje é" in result["response"]
    assert result["model"] == "relogio"


def test_chat_injeta_resultados_da_busca_no_prompt(
    tmp_path: Path, monkeypatch
) -> None:
    class FakeSearch:
        def __init__(self) -> None:
            self.queries: list[str] = []

        def search(self, query: str) -> list[WebResult]:
            self.queries.append(query)
            return [WebResult("Agenda do Flamengo", "https://ge.globo.com", "Jogo hoje às 21h")]

    captured: dict[str, str] = {}

    def fake(self, provider, model, prompt, system_prompt):
        captured["prompt"] = prompt
        captured["system_prompt"] = system_prompt
        return "O Flamengo joga hoje às 21h."

    search = FakeSearch()
    manager = _manager(tmp_path, web_search=search)
    monkeypatch.setattr(ConversationManager, "_generate_with_provider", fake)
    session = manager.create_session("busca")

    result = manager.chat(session.id, "tem jogo do flamengo hoje?")

    assert result["response"] == "O Flamengo joga hoje às 21h."
    assert search.queries == ["tem jogo do flamengo hoje"]
    assert "Agenda do Flamengo" in captured["system_prompt"]
    assert "Jogo hoje às 21h" in captured["system_prompt"]
    assert "Data e hora atuais:" in captured["system_prompt"]
