"""Endpoint por Silero VAD no servidor (Fase 3 do plano de latência)."""

from __future__ import annotations

import base64

import numpy as np
import pytest

from jarvis.core.config import ConfigurationError, load_settings
from jarvis.ui.api import create_app
from jarvis.voice.vad import (
    EndpointDetector,
    ServerVadEndpoint,
    SileroOnnxEngine,
    SileroUnavailableError,
    WINDOW_MS,
)
from voice_fakes import (
    FakeChatManager,
    FakeSTT,
    abrir_ws,
    enviar,
    make_pcm16,
    receber,
    receber_ate,
)


class _ScriptedEngine:
    """Devolve fala nas primeiras ``speech_windows`` janelas e silêncio depois."""

    def __init__(self, speech_windows: int = 9, fail: bool = False) -> None:
        self.speech_windows = speech_windows
        self.fail = fail
        self.calls = 0

    def new_state(self) -> dict[str, int]:
        return {"window": 0}

    def probability(self, window: np.ndarray, state: dict[str, int]) -> float:
        if self.fail:
            raise RuntimeError("falha simulada do motor")
        index = state["window"]
        state["window"] = index + 1
        self.calls += 1
        return 0.9 if index < self.speech_windows else 0.0


def _settings(**overrides):
    return load_settings(_env_file=None, **overrides)


def _app(vad_engine=None, **settings_overrides):
    return create_app(
        manager=FakeChatManager("Olá, mundo"),
        stt=FakeSTT(text="olá"),
        load_tts=False,
        settings=_settings(**settings_overrides),
        vad_engine=vad_engine,
    )


def _chunk(seq: int, seconds: float = 0.1) -> dict[str, object]:
    pcm = make_pcm16(seconds=seconds, rate=16000)
    return {
        "type": "audio_chunk",
        "seq": seq,
        "data": base64.b64encode(pcm).decode("ascii"),
    }


def _push_windows(detector: EndpointDetector, probabilities: list[float]) -> list[int]:
    """Devolve os índices das janelas em que o endpoint disparou."""
    fired: list[int] = []
    for index, probability in enumerate(probabilities):
        if detector.push(probability):
            fired.append(index)
    return fired


def test_fala_continua_nunca_dispara_endpoint() -> None:
    detector = EndpointDetector(threshold=0.5, silence_ms=650, min_speech_ms=200)
    fired = _push_windows(detector, [0.9] * 100)
    assert fired == []
    assert detector.triggered is False


def test_so_ruido_nunca_dispara_endpoint() -> None:
    detector = EndpointDetector(threshold=0.5, silence_ms=650, min_speech_ms=200)
    fired = _push_windows(detector, [0.1, 0.2, 0.49, 0.3] * 100)
    assert fired == []
    assert detector.triggered is False


def test_fala_curta_abaixo_do_minimo_nao_dispara() -> None:
    detector = EndpointDetector(threshold=0.5, silence_ms=650, min_speech_ms=200)
    # 5 janelas = 160 ms de fala (< 200 ms) e depois silêncio longo.
    fired = _push_windows(detector, [0.9] * 5 + [0.0] * 60)
    assert fired == []


def test_pausa_curta_no_meio_da_frase_nao_encerra() -> None:
    detector = EndpointDetector(threshold=0.5, silence_ms=600, min_speech_ms=200)
    # 400 ms de fala, pausa de 512 ms (< 600 ms), mais 400 ms de fala.
    probabilities = [0.9] * 12 + [0.0] * 16 + [0.9] * 12
    fired = _push_windows(detector, probabilities)
    assert fired == []
    assert detector.accumulated_silence_ms == 0.0


def test_pausa_longa_depois_de_fala_dispara_uma_vez() -> None:
    detector = EndpointDetector(threshold=0.5, silence_ms=600, min_speech_ms=200)
    # 320 ms de fala e silêncio contínuo: 600 ms exige 19 janelas (608 ms).
    probabilities = [0.9] * 10 + [0.0] * 40
    fired = _push_windows(detector, probabilities)
    assert len(fired) == 1
    assert fired[0] == 10 + 18
    assert detector.triggered is True
    assert detector.accumulated_silence_ms >= 600


def test_reset_rearma_o_detector() -> None:
    detector = EndpointDetector(threshold=0.5, silence_ms=650, min_speech_ms=200)
    assert _push_windows(detector, [0.9] * 10 + [0.0] * 30) != []
    detector.reset()
    assert detector.triggered is False
    assert detector.speech_ms == 0.0
    assert _push_windows(detector, [0.9] * 10 + [0.0] * 30) != []


def test_endpoint_streaming_mantem_sobra_entre_blocos() -> None:
    engine = _ScriptedEngine(speech_windows=9)
    endpoint = ServerVadEndpoint(engine, threshold=0.5, silence_ms=650, min_speech_ms=200)
    pcm = make_pcm16(seconds=0.1, rate=16000)
    assert endpoint.feed_pcm16(pcm, 16000) is False
    assert endpoint.feed_pcm16(pcm, 16000) is False
    assert endpoint.feed_pcm16(pcm, 16000) is False
    assert endpoint.windows == 9
    # Restante de 192 amostras soma com os 1600 do próximo bloco.
    for _ in range(10):
        if endpoint.feed_pcm16(pcm, 16000):
            break
    assert endpoint.ended is True
    assert endpoint.detector.accumulated_silence_ms >= 650


def test_endpoint_reamostra_para_16k() -> None:
    engine = _ScriptedEngine(speech_windows=3)
    endpoint = ServerVadEndpoint(engine, threshold=0.5, silence_ms=650, min_speech_ms=100)
    # 200 ms a 48 kHz viram 3200 amostras a 16 kHz = 6 janelas.
    pcm = make_pcm16(seconds=0.2, rate=48000)
    endpoint.feed_pcm16(pcm, 48000)
    assert endpoint.windows == 6


def test_silero_onnx_carrega_e_devolve_probabilidade() -> None:
    if SileroOnnxEngine.default_model_path() is None:
        pytest.skip("modelo Silero do faster-whisper não está instalado")
    engine = SileroOnnxEngine()
    try:
        engine.ensure_loaded()
    except SileroUnavailableError as exc:
        pytest.skip(str(exc))
    window = np.zeros(512, dtype=np.float32)
    state = engine.new_state()
    first = engine.probability(window, state)
    second = engine.probability(window, state)
    assert 0.0 <= first <= 1.0
    assert 0.0 <= second <= 1.0
    # Silêncio puro não pode disparar a regra de endpoint.
    detector = EndpointDetector(threshold=0.5, silence_ms=650, min_speech_ms=200)
    assert not any(detector.push(engine.probability(window, state)) for _ in range(40))


def test_config_vad_exige_silencio_na_faixa() -> None:
    with pytest.raises(ConfigurationError):
        load_settings(_env_file=None, voice_vad_silence_ms=400)
    assert _settings(voice_vad=True).voice_vad_silence_ms == 600


def test_ws_vad_finaliza_fala_e_envia_endpoint(make_client) -> None:
    engine = _ScriptedEngine(speech_windows=9)
    with abrir_ws(make_client(_app(vad_engine=engine, voice_vad=True))) as ws:
        receber(ws)  # hello
        enviar(
            ws,
            type="audio_start",
            sample_rate=16000,
            format="pcm16",
            session_id="sess-ok",
        )
        assert receber(ws)["value"] == "listening"
        for seq in range(12):
            enviar(ws, **_chunk(seq))
        eventos = receber_ate(ws, "transcript")

    assert eventos[0]["type"] == "audio"
    endpoints = [e for e in eventos if e.get("type") == "endpoint"]
    assert endpoints == [{"v": 1, "type": "endpoint", "reason": "vad"}]
    assert not any(e.get("type") == "error" for e in eventos)
    transcript = eventos[-1]
    assert transcript["text"] == "olá"


def test_ws_vad_ignora_bloco_atrasado_sem_erro(make_client) -> None:
    engine = _ScriptedEngine(speech_windows=9)
    with abrir_ws(make_client(_app(vad_engine=engine, voice_vad=True))) as ws:
        receber(ws)
        enviar(
            ws,
            type="audio_start",
            sample_rate=16000,
            format="pcm16",
            session_id="sess-ok",
        )
        receber(ws)
        for seq in range(10):
            enviar(ws, **_chunk(seq))
        primeiros = receber_ate(ws, "transcript")
        # Cliente ainda não processou ``endpoint`` e manda um bloco/audio_end.
        enviar(ws, **_chunk(10))
        enviar(ws, type="audio_end", session_id="sess-ok")
        enviar(ws, type="ping")
        depois = receber_ate(ws, "pong", limite=80)

    eventos = primeiros + depois
    assert not any(e.get("type") == "error" for e in eventos)
    assert len([e for e in eventos if e.get("type") == "endpoint"]) == 1


def test_ws_vad_falha_mantem_audio_end_do_cliente(make_client) -> None:
    engine = _ScriptedEngine(fail=True)
    with abrir_ws(make_client(_app(vad_engine=engine, voice_vad=True))) as ws:
        receber(ws)
        enviar(
            ws,
            type="audio_start",
            sample_rate=16000,
            format="pcm16",
            session_id="sess-ok",
        )
        receber(ws)
        enviar(ws, **_chunk(0))
        receber(ws)  # audio
        enviar(ws, type="audio_end", session_id="sess-ok")
        eventos = receber_ate(ws, "transcript")

    assert not any(e.get("type") in {"endpoint", "error"} for e in eventos)
    assert eventos[-1]["text"] == "olá"


def test_ws_vad_desligado_nao_envia_endpoint(make_client) -> None:
    engine = _ScriptedEngine(speech_windows=3)
    with abrir_ws(make_client(_app(vad_engine=engine))) as ws:
        receber(ws)
        enviar(
            ws,
            type="audio_start",
            sample_rate=16000,
            format="pcm16",
            session_id="sess-ok",
        )
        receber(ws)
        for seq in range(6):
            enviar(ws, **_chunk(seq))
        enviar(ws, type="audio_end", session_id="sess-ok")
        eventos = receber_ate(ws, "transcript")

    assert engine.calls == 0
    assert not any(e.get("type") == "endpoint" for e in eventos)
    assert eventos[-1]["text"] == "olá"


def test_janela_do_detector_tem_32ms() -> None:
    assert WINDOW_MS == pytest.approx(32.0)
