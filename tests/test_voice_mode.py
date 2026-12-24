"""Modo voz no LLM (Fase 4): prompt falável, teto de tokens e provedor."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import load_settings
from jarvis.memory.memory_manager import MemoryManager


class _FakeVectorStore:
    def add_items(self, ids, embeddings, metadatas, documents=None) -> None:
        return None

    def search(self, query_embedding, n_results: int = 5, session_id=None, **kwargs) -> dict:
        return {"documents": [[]]}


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
    session_manager = SessionManager(database_path=tmp_path / "voice.db")
    conversation.session_manager = session_manager
    memory_manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"), session_manager=session_manager
    )
    memory_manager.vs = _FakeVectorStore()
    monkeypatch.setattr(memory_manager, "_create_embedding", lambda text: [0.1, 0.2])
    conversation.memory_manager = memory_manager
    return conversation


def test_turno_de_voz_monta_prompt_falavel_e_teto_de_tokens(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    visto: dict[str, Any] = {}

    def _stream(self, provider, model, prompt, system_prompt, max_tokens=2048):  # noqa: ANN001
        visto["provider"] = provider
        visto["system"] = system_prompt
        visto["max_tokens"] = max_tokens
        yield "Pronto."

    monkeypatch.setattr(
        ConversationManager, "_generate_stream_with_provider", _stream
    )
    manager.settings.voice_max_tokens = 256  # type: ignore[assignment]
    sessao = manager.create_session("Voz")

    eventos = list(manager.chat_stream(sessao.id, "oi", voice_mode=True))

    assert visto["provider"] == "gemini"
    assert visto["max_tokens"] == 256
    assert "Modo voz" in visto["system"]
    assert eventos[-1]["result"]["response"] == "Pronto."


def test_turno_de_texto_nao_muda_o_prompt(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    visto: dict[str, Any] = {}

    def _stream(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        visto["system"] = system_prompt
        yield "Pronto."

    monkeypatch.setattr(
        ConversationManager, "_generate_stream_with_provider", _stream
    )
    sessao = manager.create_session("Texto")

    list(manager.chat_stream(sessao.id, "oi"))

    assert "Modo voz" not in visto["system"]


def test_modo_voz_prefere_provedor_configurado_e_cai_para_o_proximo(
    manager: ConversationManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    tentativas: list[str] = []

    def _stream(self, provider, model, prompt, system_prompt, max_tokens=2048):  # noqa: ANN001
        tentativas.append(provider)
        if provider == "omniroute":
            raise RuntimeError("omniroute fora do ar")
        yield "resposta do fallback"

    monkeypatch.setattr(
        ConversationManager, "_generate_stream_with_provider", _stream
    )
    manager.settings.voice_provider = "omniroute"  # type: ignore[assignment]
    sessao = manager.create_session("Voz fallback")

    eventos = list(manager.chat_stream(sessao.id, "oi", voice_mode=True))

    assert tentativas[0] == "omniroute"
    assert len(tentativas) >= 2
    assert eventos[-1]["result"]["response"] == "resposta do fallback"


def test_config_voice_provider_invalido_e_rejeitado() -> None:
    from jarvis.core.errors import ConfigurationError

    with pytest.raises(ConfigurationError, match="voice_provider"):
        load_settings(_env_file=None, voice_provider="inexistente")
