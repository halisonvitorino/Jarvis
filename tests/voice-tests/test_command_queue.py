"""Fila de comandos de voz do VoiceConversation (item 4).

Os comandos são processados em ordem, um de cada vez. A fila tem limite,
é limpa no stop e um erro em um comando não derruba os comandos seguintes.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from jarvis.voice.stt import STTError
from jarvis.voice.voice_conversation import VoiceConversation, VoiceConversationError


class FakeSession:
    def __init__(self, session_id: str) -> None:
        self.id = session_id


class FakeConversationManager:
    def __init__(self) -> None:
        self.sessions: dict[str, FakeSession] = {}
        self.created = 0
        self.messages: list[str] = []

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
        self.messages.append(message)
        return {"response": f"resp:{message}"}


class FakeSTT:
    def __init__(self, texts: dict[str, str]) -> None:
        self.texts = texts
        self.transcribed: list[str] = []

    def transcribe(self, audio_path: str) -> str:
        self.transcribed.append(audio_path)
        text = self.texts[audio_path]
        if isinstance(text, Exception):
            raise text
        return text


class FakeTTS:
    """TTS em memória. Segura a fala do primeiro comando até o teste liberar."""

    def __init__(self, block_on: str | None = None) -> None:
        self.block_on = block_on
        self.started = threading.Event()
        self.release = threading.Event()
        self.played: list[str] = []

    def synthesize_and_play(self, text: str) -> None:
        self.played.append(text)
        if text == self.block_on:
            self.started.set()
            self.release.wait(2.0)


class FakeWakeWord:
    def __init__(self) -> None:
        self.stopped = 0

    def set_callback(self, callback: Any) -> None:
        self.callback = callback

    def start_listening(self) -> None:
        pass

    def stop_listening(self) -> None:
        self.stopped += 1


def _build(
    *,
    max_pending_commands: int = 5,
    block_on: str | None = None,
    stt_texts: dict[str, str] | None = None,
) -> tuple[VoiceConversation, FakeConversationManager, FakeSTT, FakeTTS]:
    manager = FakeConversationManager()
    stt = FakeSTT(stt_texts or {"c1.wav": "um", "c2.wav": "dois", "c3.wav": "tres"})
    tts = FakeTTS(block_on=block_on)
    conversation = VoiceConversation(
        conversation_manager=manager,
        stt=stt,
        tts=tts,
        wake_word=FakeWakeWord(),
        max_pending_commands=max_pending_commands,
    )
    conversation._is_active = True
    return conversation, manager, stt, tts


def test_comandos_rodam_em_ordem_um_por_vez() -> None:
    conversation, manager, stt, tts = _build(block_on="resp:um")
    try:
        first = conversation.submit_command("c1.wav")
        assert tts.started.wait(2.0)

        second = conversation.submit_command("c2.wav")
        third = conversation.submit_command("c3.wav")

        # O primeiro ainda fala: os outros dois esperam na fila.
        assert conversation.pending_commands == 2
        assert stt.transcribed == ["c1.wav"]

        tts.release.set()

        assert first.result(timeout=2.0) == "resp:um"
        assert second.result(timeout=2.0) == "resp:dois"
        assert third.result(timeout=2.0) == "resp:tres"
        assert manager.messages == ["um", "dois", "tres"]
        assert tts.played == ["resp:um", "resp:dois", "resp:tres"]
        assert conversation.pending_commands == 0
    finally:
        tts.release.set()
        conversation.stop()


def test_fila_recusa_comando_quando_cheia() -> None:
    conversation, manager, _, tts = _build(max_pending_commands=1, block_on="resp:um")
    try:
        first = conversation.submit_command("c1.wav")
        assert tts.started.wait(2.0)
        second = conversation.submit_command("c2.wav")

        with pytest.raises(VoiceConversationError, match="cheia"):
            conversation.submit_command("c3.wav")

        tts.release.set()
        assert first.result(timeout=2.0) == "resp:um"
        assert second.result(timeout=2.0) == "resp:dois"
        assert manager.messages == ["um", "dois"]
    finally:
        tts.release.set()
        conversation.stop()


def test_stop_recusa_comandos_que_esperam() -> None:
    conversation, _, stt, tts = _build(block_on="resp:um")
    first = conversation.submit_command("c1.wav")
    assert tts.started.wait(2.0)
    second = conversation.submit_command("c2.wav")

    conversation.stop()

    with pytest.raises(VoiceConversationError, match="parada antes do comando"):
        second.result(timeout=2.0)
    assert conversation.pending_commands == 0

    tts.release.set()
    assert first.result(timeout=2.0) == "resp:um"
    time.sleep(0.1)
    assert stt.transcribed == ["c1.wav"]


def test_erro_em_um_comando_nao_para_a_fila() -> None:
    conversation, manager, _, tts = _build(
        stt_texts={"ruim.wav": STTError("falha"), "c2.wav": "dois"}
    )
    try:
        bad = conversation.submit_command("ruim.wav")
        good = conversation.submit_command("c2.wav")

        with pytest.raises(VoiceConversationError, match="Falha no processamento de voz"):
            bad.result(timeout=2.0)
        assert good.result(timeout=2.0) == "resp:dois"
        assert manager.messages == ["dois"]
    finally:
        tts.release.set()
        conversation.stop()


def test_submit_exige_conversa_ativa() -> None:
    conversation = VoiceConversation(
        conversation_manager=FakeConversationManager(),
        stt=FakeSTT({}),
        tts=FakeTTS(),
        wake_word=FakeWakeWord(),
    )

    with pytest.raises(VoiceConversationError, match="nao esta ativa"):
        conversation.submit_command("c1.wav")


def test_fila_volta_a_funcionar_depois_do_stop() -> None:
    conversation, _, _, tts = _build(block_on="resp:um")
    first = conversation.submit_command("c1.wav")
    assert tts.started.wait(2.0)
    tts.release.set()
    assert first.result(timeout=2.0) == "resp:um"
    conversation.stop()

    conversation._is_active = True
    try:
        again = conversation.submit_command("c2.wav")
        assert again.result(timeout=2.0) == "resp:dois"
    finally:
        tts.release.set()
        conversation.stop()
