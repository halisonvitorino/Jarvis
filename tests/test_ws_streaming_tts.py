"""TTS por frases em streaming no /ws/chat (Fase 2).

O TTS é um dublê. Nenhum teste carrega Piper nem reproduz som.
"""

from __future__ import annotations

import base64
import time

from jarvis.core.config import load_settings
from jarvis.ui.api import create_app
from voice_fakes import (
    BrokenTTS,
    FakeChatManager,
    FakeSTT,
    FakeTTS,
    abrir_ws,
    enviar,
    make_wav,
    receber,
)


def _app(tts=None, manager=None, **settings_overrides):
    settings = load_settings(_env_file=None, **settings_overrides) if settings_overrides else None
    return create_app(
        manager=manager or FakeChatManager(),
        stt=FakeSTT(),
        tts=tts,
        load_tts=False,
        settings=settings,
    )


def _ler_turno(ws, limite: int = 400) -> list[dict]:
    eventos: list[dict] = []
    for _ in range(limite):
        mensagem = receber(ws)
        eventos.append(mensagem)
        if mensagem.get("type") == "state" and mensagem.get("value") == "idle":
            return eventos
    raise AssertionError("o turno não chegou ao estado idle")


def test_frases_geram_audios_em_ordem_com_envelope(make_client) -> None:
    resposta = "Primeira frase. Segunda frase. Terceira frase!"
    manager = FakeChatManager(response=resposta)
    tts = FakeTTS(make_wav(0.08))
    with abrir_ws(make_client(_app(tts=tts, manager=manager))) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="olá", session_id="sess-ok")
        eventos = _ler_turno(ws)

    audios = [e for e in eventos if e.get("type") == "speech_audio"]
    assert [a["seq"] for a in audios] == [0, 1, 2]
    assert tts.texts == ["Primeira frase.", "Segunda frase.", "Terceira frase!"]
    assert len(audios) == len(set(tts.texts)), "não pode haver síntese duplicada"
    assert all(base64.b64decode(a["data"])[:4] == b"RIFF" for a in audios)
    assert all(a["turn_id"] for a in audios)
    assert all(a["final"] is False for a in audios)
    quadros = [e for e in eventos if e.get("type") == "audio" and e.get("bands")]
    assert quadros and all(len(q["bands"]) == 8 for q in quadros)
    estados = [e["value"] for e in eventos if e.get("type") == "state"]
    assert estados == ["thinking", "speaking", "idle"]
    caption_final = [e for e in eventos if e.get("type") == "caption" and e.get("final")]
    assert caption_final and caption_final[-1]["text"] == resposta


def test_primeira_frase_falada_antes_do_fim_do_stream(make_client) -> None:
    """O primeiro speech_audio sai enquanto o LLM ainda gera o resto."""

    class _ManagerLento(FakeChatManager):
        def chat_stream(self, session_id: str, message: str, voice_mode: bool = False):
            yield {"type": "delta", "text": "Primeira frase."}
            time.sleep(0.4)
            yield {"type": "delta", "text": " Segunda frase."}
            yield {
                "type": "done",
                "result": {
                    "session_id": session_id,
                    "title": "x",
                    "response": "Primeira frase. Segunda frase.",
                    "model": "fake",
                },
            }

    tts = FakeTTS(make_wav(0.06))
    with abrir_ws(make_client(_app(tts=tts, manager=_ManagerLento()))) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="olá", session_id="sess-ok")
        eventos = []
        for _ in range(10):
            mensagem = receber(ws)
            eventos.append(mensagem)
            if mensagem.get("type") == "speech_audio":
                break
            if mensagem.get("type") == "caption" and mensagem.get("final"):
                raise AssertionError("o caption final chegou antes do primeiro áudio")

    assert eventos[-1]["type"] == "speech_audio"


def test_cancelar_no_meio_para_de_enviar_audios(make_client) -> None:
    tts = FakeTTS(make_wav(1.0))
    with abrir_ws(make_client(_app(tts=tts))) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="olá", session_id="sess-ok")
        for _ in range(50):
            mensagem = receber(ws)
            if mensagem.get("type") == "speech_audio":
                break
        turn_id = mensagem["turn_id"]

        enviar(ws, type="user_text", text="segunda", session_id="sess-ok")
        depois: list[dict] = []
        for _ in range(100):
            mensagem = receber(ws)
            depois.append(mensagem)
            if (
                mensagem.get("type") == "transcript"
                and mensagem.get("text") == "segunda"
            ):
                break

    # Nada do turno cancelado deve chegar depois da interrupção.
    assert not [
        e
        for e in depois
        if e.get("type") == "speech_audio" and e.get("turn_id") == turn_id
    ]
    assert "idle" not in [e.get("value") for e in depois if e.get("type") == "state"]


def test_tts_quebrado_cai_para_voz_do_navegador(make_client) -> None:
    tts = BrokenTTS()
    with abrir_ws(make_client(_app(tts=tts))) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="olá", session_id="sess-ok")
        eventos = _ler_turno(ws)

    assert not [e for e in eventos if e.get("type") == "speech_audio"]
    estados = [e["value"] for e in eventos if e.get("type") == "state"]
    assert estados == ["thinking", "speaking", "idle"]
    assert any(e.get("type") == "caption" and e.get("final") for e in eventos)


def test_flag_desligada_volta_ao_caminho_antigo(make_client) -> None:
    tts = FakeTTS(make_wav(0.08))
    app = _app(tts=tts, manager=FakeChatManager("Olá, mundo"), tts_streaming=False)
    with abrir_ws(make_client(app)) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="olá", session_id="sess-ok")
        eventos = _ler_turno(ws)

    assert not [e for e in eventos if e.get("type") == "speech_audio"]
    assert tts.texts == ["Olá, mundo"]
    estado = [e for e in eventos if e.get("type") == "state"][0]
    assert "stream_tts" not in estado


def test_turno_de_voz_repassa_voice_mode_e_mantem_seq(make_client) -> None:
    class _ManagerVoz(FakeChatManager):
        def __init__(self) -> None:
            super().__init__(response="Certo. Feito.")
            self.modos: list[bool] = []

        def chat_stream(self, session_id: str, message: str, voice_mode: bool = False):
            self.modos.append(voice_mode)
            yield from super().chat_stream(session_id, message, voice_mode)

    manager = _ManagerVoz()
    with abrir_ws(make_client(_app(tts=FakeTTS(make_wav(0.06)), manager=manager))) as ws:
        receber(ws)
        enviar(ws, type="audio_start", sample_rate=16000, format="pcm16", session_id="sess-ok")
        enviar(
            ws,
            type="audio_chunk",
            seq=0,
            data=base64.b64encode(b"\x00\x00" * 200).decode("ascii"),
        )
        enviar(ws, type="audio_end", session_id="sess-ok")
        _ler_turno(ws)

    assert manager.modos == [True]
