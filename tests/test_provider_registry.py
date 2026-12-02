"""Fábrica de provedores e desacoplamento do cérebro (B-004)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.database.connection import open_connection
from jarvis.integrations.ai_client import AIClient, AIClientError
from jarvis.integrations.provider_registry import (
    ProviderRegistry,
    UnknownProviderError,
    build_default_registry,
)
from jarvis.memory.memory_manager import MemoryManager

CONVERSATION_MANAGER = Path(__file__).resolve().parents[1] / "jarvis/brain/conversation_manager.py"


class _FakeVectorStore:
    def add_items(self, ids, embeddings, metadatas, documents=None) -> None:
        return None

    def search(self, query_embedding, n_results: int = 5, session_id=None) -> dict:
        return {"documents": [[]]}


class _ClienteFake(AIClient):
    def __init__(self, resposta: str = "resposta do fake") -> None:
        self.resposta = resposta
        self.chamadas = 0

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = 2048,
    ) -> str:
        self.chamadas += 1
        return self.resposta

    def is_available(self) -> bool:
        return True

    def health_check(self) -> dict:
        return {"available": True}


def _settings() -> Any:
    return load_settings(
        _env_file=None,
        default_provider="gemini",
        gemini_api_key="test-key",
        nvidia_api_key="test-key",
        omniroute_api_key="test-key",
    )


def test_registro_cria_e_reaproveita_a_instancia() -> None:
    registry = ProviderRegistry()
    registry.register("fake", lambda: _ClienteFake(), model="fake-1")

    primeiro = registry.create("fake")
    segundo = registry.create("fake")

    assert primeiro is segundo
    assert registry.names() == ["fake"]
    assert registry.model("fake") == "fake-1"
    assert "fake" in registry
    assert len(registry) == 1


def test_provedor_desconhecido_da_erase() -> None:
    registry = ProviderRegistry()

    with pytest.raises(UnknownProviderError):
        registry.create("inexistente")
    assert registry.error_type("inexistente") is AIClientError


def test_registro_padrao_tem_os_quatro_provedores() -> None:
    registry = build_default_registry(_settings())

    assert registry.names() == ["gemini", "nvidia", "omniroute", "ollama"]
    assert registry.model("ollama") == "llama3.2"


def test_conversation_manager_nao_importa_clientes_concretos() -> None:
    fonte = CONVERSATION_MANAGER.read_text(encoding="utf-8")

    for modulo in ("gemini_client", "nvidia_client", "ollama_client"):
        assert f"jarvis.integrations.{modulo}" not in fonte
    assert "ProviderRegistry" in fonte


def test_provedor_novo_exige_apenas_registro_na_fabrica(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conversation = ConversationManager(settings=_settings())
    session_manager = SessionManager(database_path=tmp_path / "registry.db")
    conversation.session_manager = session_manager
    memory = MemoryManager(
        storage_dir=str(tmp_path / "memory"), session_manager=session_manager
    )
    memory.vs = _FakeVectorStore()
    monkeypatch.setattr(memory, "_create_embedding", lambda text: [0.1, 0.2])
    conversation.memory_manager = memory

    cliente = _ClienteFake("resposta via fábrica")
    registry = ProviderRegistry()
    registry.register("fake", lambda: cliente, model="fake-model")
    conversation.registry = registry
    conversation._provider_clients.clear()
    conversation.model_router.register_model("fake", "fake-model")
    conversation.model_router.set_providers(["fake"])

    sessao = conversation.create_session("Fábrica")
    resultado = conversation.chat(sessao.id, "oi")

    assert resultado["response"] == "resposta via fábrica"
    assert resultado["model"] == "fake-model"
    assert cliente.chamadas == 1

    with open_connection(session_manager.database_path) as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE session_id = ?", (sessao.id,)
        ).fetchone()[0]
    assert total == 2
