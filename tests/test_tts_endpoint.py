"""Síntese de voz entregue ao navegador (D-003).

O TTS é um dublê. O servidor não reproduz áudio.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

from api_fixtures import api_client
from voice_fakes import BrokenTTS, FakeTTS


class _NoSoundDevice(SimpleNamespace):
    """Falha se o servidor tentar tocar áudio."""

    def play(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        raise AssertionError("sounddevice.play não pode rodar no servidor")


def test_speak_devolve_wav(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "sounddevice", _NoSoundDevice())
    tts = FakeTTS()

    resposta = api_client(tts=tts).post(
        "/api/voice/speak", json={"text": "Sistemas operacionais"}
    )

    assert resposta.status_code == 200
    assert resposta.headers["content-type"] == "audio/wav"
    assert resposta.content[:4] == b"RIFF"
    assert resposta.headers["cache-control"] == "no-store"
    assert tts.texts == ["Sistemas operacionais"]


def test_speak_sem_piper_devolve_503() -> None:
    resposta = api_client(tts=BrokenTTS()).post(
        "/api/voice/speak", json={"text": "olá"}
    )

    assert resposta.status_code == 503
    assert resposta.json()["error"] == "tts_unavailable"


def test_speak_sem_tts_devolve_503() -> None:
    resposta = api_client(tts=None).post("/api/voice/speak", json={"text": "olá"})

    assert resposta.status_code == 503
    assert resposta.json()["error"] == "tts_unavailable"


def test_texto_acima_do_limite_devolve_422() -> None:
    resposta = api_client(tts=FakeTTS()).post(
        "/api/voice/speak", json={"text": "a" * 2001}
    )

    assert resposta.status_code == 422


def test_chat_nao_reproduz_audio_no_servidor() -> None:
    tts = FakeTTS()
    cliente = api_client(tts=tts)
    session = cliente.post("/api/sessions", json={"title": "teste"}).json()

    resposta = cliente.post(
        "/api/chat",
        json={
            "session_id": session["session_id"],
            "message": "olá",
            "speak": True,
        },
    )

    assert resposta.status_code == 200
    assert resposta.json()["spoken"] is True
    assert tts.texts == []


def test_speak_nao_grava_em_data_voice_output() -> None:
    destino = Path("data/voice/output")
    antes = sorted(path.name for path in destino.glob("*")) if destino.exists() else []

    resposta = api_client(tts=FakeTTS()).post("/api/voice/speak", json={"text": "olá"})

    depois = sorted(path.name for path in destino.glob("*")) if destino.exists() else []
    assert resposta.status_code == 200
    assert antes == depois
