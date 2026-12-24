"""Coletor de latência (Fase 0) e log por turno no WebSocket."""

from __future__ import annotations

import base64
import logging

from jarvis.ui.api import create_app
from jarvis.voice.latency import LatencyTrace
from voice_fakes import (
    FakeChatManager,
    FakeSTT,
    FakeTTS,
    abrir_ws,
    enviar,
    make_pcm16,
    make_wav,
    receber,
    receber_ate,
)


def _relogio(valores: list[float]):
    iterador = iter(valores)
    return lambda: next(iterador)


def test_coletor_calcula_intervalos_na_ordem_dos_marcos() -> None:
    trace = LatencyTrace(clock=_relogio([1.0, 1.4, 1.5, 2.1, 4.0, 4.0, 4.38, 4.5]))
    trace.mark("audio_end_recebido")
    trace.mark("stt_inicio")
    trace.mark("stt_fim")
    trace.mark("llm_primeiro_delta")
    trace.mark("llm_fim")
    trace.mark("tts_inicio")
    trace.mark("tts_fim")
    trace.mark("audio_enviado")

    assert list(trace.marks) == [
        "audio_end_recebido",
        "stt_inicio",
        "stt_fim",
        "llm_primeiro_delta",
        "llm_fim",
        "tts_inicio",
        "tts_fim",
        "audio_enviado",
    ]
    relatorio = trace.report()
    assert relatorio["stt"] == 100.0
    assert relatorio["llm_ttft"] == 600.0
    assert relatorio["llm_total"] == 2500.0
    assert relatorio["tts"] == 380.0
    assert relatorio["total"] == 3500.0
    linha = trace.format_line()
    assert linha.startswith("[VOICE-LATENCY] stt=100ms llm_ttft=600ms")
    assert "tts=380ms" in linha and "total=3500ms" in linha


def test_coletor_omite_marco_ausente_sem_quebrar() -> None:
    trace = LatencyTrace(clock=_relogio([0.0, 0.5, 0.8]))
    trace.mark("audio_end_recebido")
    trace.mark("llm_primeiro_delta")
    trace.mark("llm_fim")

    relatorio = trace.report()
    assert "stt" not in relatorio
    assert "tts" not in relatorio
    assert relatorio["llm_ttft"] == 500.0
    assert relatorio["total"] == 800.0
    assert "[VOICE-LATENCY]" in trace.format_line()


def test_primeiro_registro_do_marco_vence() -> None:
    trace = LatencyTrace(clock=_relogio([0.0, 1.0]))
    trace.mark("audio_end_recebido")
    trace.mark("audio_enviado")
    trace.mark("audio_enviado")
    assert trace.report()["total"] == 1000.0


def _app(stt=None, tts=None, **kwargs):
    return create_app(
        manager=FakeChatManager(),
        stt=stt or FakeSTT(),
        tts=tts,
        load_tts=False,
        **kwargs,
    )


def _turno_de_voz(ws) -> list[dict]:
    enviar(ws, type="audio_start", sample_rate=16000, format="pcm16", session_id="sess-ok")
    enviar(
        ws,
        type="audio_chunk",
        seq=0,
        data=base64.b64encode(make_pcm16()).decode("ascii"),
    )
    enviar(ws, type="audio_end", session_id="sess-ok")
    lidas: list[dict] = []
    for _ in range(200):
        mensagem = receber(ws)
        lidas.append(mensagem)
        if mensagem.get("type") == "state" and mensagem.get("value") == "idle":
            return lidas
    raise AssertionError("o turno não chegou ao estado idle")


def _config(**overrides):
    from jarvis.core.config import load_settings

    return load_settings(_env_file=None, **overrides)


def test_turno_de_voz_loga_latencia_com_flag_ligada(make_client, caplog) -> None:
    app = create_app(
        manager=FakeChatManager(),
        stt=FakeSTT(text="olá"),
        tts=FakeTTS(make_wav(0.08)),
        load_tts=False,
        settings=_config(voice_latency_log=True),
    )
    with caplog.at_level(logging.INFO, logger="jarvis.ui.routes_ws"):
        with abrir_ws(make_client(app)) as ws:
            receber(ws)
            _turno_de_voz(ws)

    linhas = [r.getMessage() for r in caplog.records if "[VOICE-LATENCY]" in r.getMessage()]
    assert len(linhas) == 1
    linha = linhas[0]
    for chave in ("stt=", "llm_ttft=", "llm_total=", "tts=", "total="):
        assert chave in linha


def test_turno_de_voz_nao_loga_com_flag_desligada(make_client, caplog) -> None:
    app = _app(tts=FakeTTS(make_wav(0.08)))
    with caplog.at_level(logging.INFO, logger="jarvis.ui.routes_ws"):
        with abrir_ws(make_client(app)) as ws:
            receber(ws)
            _turno_de_voz(ws)

    assert not any("[VOICE-LATENCY]" in r.getMessage() for r in caplog.records)
