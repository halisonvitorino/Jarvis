"""Frases de espera e cache de síntese (Fase 5)."""

from __future__ import annotations

import asyncio
import base64
import time

from api_fixtures import api_client
from jarvis.core.config import load_settings
from jarvis.ui.api import create_app
from jarvis.ui.routes_ws import _play_filler_after
from jarvis.voice.filler import FillerBank
from jarvis.voice.tts_cache import TTSCache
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


def test_filler_bank_primed_e_rodizio() -> None:
    class _TTSVariado:
        def __init__(self) -> None:
            self.texts: list[str] = []

        def synthesize_bytes(self, text: str) -> bytes:
            self.texts.append(text)
            return make_wav(0.03, frequency=200.0 * len(self.texts))

    bank = FillerBank(["Hum, deixa eu ver.", "Um instante."])
    tts = _TTSVariado()
    assert bank.prime(tts) == 2  # type: ignore[arg-type]
    assert tts.texts == ["Hum, deixa eu ver.", "Um instante."]
    first = bank.next_wav()
    second = bank.next_wav()
    third = bank.next_wav()
    assert first and second and third
    assert first != second
    assert third == first


def test_filler_bank_ignora_falha_de_sintese() -> None:
    bank = FillerBank(["Um instante."])
    assert bank.prime(BrokenTTS()) == 0
    assert bank.next_wav() is None


def test_cache_so_aceita_frases_do_sistema_e_tem_limite() -> None:
    cache = TTSCache(max_entries=2, max_bytes=10000)
    wav = make_wav(0.02)
    assert cache.put("Sim, Halison?", wav) is True
    assert cache.get(" Sim, Halison? ") == wav
    assert cache.put("fala do usuário", wav) is False
    assert cache.get("fala do usuário") is None
    assert cache.put("Um instante.", wav) is True
    assert cache.put("Hum, deixa eu ver.", wav) is True
    assert len(cache) == 2
    assert cache.get("Sim, Halison?") is None
    cache.clear()
    assert len(cache) == 0


def test_speak_cacheia_so_frases_do_sistema() -> None:
    tts = FakeTTS()
    client = api_client(tts=tts)

    for _ in range(2):
        assert client.post("/api/voice/speak", json={"text": "Sim, Halison?"}).status_code == 200
    assert tts.texts == ["Sim, Halison?"]

    for _ in range(2):
        assert client.post("/api/voice/speak", json={"text": "texto qualquer"}).status_code == 200
    assert tts.texts == ["Sim, Halison?", "texto qualquer", "texto qualquer"]


def test_filler_so_dispara_depois_do_prazo_e_uma_vez() -> None:
    class _Pipeline:
        def __init__(self) -> None:
            self.wavs: list[bytes] = []

        async def emit_filler(self, wav: bytes) -> bool:
            self.wavs.append(wav)
            return True

    class _Bank:
        def __init__(self) -> None:
            self.calls = 0

        def next_wav(self) -> bytes:
            self.calls += 1
            return b"wav"

    async def _run() -> None:
        first = asyncio.Event()
        pipeline = _Pipeline()
        bank = _Bank()
        await _play_filler_after(pipeline, bank, first, 10, None)
        assert pipeline.wavs == [b"wav"]

        # Cancelamento antes do prazo impede o disparo.
        cancel = asyncio.Event()
        cancel.set()
        pipeline2 = _Pipeline()
        bank2 = _Bank()
        await _play_filler_after(
            pipeline2, bank2, asyncio.Event(), 0, cancel
        )
        assert pipeline2.wavs == []

        # Resposta que já começou não toca espera.
        first3 = asyncio.Event()
        first3.set()
        pipeline3 = _Pipeline()
        bank3 = _Bank()
        await _play_filler_after(pipeline3, bank3, first3, 1000, None)
        assert pipeline3.wavs == []

    asyncio.run(_run())


class _ManagerLento(FakeChatManager):
    def __init__(self, delay: float, response: str = "Olá, mundo.") -> None:
        super().__init__(response=response)
        self.delay = delay

    def chat_stream(self, session_id: str, message: str, voice_mode: bool = False):
        time.sleep(self.delay)
        yield from super().chat_stream(session_id, message, voice_mode)


def _app(tts, manager, delay_ms=50, bank=None):
    settings = load_settings(
        _env_file=None,
        voice_filler_delay_ms=delay_ms,
        voice_filler_enabled=bank is not None,
    )
    return create_app(
        manager=manager,
        stt=FakeSTT(),
        tts=tts,
        load_tts=False,
        settings=settings,
        voice_fillers=bank,
    )


def _turno(ws) -> list[dict]:
    eventos: list[dict] = []
    for _ in range(200):
        mensagem = receber(ws)
        eventos.append(mensagem)
        if mensagem.get("type") == "state" and mensagem.get("value") == "idle":
            return eventos
    raise AssertionError("turno sem idle")


def test_filler_toca_quando_o_llm_demora(make_client) -> None:
    bank = FillerBank(["Hum, deixa eu ver."])
    filler_wav = make_wav(0.03)
    bank.prime(FakeTTS(filler_wav))
    tts = FakeTTS(make_wav(0.06))

    with abrir_ws(make_client(_app(tts, _ManagerLento(0.25), bank=bank))) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="oi", session_id="sess-ok")
        eventos = _turno(ws)

    audios = [e for e in eventos if e.get("type") == "speech_audio"]
    assert len(audios) == 2
    assert [a["seq"] for a in audios] == [0, 1]
    assert base64.b64decode(audios[0]["data"]) == filler_wav
    assert base64.b64decode(audios[1]["data"]) == make_wav(0.06)
    assert tts.texts == ["Olá, mundo."]


def test_filler_nao_toca_quando_a_resposta_e_rapida(make_client) -> None:
    bank = FillerBank(["Hum, deixa eu ver."])
    bank.prime(FakeTTS(make_wav(0.03)))
    tts = FakeTTS(make_wav(0.06))

    with abrir_ws(make_client(_app(tts, FakeChatManager("Olá, mundo."), delay_ms=500, bank=bank))) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="oi", session_id="sess-ok")
        eventos = _turno(ws)

    audios = [e for e in eventos if e.get("type") == "speech_audio"]
    assert len(audios) == 1
    assert base64.b64decode(audios[0]["data"]) == make_wav(0.06)
