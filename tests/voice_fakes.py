"""Dublês de áudio, STT e TTS para os testes da Onda 4.

Nenhum dublê baixa modelo. Nenhum dublê reproduz som.
"""

from __future__ import annotations

import io
import json
import math
import struct
import time
import wave
from typing import Any

from jarvis.voice.stt import STTError, STTUnavailableError
from jarvis.voice.tts import TTSError

ORIGEM_LOCAL = "http://127.0.0.1:8000"


class FakeSession:
    """Sessão mínima com o contrato usado pelas rotas."""

    def __init__(self, session_id: str, title: str = "Nova conversa") -> None:
        self.id = session_id
        self.title = title
        self.messages: list[Any] = []


class FakeChatManager:
    """Manager com uma sessão fixa e um stream determinístico."""

    def __init__(self, response: str = "Olá, mundo") -> None:
        self.response = response
        self.chat_recebido: list[tuple[str, str]] = []
        self.voice_modes: list[bool] = []
        self.criadas = 0

    def list_sessions(self) -> list[Any]:
        return []

    def get_session(self, session_id: str) -> FakeSession:
        if session_id != "sess-ok":
            raise KeyError(f"Sessão '{session_id}' não encontrada")
        return FakeSession(session_id)

    def create_session(self, title: str = "Nova conversa") -> FakeSession:
        self.criadas += 1
        return FakeSession(f"nova-{self.criadas}", title)

    def chat_stream(self, session_id: str, message: str, voice_mode: bool = False):
        self.chat_recebido.append((session_id, message))
        self.voice_modes.append(voice_mode)
        yield {"type": "delta", "text": self.response}
        yield {
            "type": "done",
            "result": {
                "session_id": session_id,
                "title": "Nova conversa",
                "response": self.response,
                "model": "fake",
            },
        }


def abrir_ws(client: Any, caminho: str = "/ws/chat"):  # noqa: ANN201 - helper
    return client.websocket_connect(
        caminho, headers={"host": "127.0.0.1", "origin": ORIGEM_LOCAL}
    )


def enviar(ws: Any, **mensagem: Any) -> None:
    ws.send_text(json.dumps({"v": 1, **mensagem}))


def receber(ws: Any) -> dict[str, Any]:
    return json.loads(ws.receive_text())


def receber_ate(ws: Any, tipo: str, limite: int = 40) -> list[dict[str, Any]]:
    """Lê mensagens até encontrar ``tipo`` e devolve todas as lidas."""
    lidas: list[dict[str, Any]] = []
    for _ in range(limite):
        mensagem = receber(ws)
        lidas.append(mensagem)
        if mensagem.get("type") == tipo:
            return lidas
    raise AssertionError(f"O evento {tipo!r} não chegou em {limite} mensagens")


def make_wav(
    seconds: float = 0.1,
    rate: int = 16000,
    frequency: float = 440.0,
    amplitude: float = 0.5,
) -> bytes:
    """Cria um WAV mono de 16 bits com um seno."""
    frames = int(rate * seconds)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        samples = bytearray()
        for index in range(frames):
            value = amplitude * math.sin(2 * math.pi * frequency * index / rate)
            samples += struct.pack("<h", int(value * 32767))
        wav_file.writeframes(bytes(samples))
    return buffer.getvalue()


def make_pcm16(
    seconds: float = 0.05,
    rate: int = 16000,
    frequency: float = 220.0,
) -> bytes:
    """Cria PCM 16 bits mono, o formato enviado pelo navegador."""
    frames = int(rate * seconds)
    return b"".join(
        struct.pack(
            "<h",
            int(0.4 * 32767 * math.sin(2 * math.pi * frequency * index / rate)),
        )
        for index in range(frames)
    )


class FakeSTT:
    """STT com resposta fixa, latência e erro configuráveis."""

    def __init__(
        self,
        text: str = "olá",
        delay: float = 0.0,
        error: Exception | None = None,
        loading: bool = False,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.text = text
        self.delay = delay
        self.error = error
        self.is_loading = loading
        self.is_loaded = True
        self.timeout_seconds = timeout_seconds
        self.calls: list[tuple[int, int]] = []

    def transcribe_from_bytes(
        self,
        audio_bytes: bytes,
        sample_rate: int = 16000,
        initial_prompt: str | None = None,
    ) -> str:
        self.calls.append((len(audio_bytes), sample_rate))
        self.last_prompt = initial_prompt
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return self.text


class UnavailableSTT(FakeSTT):
    """STT cujo pacote não está instalado."""

    def __init__(self) -> None:
        super().__init__(error=STTUnavailableError("sem faster-whisper"))


class BrokenSTT(FakeSTT):
    """STT com falha interna."""

    def __init__(self) -> None:
        super().__init__(error=STTError("falha interna"))


class FakeTTS:
    """TTS que devolve um WAV válido sem usar Piper."""

    def __init__(self, audio: bytes | None = None) -> None:
        self.audio = audio if audio is not None else make_wav(0.08)
        self.texts: list[str] = []

    def synthesize_bytes(self, text: str) -> bytes:
        self.texts.append(text)
        return self.audio

    def synthesize_and_play(self, text: str) -> None:  # pragma: no cover - guarda
        raise AssertionError("O servidor não deve reproduzir áudio.")


class BrokenTTS:
    """TTS que falha na síntese."""

    def synthesize_bytes(self, text: str) -> bytes:
        raise TTSError("piper-tts não disponível")

    def synthesize_and_play(self, text: str) -> None:  # pragma: no cover - guarda
        raise AssertionError("O servidor não deve reproduzir áudio.")
