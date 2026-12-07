"""Streaming real de resposta (C-006).

Cobre o caminho do cérebro (deltas + persistência) e o fallback de provedores
sem SSE, sem rede.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.database.connection import open_connection
from jarvis.integrations.ai_client import AIClient, iter_sse_payloads, openai_sse_delta
from jarvis.memory.memory_manager import MemoryManager


class _FakeVectorStore:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add_items(self, ids, embeddings, metadatas, documents=None) -> None:
        self.items.append({"ids": ids, "documents": documents})

    def search(self, query_embedding, n_results: int = 5, session_id=None, **kwargs) -> dict:
        return {"documents": [[]]}


class _SemStream(AIClient):
    """Provedor que só implementa ``generate`` (usa o padrao de ``AIClient``)."""

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = 2048,
    ) -> str:
        return "resposta inteira"

    def is_available(self) -> bool:
        return True

    def health_check(self) -> dict:
        return {"available": True}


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
    session_manager = SessionManager(database_path=tmp_path / "stream.db")
    conversation.session_manager = session_manager

    memory_manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"), session_manager=session_manager
    )
    memory_manager.vs = _FakeVectorStore()
    monkeypatch.setattr(memory_manager, "_create_embedding", lambda text: [0.1, 0.2])
    conversation.memory_manager = memory_manager
    return conversation


def test_generate_stream_padrao_entrega_a_resposta_inteira() -> None:
    assert list(_SemStream().generate_stream("oi")) == ["resposta inteira"]


def test_chat_stream_transmite_deltas_e_persiste_uma_vez(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _stream(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        yield "Olá"
        yield " mundo"

    monkeypatch.setattr(
        ConversationManager, "_generate_stream_with_provider", _stream
    )
    sessao = manager.create_session("Streaming")

    eventos = list(manager.chat_stream(sessao.id, "oi"))

    deltas = [evento["text"] for evento in eventos if evento["type"] == "delta"]
    assert deltas == ["Olá", " mundo"]
    assert eventos[-1]["type"] == "done"
    assert eventos[-1]["result"]["response"] == "Olá mundo"

    with open_connection(manager.session_manager.database_path) as conn:
        linhas = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id",
            (sessao.id,),
        ).fetchall()

    assert [(linha[0], linha[1]) for linha in linhas] == [
        ("user", "oi"),
        ("assistant", "Olá mundo"),
    ]


def test_chat_stream_faz_fallback_quando_o_provedor_falha_antes_do_primeiro_delta(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    tentativas: list[str] = []

    def _stream(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        tentativas.append(provider)
        if provider == "gemini":
            raise RuntimeError("gemini fora do ar")
        yield "resposta do fallback"

    monkeypatch.setattr(
        ConversationManager, "_generate_stream_with_provider", _stream
    )
    sessao = manager.create_session("Fallback")

    eventos = list(manager.chat_stream(sessao.id, "oi"))

    assert tentativas[0] == "gemini"
    assert "nvidia" in tentativas
    assert eventos[-1]["result"]["response"] == "resposta do fallback"


def test_chat_stream_nao_repete_provedor_que_falhou_depois_de_enviar_delta(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[str] = []

    def _stream(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        chamadas.append(provider)
        yield "parcial"
        raise RuntimeError("conexão caiu no meio")

    monkeypatch.setattr(
        ConversationManager, "_generate_stream_with_provider", _stream
    )
    sessao = manager.create_session("Interrompido")

    with pytest.raises(RuntimeError, match="Falha ao transmitir"):
        list(manager.chat_stream(sessao.id, "oi"))

    # Sem fallback depois de texto já entregue (evita duplicar no cliente).
    assert chamadas == ["gemini"]


def test_chat_stream_reaproveita_request_id_concluido(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[str] = []

    def _stream(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        chamadas.append(provider)
        yield "única"

    monkeypatch.setattr(
        ConversationManager, "_generate_stream_with_provider", _stream
    )
    sessao = manager.create_session("Idempotência")

    list(manager.chat_stream(sessao.id, "oi", request_id="req-1"))
    eventos = list(manager.chat_stream(sessao.id, "oi", request_id="req-1"))

    assert chamadas == ["gemini"]
    assert eventos[-1]["result"]["response"] == "única"


def test_parser_sse_ignora_ruido_e_extrai_delta() -> None:
    linhas = [
        b": comentario\n",
        b"\n",
        b'data: {"choices":[{"delta":{"content":"Ol"}}]}\n',
        b"data: [DONE]\n",
        b"data: {nem json}\n",
    ]

    chunks = list(iter_sse_payloads(linhas))

    assert len(chunks) == 1
    assert openai_sse_delta(chunks[0]) == "Ol"
