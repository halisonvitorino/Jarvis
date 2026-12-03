"""VoiceConversation: sessao de voz correta (bug do session_id fixo).

Antes, process_voice_input usava "voice_session" e o ConversationManager
levantava KeyError por a sessao nao existir. Agora a sessao e criada na
primeira interacao e reutilizada depois.
"""

from __future__ import annotations

from typing import Any

import pytest

from jarvis.voice.voice_conversation import VoiceConversation, VoiceConversationError


class FakeSession:
    def __init__(self, session_id: str) -> None:
        self.id = session_id


class FakeConversationManager:
    """ConversationManager minimo: sessoes em memoria."""

    def __init__(self) -> None:
        self.sessions: dict[str, FakeSession] = {}
        self.created = 0
        self.chat_calls: list[tuple[str, str]] = []

    def create_session(self, title: str = "Nova conversa") -> FakeSession:
        self.created += 1
        session = FakeSession(f"sessao-{self.created}")
        self.sessions[session.id] = session
        return session

    def get_session(self, session_id: str) -> FakeSession:
        if session_id not in self.sessions:
            raise KeyError(f"Sessão '{session_id}' não encontrada")
        return self.sessions[session_id]

    def chat(self, session_id: str, message: str, request_id: str | None = None) -> dict[str, Any]:
        self.get_session(session_id)
        self.chat_calls.append((session_id, message))
        return {"response": "Bom dia, senhor."}


@pytest.fixture()
def voice() -> tuple[VoiceConversation, FakeConversationManager]:
    manager = FakeConversationManager()
    conversation = _build(manager)
    return conversation, manager


def _build(
    manager: FakeConversationManager, session_id: str | None = None
) -> VoiceConversation:
    from unittest.mock import MagicMock

    stt = MagicMock()
    stt.transcribe.return_value = "qual a previsao do tempo"
    conversation = VoiceConversation(
        conversation_manager=manager,
        stt=stt,
        tts=MagicMock(),
        wake_word=MagicMock(),
        session_id=session_id,
    )
    conversation._is_active = True
    return conversation


def test_creates_session_and_reuses_it(voice: tuple[VoiceConversation, FakeConversationManager]) -> None:
    conversation, manager = voice

    assert conversation.process_voice_input("comando.wav") == "Bom dia, senhor."
    assert conversation.process_voice_input("comando.wav") == "Bom dia, senhor."

    assert manager.created == 1
    assert conversation.session_id == "sessao-1"
    assert manager.chat_calls == [
        ("sessao-1", "qual a previsao do tempo"),
        ("sessao-1", "qual a previsao do tempo"),
    ]


def test_rejects_unknown_explicit_session(voice: tuple[VoiceConversation, FakeConversationManager]) -> None:
    _, manager = voice
    conversation = _build(manager, session_id="voice_session")

    with pytest.raises(VoiceConversationError, match="nao encontrada"):
        conversation.process_voice_input("comando.wav")

    assert manager.chat_calls == []
