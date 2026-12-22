"""Testes unitários para o MemoryManager (JARVIS-A-023, atualizados no A-006).

Contrato após A-006:
- o histórico vem do SQLite (SessionManager), não de ``short_term.json``;
- ``index_message``/``update_session_memory`` só indexam no vetor;
- os perfis continuam em ``long_term.json``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.session_manager import SessionManager
from jarvis.memory.memory_manager import PROFILE_KEY, MemoryManager


class _FakeVectorStore:
    """Substitui o ChromaDB para os testes não tocarem em data/chroma."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add_items(self, ids, embeddings, metadatas, documents=None) -> None:
        self.items.append(
            {"ids": ids, "metadatas": metadatas, "documents": documents}
        )

    def search(self, query_embedding, n_results: int = 5, session_id=None, **kwargs) -> dict:
        documents = [item["documents"][0] for item in self.items]
        return {"documents": [documents[:n_results]]}


@pytest.fixture
def memory_manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MemoryManager:
    """MemoryManager com store temporário, SQLite temporário e vetor falso."""
    store_dir = tmp_path / "memory_test"
    session_manager = SessionManager(database_path=tmp_path / "memory_test.db")
    mm = MemoryManager(storage_dir=str(store_dir), session_manager=session_manager)
    mm.vs = _FakeVectorStore()
    monkeypatch.setattr(mm, "_create_embedding", lambda text: [0.1, 0.2, 0.3])
    yield mm
    shutil.rmtree(store_dir, ignore_errors=True)


def test_index_message_nao_cria_short_term(memory_manager: MemoryManager) -> None:
    """Indexar uma mensagem não deve gravar mais em short_term.json."""
    entry = memory_manager.index_message("sess1", "user", "Olá")

    assert entry == {"role": "user", "content": "Olá"}
    assert not (memory_manager.memory.storage_dir / "short_term.json").exists()
    assert len(memory_manager.vs.items) == 1
    metadata = memory_manager.vs.items[0]["metadatas"][0]
    assert metadata["session_id"] == "sess1"
    assert memory_manager.vs.items[0]["documents"] == ["Olá"]


def test_update_session_memory_e_alias_legado_sem_json(memory_manager: MemoryManager) -> None:
    """O método antigo continua funcionando, mas não grava JSON."""
    memory_manager.update_session_memory("sess1", "user", "Olá")

    assert not (memory_manager.memory.storage_dir / "short_term.json").exists()
    assert len(memory_manager.vs.items) == 1


def test_falha_de_embedding_nao_levanta(memory_manager: MemoryManager, monkeypatch) -> None:
    """Falha de embedding não deve derrubar o chat."""

    def _falha(text: str) -> list[float]:
        raise RuntimeError("modelo ausente")

    monkeypatch.setattr(memory_manager, "_create_embedding", _falha)

    entry = memory_manager.index_message("sess1", "user", "Olá")

    assert entry["content"] == "Olá"
    assert memory_manager.vs.items == []


def test_recall_session_le_do_sqlite(memory_manager: MemoryManager) -> None:
    """O histórico deve vir do SessionManager, não de JSON."""
    session = memory_manager.session_manager.create_session("s")
    memory_manager.session_manager.add_message(session.id, "user", "Olá")
    memory_manager.session_manager.add_message(session.id, "assistant", "Oi!")

    assert memory_manager.recall_session(session.id) == ["Olá", "Oi!"]
    assert not (memory_manager.memory.storage_dir / "short_term.json").exists()


def test_search_history_le_do_sqlite_case_insensitive(memory_manager: MemoryManager) -> None:
    session = memory_manager.session_manager.create_session("s")
    memory_manager.session_manager.add_message(session.id, "user", "Gosto de programação em Python")
    memory_manager.session_manager.add_message(session.id, "user", "Gosto de cozinhar massa")

    assert memory_manager.search_history(session.id, "python") == [
        "Gosto de programação em Python"
    ]
    assert memory_manager.search_history(session.id, "   ") == []


def test_get_context_summary_le_do_sqlite(memory_manager: MemoryManager) -> None:
    session = memory_manager.session_manager.create_session("s")
    memory_manager.session_manager.add_message(session.id, "user", "Olá")
    memory_manager.session_manager.add_message(session.id, "assistant", "Oi!")

    summary = memory_manager.get_all_context(session.id)

    assert "user: Olá" in summary
    assert "assistant: Oi!" in summary


def test_sem_session_manager_historico_e_vazio(tmp_path: Path) -> None:
    mm = MemoryManager(storage_dir=str(tmp_path / "sem_db"))
    mm.vs = _FakeVectorStore()
    assert mm.recall_session("qualquer") == []
    assert mm.get_all_context("qualquer") == ""


def test_save_and_get_profile(memory_manager: MemoryManager) -> None:
    """Deve salvar e recuperar o perfil único de longo prazo."""
    profile = memory_manager.save_user_profile(
        PROFILE_KEY, {"nome": "João", "preferencias": ["Python"]}
    )
    assert profile["nome"] == "João"
    assert "Python" in profile["preferencias"]

    # A chave padrão do perfil é sempre ``default``.
    retrieved = memory_manager.get_user_profile()
    assert retrieved["nome"] == "João"
    assert PROFILE_KEY == "default"


def test_semantic_search_returns_content(memory_manager: MemoryManager) -> None:
    """semantic_search deve devolver o conteúdo indexado, não só ids."""
    memory_manager.index_message("s1", "user", "Projeto usa FastAPI")

    resultados = memory_manager.semantic_search(query="FastAPI", n_results=5, session_id="s1")

    assert resultados == ["Projeto usa FastAPI"]


class _ModelAwareVectorStore:
    """Vector store falso com metadados de modelo (B-02)."""

    def __init__(self, model: str | None) -> None:
        self.model = model
        self.items = {
            "ids": ["id1", "id2"],
            "documents": ["Gosto de Python", "Receita de lasanha"],
            "metadatas": [{"session_id": "s1"}, {"session_id": "s1"}],
        }
        self.updated: list[tuple[list[str], list[list[float]]]] = []

    def get_embedding_model(self) -> str | None:
        return self.model

    def set_embedding_model(self, name: str) -> None:
        self.model = name

    def get_all_items(self) -> dict[str, Any]:
        return self.items

    def update_embeddings(self, ids, embeddings) -> None:
        self.updated.append((list(ids), [list(v) for v in embeddings]))

    def count(self) -> int:
        return len(self.items["ids"])


def test_troca_de_modelo_reindexa_sem_perder_documentos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se o modelo mudou, o índice é reindexado e marcado com o novo modelo."""
    mm = MemoryManager(
        storage_dir=str(tmp_path / "mem"), embedding_model="modelo-novo"
    )
    store = _ModelAwareVectorStore("modelo-velho")
    mm.vs = store
    monkeypatch.setattr(
        mm, "_create_embeddings", lambda texts: [[0.1, 0.2] for _ in texts]
    )

    assert mm.sync_embedding_index() == 2

    assert store.model == "modelo-novo"
    assert store.updated == [
        (["id1", "id2"], [[0.1, 0.2], [0.1, 0.2]]),
    ]
    assert store.items["documents"] == ["Gosto de Python", "Receita de lasanha"]

    # Segunda chamada não reindexa de novo.
    assert mm.sync_embedding_index() == 2
    assert len(store.updated) == 1


def test_mesmo_modelo_nao_reindexa(tmp_path: Path) -> None:
    mm = MemoryManager(
        storage_dir=str(tmp_path / "mem"), embedding_model="modelo-atual"
    )
    store = _ModelAwareVectorStore("modelo-atual")
    mm.vs = store

    assert mm.sync_embedding_index() == 2
    assert store.updated == []
