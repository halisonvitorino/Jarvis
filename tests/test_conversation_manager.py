"""Comportamento do ``ConversationManager.chat()``.

Cobre idempotência por ``request_id``, fallback entre provedores, título
automático e o invariante do A-006: um chat grava **duas** linhas em
``messages`` (uma de cada papel), indexa no vetor e **não** escreve
``short_term.json``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.conversation_manager import ConversationManager, IdempotencyConflictError
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.database.connection import open_connection
from jarvis.memory.memory_manager import MemoryManager


class _FakeVectorStore:
    """Substitui o ChromaDB: nada de ``data/chroma`` nos testes."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add_items(self, ids, embeddings, metadatas, documents=None) -> None:
        self.items.append(
            {"ids": ids, "metadatas": metadatas, "documents": documents}
        )

    def search(self, query_embedding, n_results: int = 5, session_id=None, **kwargs) -> dict:
        documentos = [item["documents"][0] for item in self.items]
        return {"documents": [documentos[:n_results]]}


@pytest.fixture
def manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ConversationManager:
    settings = load_settings(
        _env_file=None,
        default_provider="gemini",
        gemini_api_key="test-key",
        nvidia_api_key="test-key",
        omniroute_api_key="test-key",
    )
    conversation = ConversationManager(settings=settings)
    session_manager = SessionManager(database_path=tmp_path / "chat.db")
    conversation.session_manager = session_manager

    memory_manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"), session_manager=session_manager
    )
    memory_manager.vs = _FakeVectorStore()
    monkeypatch.setattr(memory_manager, "_create_embedding", lambda text: [0.1, 0.2])
    conversation.memory_manager = memory_manager
    return conversation


def _fonte_fixa(
    monkeypatch: pytest.MonkeyPatch, resposta: str = "resposta padrão"
) -> list[str]:
    chamadas: list[str] = []

    def _fake(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        chamadas.append(provider)
        return resposta

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", _fake)
    return chamadas


def test_mesmo_request_id_nao_chama_o_provedor_duas_vezes(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas = _fonte_fixa(monkeypatch, "resposta única")
    sessao = manager.create_session("Idempotência")

    primeiro = manager.chat(sessao.id, "olá", request_id="req-1")
    segundo = manager.chat(sessao.id, "olá", request_id="req-1")

    assert chamadas == ["gemini"]
    assert primeiro == segundo
    assert segundo["response"] == "resposta única"


def test_mesmo_request_id_com_outra_mensagem_da_409_equivalente(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fonte_fixa(monkeypatch)
    sessao = manager.create_session("Conflito")

    manager.chat(sessao.id, "primeira", request_id="req-2")

    with pytest.raises(IdempotencyConflictError):
        manager.chat(sessao.id, "segunda", request_id="req-2")


def test_fallback_usa_o_proximo_provedor(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    tentativas: list[str] = []

    def _fake(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        tentativas.append(provider)
        if provider == "gemini":
            raise RuntimeError("gemini fora do ar")
        return "resposta do fallback"

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", _fake)
    sessao = manager.create_session("Fallback")

    resultado = manager.chat(sessao.id, "olá")

    assert resultado["response"] == "resposta do fallback"
    assert tentativas[0] == "gemini"
    assert "nvidia" in tentativas


def test_fallback_entre_modelos_do_mesmo_provedor(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    tentativas: list[tuple[str, str]] = []

    def _fake(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        tentativas.append((provider, model))
        if model == "gemini-1":
            raise RuntimeError("modelo sem cota")
        return "resposta do segundo modelo"

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", _fake)
    manager.model_router.register_model("gemini", "gemini-1,gemini-2")
    sessao = manager.create_session("Fallback de modelo")

    resultado = manager.chat(sessao.id, "olá")

    assert tentativas[:2] == [("gemini", "gemini-1"), ("gemini", "gemini-2")]
    assert resultado["response"] == "resposta do segundo modelo"
    assert resultado["model"] == "gemini-2"


def test_titulo_automatico_so_na_primeira_mensagem(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fonte_fixa(monkeypatch)
    sessao = manager.create_session()

    resultado = manager.chat(sessao.id, "Explique o teorema de Bayes\ncom exemplo")

    assert resultado["title"] == "Explique o teorema de Bayes"

    manager.chat(sessao.id, "Outra mensagem")
    assert manager.get_session(sessao.id).title == "Explique o teorema de Bayes"


def test_chat_grava_duas_linhas_e_exporta_short_term(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Invariante do A-006: histórico só no SQLite, zero ``short_term.json``."""
    _fonte_fixa(monkeypatch)
    sessao = manager.create_session("Persistência")

    manager.chat(sessao.id, "Gosto de Python")

    with open_connection(manager.session_manager.database_path) as conn:
        linhas = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id",
            (sessao.id,),
        ).fetchall()

    assert [linha[0] for linha in linhas] == ["user", "assistant"]
    assert linhas[0][1] == "Gosto de Python"
    assert not (tmp_path / "memory" / "short_term.json").exists()
    assert len(manager.memory_manager.vs.items) == 2
