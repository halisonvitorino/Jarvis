"""Estados reais de voz e fim do áudio simulado (D-008).

O TTS é um dublê que devolve um WAV curto. Nenhum som é reproduzido.
"""

from __future__ import annotations

import random

from jarvis.ui.api import create_app
from voice_fakes import (
    FakeChatManager,
    FakeTTS,
    abrir_ws,
    enviar,
    make_wav,
    receber,
)


def _app(tts=None):
    return create_app(manager=FakeChatManager(), tts=tts, load_tts=False)


def _turno(ws) -> list[dict]:
    """Envia um texto e lê até o estado ``idle`` e o quadro ``audio`` final."""
    enviar(ws, type="user_text", text="olá", session_id="sess-ok")
    eventos: list[dict] = []
    ocioso = False
    for _ in range(120):
        mensagem = receber(ws)
        eventos.append(mensagem)
        if ocioso:
            break
        if mensagem.get("type") == "state" and mensagem.get("value") == "idle":
            ocioso = True
    return eventos


def test_sequencia_thinking_speaking_idle(make_client) -> None:
    with abrir_ws(make_client(_app(FakeTTS(make_wav(0.1))))) as ws:
        receber(ws)
        eventos = _turno(ws)

    estados = [
        evento["value"]
        for evento in eventos
        if evento.get("type") == "state"
    ]
    assert estados == ["thinking", "speaking", "idle"]


def test_audio_da_fala_vem_do_wav(make_client) -> None:
    with abrir_ws(make_client(_app(FakeTTS(make_wav(0.1, frequency=300.0))))) as ws:
        receber(ws)
        eventos = _turno(ws)

    quadros = [
        evento
        for evento in eventos
        if evento.get("type") == "audio" and evento.get("bands")
    ]
    assert quadros, "o turno falado precisa enviar quadros de áudio"
    assert all(0.0 <= quadro["rms"] <= 1.0 for quadro in quadros)
    assert all(len(quadro["bands"]) == 8 for quadro in quadros)
    assert any(quadro["rms"] > 0 for quadro in quadros)


def test_sem_audio_a_esfera_fica_em_repouso(make_client) -> None:
    with abrir_ws(make_client(_app(None))) as ws:
        receber(ws)
        eventos = _turno(ws)

    quadros = [evento for evento in eventos if evento.get("type") == "audio"]
    assert quadros[-1]["rms"] == 0
    assert quadros[-1]["bands"] == []
    assert all(quadro["rms"] == 0 for quadro in quadros)


def test_ws_nao_usa_random(make_client, monkeypatch) -> None:
    def _proibido() -> float:
        raise AssertionError("O envelope audio não pode usar random")

    monkeypatch.setattr(random, "random", _proibido)

    with abrir_ws(make_client(_app(FakeTTS(make_wav(0.06))))) as ws:
        receber(ws)
        eventos = _turno(ws)

    estados = [evento["value"] for evento in eventos if evento.get("type") == "state"]
    assert estados[-1] == "idle"
