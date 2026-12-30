"""Base de conhecimento e preferências pessoais (Fases 2 e 6)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from jarvis.brain.conversation_manager import (
    ConversationManager,
    _extract_preference,
)
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.memory.knowledge_base import (
    KnowledgeBase,
    extract_knowledge_command,
    is_knowledge_refresh_command,
)
from jarvis.memory.memory_manager import MemoryManager


class FakeVectorStore:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.deleted: list[list[str]] = []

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

    def delete_items(self, ids=None, where=None) -> None:
        if ids:
            self.deleted.append(list(ids))
            self.items = [item for item in self.items if item["id"] not in ids]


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


# ---------------------------------------------------------------------------
# Comandos e base JSON
# ---------------------------------------------------------------------------
def test_comandos_de_conhecimento_por_tipo() -> None:
    projeto = extract_knowledge_command("lembre que meu projeto é Alpha: app em Python")
    assert projeto == {
        "kind": "projeto",
        "title": "Alpha",
        "content": "app em Python",
    }
    assert extract_knowledge_command("meu projeto é Beta")["kind"] == "projeto"
    documento = extract_knowledge_command("guarde o documento Contrato: vence sexta")
    assert documento["kind"] == "documento"
    assert documento["title"] == "Contrato"
    rotina = extract_knowledge_command("minha rotina é estudar às 20h")
    assert rotina["kind"] == "rotina"
    conhecimento = extract_knowledge_command("aprenda que o servidor usa porta 8001")
    assert conhecimento["kind"] == "conhecimento"
    assert "porta 8001" in conhecimento["content"]


def test_comandos_normais_e_de_pesquisa_nao_sao_conhecimento() -> None:
    assert extract_knowledge_command("salve essa pesquisa") is None
    assert extract_knowledge_command("salve isso") is None
    assert extract_knowledge_command("qual a capital da França?") is None
    assert extract_knowledge_command("atualize a base de conhecimento") is None
    assert is_knowledge_refresh_command("atualize a base de conhecimento") is True
    assert is_knowledge_refresh_command("atualize o conhecimento consolidado") is True
    assert is_knowledge_refresh_command("oi") is False


def test_base_persiste_deduplica_e_remove(tmp_path: Path) -> None:
    base = KnowledgeBase(tmp_path / "memory")
    entry, created = base.add("projeto", "Alpha", "App em Python")
    assert created is True
    again, created_again = base.add("projetos", "alpha", "app em python")
    assert created_again is False
    assert again["id"] == entry["id"]
    assert len(base.list()) == 1

    reloaded = KnowledgeBase(tmp_path / "memory")
    assert reloaded.list("projeto")[0]["title"] == "Alpha"
    assert reloaded.summary()["total"] == 1
    assert reloaded.remove(entry["id"]) is True
    assert reloaded.remove(entry["id"]) is False
    assert reloaded.list() == []


# ---------------------------------------------------------------------------
# MemoryManager: indice vetorial, contexto e atualizacao
# ---------------------------------------------------------------------------
def test_save_knowledge_indexa_e_busca_semantica(tmp_path: Path, monkeypatch) -> None:
    manager, store = _memory_manager(tmp_path, monkeypatch)

    entry = manager.save_knowledge("projeto", "Alpha", "Aplicativo em Python")
    assert entry["created"] is True
    assert len(store.items) == 1
    metadata = store.items[0]["metadata"]
    assert metadata["origin"] == "knowledge"
    assert metadata["role"] == "knowledge"
    assert metadata["kind"] == "projeto"
    assert "Aplicativo em Python" in store.items[0]["document"]

    found = manager.semantic_search("Alpha", n_results=5)
    assert any("Aplicativo em Python" in item for item in found)
    assert "projeto: Alpha — Aplicativo em Python" in manager.knowledge_context()


def test_save_knowledge_duplicado_nao_indexa_de_novo(tmp_path: Path, monkeypatch) -> None:
    manager, store = _memory_manager(tmp_path, monkeypatch)

    manager.save_knowledge("rotina", "Backup", "Todo domingo às 10h")
    again = manager.save_knowledge("rotina", "Backup", "Todo domingo às 10h")

    assert again["created"] is False
    assert len(store.items) == 1


def test_delete_knowledge_remove_do_indice(tmp_path: Path, monkeypatch) -> None:
    manager, store = _memory_manager(tmp_path, monkeypatch)
    entry = manager.save_knowledge("documento", "Contrato", "Vence sexta")

    assert manager.delete_knowledge(entry["id"]) is True
    assert store.deleted == [[entry["id"]]]
    assert manager.list_knowledge() == []
    assert manager.delete_knowledge("inexistente") is False


def test_refresh_consolida_descobertas_sem_duplicar(tmp_path: Path, monkeypatch) -> None:
    manager, store = _memory_manager(tmp_path, monkeypatch)
    manager.save_discovery(
        "energia solar", "A energia solar cresceu no Brasil.", ["https://a.com/x"]
    )

    first = manager.refresh_knowledge_base()
    assert first["added"] == 1
    assert first["total"] == 1
    assert first["by_kind"]["conhecimento"] == 1
    knowledge = manager.list_knowledge("conhecimento")
    assert knowledge[0]["title"] == "energia solar"
    assert knowledge[0]["content"] == "A energia solar cresceu no Brasil."
    assert "https://a.com/x" in knowledge[0]["source"]
    # A descoberta no indice e a entrada consolidada convivem.
    assert len(store.items) == 2

    second = manager.refresh_knowledge_base()
    assert second["added"] == 0
    assert second["total"] == 1
    assert len(store.items) == 2


def test_refresh_base_vazia_so_atualiza_data(tmp_path: Path, monkeypatch) -> None:
    manager, _ = _memory_manager(tmp_path, monkeypatch)

    result = manager.refresh_knowledge_base()

    assert result["added"] == 0
    assert result["total"] == 0
    assert result["updated_at"]


def test_contexto_nao_repete_titulo_e_respeita_teto(tmp_path: Path, monkeypatch) -> None:
    manager, _ = _memory_manager(tmp_path, monkeypatch)
    manager.save_knowledge("conhecimento", "porta 8001", "porta 8001")

    contexto = manager.knowledge_context()
    assert contexto == "conhecimento: porta 8001"
    assert len(manager.knowledge_context(max_chars=20)) == 20
    assert manager.knowledge_context(max_chars=0) == ""


def test_forget_all_memories_limpa_base_de_conhecimento(
    tmp_path: Path, monkeypatch
) -> None:
    manager, _ = _memory_manager(tmp_path, monkeypatch)
    manager.save_knowledge("projeto", "Alpha", "App em Python")

    manager.forget_all_memories()

    assert manager.list_knowledge() == []
    assert manager.knowledge_context() == ""


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------
class FakeMemory:
    def __init__(self) -> None:
        self.entries: list[dict] = []
        self.refreshed = 0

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

    def knowledge_context(self) -> str:
        return "projeto: Alpha — Aplicativo em Python"

    def save_knowledge(self, kind: str, title: str, content: str, **kwargs) -> dict:
        for entry in self.entries:
            if entry["kind"] == kind and entry["title"] == title:
                return {**entry, "created": False}
        entry = {"id": str(len(self.entries) + 1), "kind": kind, "title": title}
        entry["content"] = content
        self.entries.append(entry)
        return {**entry, "created": True}

    def refresh_knowledge_base(self) -> dict:
        self.refreshed += 1
        return {"added": 1, "total": 1, "by_kind": {"conhecimento": 1}, "updated_at": "x"}


def _manager(
    tmp_path: Path, memory: FakeMemory, *, knowledge_enabled: bool = True
) -> ConversationManager:
    settings = load_settings(
        _env_file=None,
        automation_enabled=False,
        web_search_enabled=False,
        knowledge_enabled=knowledge_enabled,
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


def test_chat_guarda_projeto_e_nao_chama_modelo(tmp_path: Path, monkeypatch) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory)
    session = manager.create_session("conhecimento")

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)

    result = manager.chat(session.id, "lembre que meu projeto é Alpha: app em Python")

    assert result["model"] == "conhecimento"
    assert result["response"].startswith("Guardei na base de conhecimento (projeto)")
    assert memory.entries[0]["kind"] == "projeto"
    assert memory.entries[0]["title"] == "Alpha"


def test_chat_repete_entrada_existente(tmp_path: Path) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory)
    session = manager.create_session("conhecimento")

    manager.chat(session.id, "aprenda que o servidor usa porta 8001")
    result = manager.chat(session.id, "aprenda que o servidor usa porta 8001")

    assert result["response"].startswith("Já estava na base de conhecimento")
    assert len(memory.entries) == 1


def test_chat_comando_desligado_nao_grava(tmp_path: Path, monkeypatch) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory, knowledge_enabled=False)
    session = manager.create_session("conhecimento")

    def explode(*args, **kwargs):
        raise AssertionError("não deveria chamar o provedor")

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", explode)

    result = manager.chat(session.id, "lembre que meu projeto é Alpha")

    assert result["response"] == "A base de conhecimento está desligada. Nada foi gravado."
    assert result["model"] == "conhecimento"
    assert memory.entries == []


def test_chat_atualiza_base_de_conhecimento(tmp_path: Path) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory)
    session = manager.create_session("conhecimento")

    result = manager.chat(session.id, "atualize a base de conhecimento")

    assert result["model"] == "conhecimento"
    assert "1 entrada no total" in result["response"]
    assert "1 nova" in result["response"]
    assert memory.refreshed == 1


def test_stream_tambem_guarda_conhecimento(tmp_path: Path) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory)
    session = manager.create_session("conhecimento")

    events = list(manager.chat_stream(session.id, "minha rotina é estudar às 20h"))

    assert events[0]["type"] == "delta"
    assert events[-1]["result"]["model"] == "conhecimento"
    assert memory.entries[0]["kind"] == "rotina"


def test_prompt_recebe_base_de_conhecimento(tmp_path: Path, monkeypatch) -> None:
    memory = FakeMemory()
    manager = _manager(tmp_path, memory)
    session = manager.create_session("prompt")
    captured: dict[str, str] = {}

    def fake(self, provider, model, prompt, system_prompt):
        captured["system_prompt"] = system_prompt
        return "ok"

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", fake)

    manager.chat(session.id, "qual é o meu projeto?")

    assert "Base de conhecimento" in captured["system_prompt"]
    assert "projeto: Alpha — Aplicativo em Python" in captured["system_prompt"]


# ---------------------------------------------------------------------------
# Preferencias pessoais
# ---------------------------------------------------------------------------
def test_extrai_preferencia_positiva_e_negada() -> None:
    assert _extract_preference("Gosto de programação em Python") == "programação em Python"
    assert _extract_preference("Eu prefiro respostas curtas") == "respostas curtas"
    assert (
        _extract_preference("Não gosto de cafeína no fim do dia")
        == "não gosto de cafeína no fim do dia"
    )
    assert _extract_preference("Não prefiro reuniões longas") == "não prefiro reuniões longas"
    assert _extract_preference("Qual é meu nome?") is None


# ---------------------------------------------------------------------------
# Rotas
# ---------------------------------------------------------------------------
def test_rota_conhecimento_status_e_refresh(tmp_path: Path, make_client) -> None:
    from jarvis.ui.api import create_app

    settings = load_settings(
        _env_file=None,
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )

    class Manager:
        def __init__(self) -> None:
            self.refreshed = 0

        memory_manager = SimpleNamespace(
            knowledge_status=lambda: {
                "total": 2,
                "by_kind": {"projeto": 1, "conhecimento": 1},
                "updated_at": "2026-12-30T10:00:00-03:00",
            },
            refresh_knowledge_base=lambda: {
                "added": 1,
                "total": 2,
                "by_kind": {"projeto": 1, "conhecimento": 1},
                "updated_at": "2026-12-30T10:00:00-03:00",
            },
        )

    client = make_client(create_app(manager=Manager(), settings=settings, load_tts=False))

    status = client.get("/api/knowledge/status")
    assert status.status_code == 200
    body = status.json()
    assert body["enabled"] is True
    assert body["total"] == 2
    assert body["by_kind"]["projeto"] == 1

    refresh = client.post("/api/knowledge/refresh")
    assert refresh.status_code == 200
    assert refresh.json()["added"] == 1

    disabled_settings = load_settings(
        _env_file=None,
        knowledge_enabled=False,
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    disabled_client = make_client(
        create_app(manager=Manager(), settings=disabled_settings, load_tts=False)
    )
    blocked = disabled_client.post("/api/knowledge/refresh")
    assert blocked.status_code == 403
    assert blocked.json()["error"] == "knowledge_disabled"
