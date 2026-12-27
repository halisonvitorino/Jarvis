"""Salvar descobertas de pesquisa web na memória (Fase 6)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.memory.memory_manager import MemoryManager


class FakeVectorStore:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add_items(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict],
        documents: list[str] | None = None,
    ) -> None:
        for index, item_id in enumerate(ids):
            self.items.append(
                {
                    "id": item_id,
                    "embedding": embeddings[index],
                    "metadata": metadatas[index],
                    "document": (documents or [""] * len(ids))[index],
                }
            )

    def search(
        self,
        embedding: list[float],
        n_results: int = 5,
        session_id: str | None = None,
        user_id: str | None = None,
        min_relevance: float | None = None,
        timeout: float | None = None,
    ) -> dict:
        selected = [
            item
            for item in self.items
            if user_id is None or item["metadata"].get("user_id") == user_id
        ][:n_results]
        return {
            "documents": [[item["document"] for item in selected]],
            "metadatas": [[item["metadata"] for item in selected]],
        }


def _memory_manager(tmp_path: Path, monkeypatch) -> tuple[MemoryManager, FakeVectorStore]:
    monkeypatch.setattr(
        MemoryManager, "_create_embedding", lambda self, text: [0.1, 0.2]
    )
    store = FakeVectorStore()
    manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"),
        vector_store=store,
        embedding_model="fake",
    )
    return manager, store


def test_salva_descoberta_no_indice_e_na_memoria(tmp_path: Path, monkeypatch) -> None:
    manager, store = _memory_manager(tmp_path, monkeypatch)

    entry = manager.save_discovery(
        "energia solar",
        "A energia solar cresceu 30% no Brasil.",
        ["https://a.com/x"],
    )

    assert entry["query"] == "energia solar"
    assert entry["sources"] == ["https://a.com/x"]
    assert entry["saved_at"]
    assert len(store.items) == 1
    metadata = store.items[0]["metadata"]
    assert metadata["origin"] == "web"
    assert metadata["role"] == "discovery"
    assert metadata["query"] == "energia solar"
    assert "https://a.com/x" in metadata["sources"]
    assert "A energia solar cresceu 30% no Brasil." in store.items[0]["document"]
    assert manager.memory.recall("web_discoveries")


def test_busca_semantica_recupera_descoberta(tmp_path: Path, monkeypatch) -> None:
    manager, store = _memory_manager(tmp_path, monkeypatch)
    store.add_items(
        ids=["msg-1"],
        embeddings=[[0.3, 0.4]],
        metadatas=[
            {
                "session_id": "sess-1",
                "role": "user",
                "user_id": manager.user_id,
            }
        ],
        documents=["mensagem comum de conversa"],
    )
    manager.save_discovery(
        "energia solar", "Resumo útil sobre energia solar.", ["https://a.com/x"]
    )

    semantic = manager.semantic_search("energia solar", n_results=5)

    assert any("Resumo útil sobre energia solar." in item for item in semantic)


def test_save_discovery_recusa_entrada_vazia(tmp_path: Path, monkeypatch) -> None:
    manager, _ = _memory_manager(tmp_path, monkeypatch)

    with pytest.raises(ValueError):
        manager.save_discovery("energia solar", "   ")
    with pytest.raises(ValueError):
        manager.save_discovery("", "resumo")


class FakeMemory:
    def __init__(self) -> None:
        self.saved: list[dict] = []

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

    def save_discovery(self, query, summary, sources=None, **kwargs) -> dict:
        entry = {"query": query, "summary": summary, "sources": list(sources or [])}
        self.saved.append(entry)
        return entry


def _manager(
    tmp_path: Path, memory: FakeMemory, *, web_save_enabled: bool
) -> ConversationManager:
    settings = load_settings(
        _env_file=None,
        automation_enabled=False,
        web_search_enabled=False,
        web_save_enabled=web_save_enabled,
        database_path=tmp_path / "jarvis.db",
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    return ConversationManager(
        session_manager=SessionManager(database_path=tmp_path / "jarvis.db"),
        settings=settings,
        memory_manager=memory,
        command_handler=SimpleNamespace(handle=lambda session, text: None),
    )


def _session_with_research(manager: ConversationManager):
    session = manager.create_session("pesquisa")
    manager.add_message(session.id, "user", "pesquise sobre energia solar")
    manager.add_message(
        session.id,
        "assistant",
        "A energia solar cresceu no Brasil. Veja https://a.com/x",
    )
    return session


def test_comando_salve_pesquisa_grava_descoberta(tmp_path: Path, monkeypatch) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory, web_save_enabled=True)
    session = _session_with_research(manager)

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)

    result = manager.chat(session.id, "salve essa pesquisa")

    assert result["response"].startswith("Salvei a descoberta")
    assert result["model"] == "web"
    assert len(memory.saved) == 1
    assert memory.saved[0]["query"] == "pesquise sobre energia solar"
    assert "A energia solar cresceu" in memory.saved[0]["summary"]
    assert memory.saved[0]["sources"] == ["https://a.com/x"]


def test_comando_salvar_com_assunto_usa_o_assunto(tmp_path: Path) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory, web_save_enabled=True)
    session = _session_with_research(manager)

    result = manager.chat(
        session.id, "salve o que você encontrou sobre painéis solares"
    )

    assert result["model"] == "web"
    assert memory.saved[0]["query"] == "painéis solares"


def test_sem_flag_o_comando_nao_salva(tmp_path: Path, monkeypatch) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory, web_save_enabled=False)
    session = _session_with_research(manager)

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)

    result = manager.chat(session.id, "salve essa pesquisa")

    assert result["response"] == (
        "O salvamento de descobertas está desligado. Nada foi gravado."
    )
    assert result["model"] == "web"
    assert memory.saved == []


def test_sem_pesquisa_anterior_informa_e_nao_salva(tmp_path: Path) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory, web_save_enabled=True)
    session = manager.create_session("vazia")

    result = manager.chat(session.id, "salve essa pesquisa")

    assert result["response"] == "Não há pesquisa nesta sessão para salvar."
    assert memory.saved == []


def test_conversa_sem_pesquisa_web_nao_salva_descoberta(tmp_path: Path) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory, web_save_enabled=True)
    session = manager.create_session("conversa")
    manager.add_message(session.id, "user", "qual a capital da França?")
    manager.add_message(session.id, "assistant", "A capital da França é Paris.")

    result = manager.chat(session.id, "salve isso")

    assert result["response"] == "Não há pesquisa nesta sessão para salvar."
    assert memory.saved == []


class _StoreComNormalizacao(FakeVectorStore):
    def __init__(self) -> None:
        super().__init__()
        self.model = "fake"
        self.normalized = False
        self.updated: list[tuple[list[str], list[list[float]]]] = []

    def get_embedding_model(self) -> str | None:
        return self.model

    def set_embedding_model(self, name: str) -> None:
        self.model = name

    def embeddings_normalized(self) -> bool:
        return self.normalized

    def mark_embeddings_normalized(self) -> None:
        self.normalized = True

    def get_all_items(self) -> dict:
        return {
            "ids": [item["id"] for item in self.items],
            "documents": [item["document"] for item in self.items],
        }

    def update_embeddings(self, ids, embeddings) -> None:
        self.updated.append((list(ids), [list(v) for v in embeddings]))

    def count(self) -> int:
        return len(self.items)


def test_indice_antigo_sem_normalizacao_e_reindexado(tmp_path: Path, monkeypatch) -> None:
    store = _StoreComNormalizacao()
    store.add_items(
        ids=["id-1"],
        embeddings=[[4.0, 3.0]],
        metadatas=[{"user_id": "default"}],
        documents=["Gosto de energia solar"],
    )
    monkeypatch.setattr(
        MemoryManager, "_create_embeddings", lambda self, texts: [[0.6, 0.8] for _ in texts]
    )
    manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"),
        vector_store=store,
        embedding_model="fake",
    )

    assert manager.sync_embedding_index() == 1

    assert store.updated == [(["id-1"], [[0.6, 0.8]])]
    assert store.normalized is True

    assert manager.sync_embedding_index() == 1
    assert len(store.updated) == 1


def test_embeddings_sao_pedidos_normalizados(tmp_path: Path, monkeypatch) -> None:
    captured: dict = {}

    class FakeModel:
        def encode(self, texts, convert_to_numpy=True, normalize_embeddings=False):
            captured["normalize"] = normalize_embeddings

            class _Vector:
                def __init__(self, value: float) -> None:
                    self.value = value

                def tolist(self) -> list[float]:
                    return [self.value]

            return [_Vector(1.0) for _ in texts]

    monkeypatch.setattr(
        "jarvis.memory.memory_manager._load_embedding_model",
        lambda name=None: FakeModel(),
    )
    manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"),
        vector_store=FakeVectorStore(),
        embedding_model="fake",
    )

    assert manager._create_embeddings(["um", "dois"]) == [[1.0], [1.0]]
    assert captured["normalize"] is True


def test_stream_tambem_salva_descoberta(tmp_path: Path) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory, web_save_enabled=True)
    session = _session_with_research(manager)

    events = list(manager.chat_stream(session.id, "salve isso"))

    assert events[0]["type"] == "delta"
    assert events[-1]["type"] == "done"
    assert events[-1]["result"]["model"] == "web"
    assert len(memory.saved) == 1
