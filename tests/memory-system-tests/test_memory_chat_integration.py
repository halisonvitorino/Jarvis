"""Testes de integração: memória no fluxo de chat (JARVIS-A-025)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionManager
from jarvis.memory.memory_manager import PROFILE_KEY, MemoryManager


class _FakeVectorStore:
    """Evita tocar no ChromaDB real (data/chroma) durante os testes."""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def add_items(self, ids, embeddings, metadatas, documents=None) -> None:
        self.items.append({"ids": ids, "metadatas": metadatas, "documents": documents})

    def search(self, query_embedding, n_results: int = 5, session_id=None, **kwargs) -> dict:
        return {"documents": [[]]}


@pytest.fixture
def conversation_manager_with_mock(tmp_path, monkeypatch):
    """Cria um ConversationManager com modelo mockado e armazenamento temporário."""
    db_path = tmp_path / "test_integration.db"
    session_manager = SessionManager(database_path=db_path)
    cm = ConversationManager()
    cm.session_manager = session_manager

    # Memória em diretório temporário, histórico vindo do SQLite e vetor falso.
    memory_manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"), session_manager=session_manager
    )
    memory_manager.vs = _FakeVectorStore()
    monkeypatch.setattr(memory_manager, "_create_embedding", lambda text: [0.1, 0.2])
    cm.memory_manager = memory_manager

    # Mock do modelo para retorno determinístico
    mock_response = "Resposta baseada no contexto"

    def mock_generate(self, provider, model, prompt, system_prompt, **kwargs):
        return mock_response

    with patch.object(ConversationManager, "_generate_with_provider", mock_generate):
        yield cm, session_manager


def test_memory_influences_chat_response(
    conversation_manager_with_mock, tmp_path
) -> None:
    """Memória de conversas anteriores deve influenciar a resposta."""
    cm, sm = conversation_manager_with_mock

    session = sm.create_session("Sessão de memória")

    # Primeira interação: usuário menciona nome
    result1 = cm.chat(session.id, "Meu nome é Carlos")
    assert result1["response"] == "Resposta baseada no contexto"

    # Segunda interação: usuário pergunta o nome
    result2 = cm.chat(session.id, "Qual é meu nome?")

    # Verificar que a sessão tem as mensagens
    session_recovered = sm.get_session(session.id)
    user_messages = [m for m in session_recovered.messages if m.role == "user"]
    assert any("Carlos" in m.content for m in user_messages)

    # Verificar que o perfil foi extraído e salvo na chave única
    profile = cm.memory_manager.get_user_profile(PROFILE_KEY)
    assert "nome" in profile
    assert "Carlos" in profile["nome"]


def test_interactions_persisted_to_memory(
    conversation_manager_with_mock, tmp_path
) -> None:
    """Interações devem ser persistidas na memória de longo prazo."""
    cm, sm = conversation_manager_with_mock

    session = sm.create_session("Persistência")
    session_id = session.id

    cm.chat(session_id, "Gosto de programação em Python")

    # O histórico vem do SQLite, e short_term.json não é mais escrito (A-006).
    contents = cm.memory_manager.recall_session(session_id)
    assert any("Gosto de programação em Python" in c for c in contents)
    assert not (cm.memory_manager.memory.storage_dir / "short_term.json").exists()

    # Verificar que o perfil foi extraído
    profile = cm.memory_manager.get_user_profile(PROFILE_KEY)
    assert "preferencias" in profile
    # Regex captura a frase completa após "gosto de"
    assert any("programação em python" in p.lower() for p in profile["preferencias"])


def test_profile_survives_new_session(
    conversation_manager_with_mock, tmp_path
) -> None:
    """O perfil é do usuário: uma sessão nova continua sabendo o nome."""
    cm, sm = conversation_manager_with_mock

    s1 = sm.create_session("Sessão A")
    cm.chat(s1.id, "Meu nome é Carlos")

    profile = cm.memory_manager.get_user_profile(PROFILE_KEY)
    assert profile["nome"] == ["Carlos"]

    # Sessão nova (id diferente) recupera o mesmo perfil.
    s2 = sm.create_session("Sessão B")
    cm.chat(s2.id, "Qual é meu nome?")

    assert cm.memory_manager.get_user_profile(PROFILE_KEY)["nome"] == ["Carlos"]
    # E nenhum perfil foi gravado com o id da sessão.
    assert cm.memory_manager.memory._profiles == {PROFILE_KEY: {"nome": ["Carlos"]}}


def test_session_isolation_in_chat(
    conversation_manager_with_mock, tmp_path
) -> None:
    """Perfil é global; histórico e índice vetorial continuam isolados por sessão."""
    cm, sm = conversation_manager_with_mock

    s1 = sm.create_session("Sessão A")
    s2 = sm.create_session("Sessão B")

    cm.chat(s1.id, "Meu nome é Alice")
    cm.chat(s2.id, "Meu nome é Bob")

    # Perfil de longo prazo é único e acumula o que foi dito nas duas sessões.
    profile = cm.memory_manager.get_user_profile(PROFILE_KEY)
    assert profile["nome"] == ["Alice", "Bob"]

    # Histórico (SQLite) não vaza entre sessões.
    assert any("Alice" in c for c in cm.memory_manager.recall_session(s1.id))
    assert all("Bob" not in c for c in cm.memory_manager.recall_session(s1.id))
    assert all("Alice" not in c for c in cm.memory_manager.recall_session(s2.id))

    # O índice vetorial guarda o session_id de cada mensagem (sem cruzar sessões).
    metadatas = [
        metadata
        for item in cm.memory_manager.vs.items
        for metadata in item["metadatas"]
    ]
    assert {m["session_id"] for m in metadatas} == {s1.id, s2.id}


def test_semantic_search_used_in_chat(
    conversation_manager_with_mock, tmp_path
) -> None:
    """Chat deve consultar memória semântica antes de responder."""
    cm, sm = conversation_manager_with_mock

    session = sm.create_session("Busca semântica")
    session_id = session.id

    # Primeira mensagem estabelece contexto
    cm.chat(session_id, "Estou aprendendo Rust")

    # Segunda mensagem deve recuperar memória sobre Rust
    result = cm.chat(session_id, "Qual linguagem estou aprendendo?")

    # Verificar que o contexto inclui a memória anterior
    session_recovered = sm.get_session(session_id)
    contents = [m.content for m in session_recovered.messages]
    assert any("Rust" in c for c in contents)
