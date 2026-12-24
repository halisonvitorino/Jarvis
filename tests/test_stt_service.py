"""Carga única do modelo STT, prazo e códigos de erro estáveis (D-002).

Os modelos são dublês. Nenhum teste baixa modelo de voz.
"""

from __future__ import annotations

import sys
import types

import pytest

from jarvis.ui.api import create_app
from jarvis.voice.stt import SpeechToText, STTUnavailableError
from voice_fakes import (
    FakeChatManager,
    FakeSTT,
    UnavailableSTT,
    abrir_ws,
    enviar,
    make_pcm16,
    receber,
)


class _Segment:
    text = " olá"


class _CountingModel:
    """Modelo Whisper falso que conta as construções."""

    construcoes = 0
    segmentos: list[object] = []
    model_kwargs: dict[str, object] = {}
    transcribe_kwargs: dict[str, object] = {}

    def __init__(self, *args, **kwargs) -> None:
        type(self).construcoes += 1
        type(self).model_kwargs = dict(kwargs)

    def transcribe(  # noqa: ANN001
        self, audio, language=None, vad_filter=True, initial_prompt=None, beam_size=None
    ):
        type(self).transcribe_kwargs = {"beam_size": beam_size}
        return iter(type(self).segmentos), None


def _instalar_whisper(monkeypatch: pytest.MonkeyPatch, modelo: object) -> None:
    modulo = types.ModuleType("faster_whisper")
    modulo.WhisperModel = modelo  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", modulo)


def _wav() -> bytes:
    from voice_fakes import make_wav

    return make_wav(0.05)


def _app(stt):
    return create_app(manager=FakeChatManager(), stt=stt, load_tts=False)


def _falar(ws, texto_bloco: bytes | None = None) -> list[dict]:
    import base64

    enviar(
        ws,
        type="audio_start",
        sample_rate=16000,
        format="pcm16",
        session_id="sess-ok",
    )
    enviar(
        ws,
        type="audio_chunk",
        seq=0,
        data=base64.b64encode(texto_bloco or make_pcm16()).decode("ascii"),
    )
    enviar(ws, type="audio_end", session_id="sess-ok")
    eventos: list[dict] = []
    for _ in range(40):
        mensagem = receber(ws)
        eventos.append(mensagem)
        if mensagem.get("type") in {"transcript", "error"}:
            break
    return eventos


def test_duas_falas_usam_o_mesmo_modelo(monkeypatch) -> None:
    _CountingModel.construcoes = 0
    _CountingModel.segmentos = [_Segment()]
    _instalar_whisper(monkeypatch, _CountingModel)

    stt = SpeechToText(model_size="base", language="pt")
    assert stt.transcribe_from_bytes(_wav()) == "olá"
    assert stt.transcribe_from_bytes(_wav()) == "olá"

    assert _CountingModel.construcoes == 1
    assert stt.is_loaded is True
    assert stt.is_loading is False


def test_pacote_ausente_levanta_erro_proprio(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", types.ModuleType("faster_whisper"))

    stt = SpeechToText()
    with pytest.raises(STTUnavailableError):
        stt.load_model()


def test_audio_sem_fala_devolve_texto_vazio(monkeypatch) -> None:
    _CountingModel.construcoes = 0
    _CountingModel.segmentos = []
    _instalar_whisper(monkeypatch, _CountingModel)

    assert SpeechToText().transcribe_from_bytes(_wav()) == ""


def test_cliente_recebe_stt_unavailable(make_client) -> None:
    with abrir_ws(make_client(_app(UnavailableSTT()))) as ws:
        ws.receive_text()
        eventos = _falar(ws)

    assert eventos[-1]["type"] == "error"
    assert eventos[-1]["code"] == "stt_unavailable"


def test_cliente_recebe_stt_timeout(make_client) -> None:
    stt = FakeSTT(delay=0.5, timeout_seconds=0.05)
    with abrir_ws(make_client(_app(stt))) as ws:
        ws.receive_text()
        eventos = _falar(ws)

    assert eventos[-1]["type"] == "error"
    assert eventos[-1]["code"] == "stt_timeout"


def test_modelo_em_carga_avisa_o_cliente(make_client) -> None:
    stt = FakeSTT(loading=True)
    with abrir_ws(make_client(_app(stt))) as ws:
        ws.receive_text()
        eventos = _falar(ws)

    assert eventos[-1]["code"] == "stt_loading"

def test_transcricao_de_bytes_diferente_de_16k(monkeypatch) -> None:
    """A taxa real vem do WAV: 48 kHz vira 16 kHz antes do modelo."""
    from voice_fakes import make_wav

    _CountingModel.construcoes = 0
    _CountingModel.segmentos = [_Segment()]
    _instalar_whisper(monkeypatch, _CountingModel)

    texto = SpeechToText().transcribe_from_bytes(make_wav(0.05, rate=48000), 48000)

    assert texto == "olá"


def test_beam_size_e_cpu_threads_sao_repassados(monkeypatch) -> None:
    from voice_fakes import make_wav

    _CountingModel.segmentos = [_Segment()]
    _instalar_whisper(monkeypatch, _CountingModel)

    stt = SpeechToText(beam_size=1, cpu_threads=2)
    stt.transcribe_from_bytes(make_wav(0.05))
    stt.transcribe_from_bytes(make_wav(0.05))

    assert _CountingModel.model_kwargs.get("cpu_threads") == 2
    assert _CountingModel.transcribe_kwargs.get("beam_size") == 1


def test_padrao_cpu_threads_omite_kwarg(monkeypatch) -> None:
    _CountingModel.segmentos = [_Segment()]
    _instalar_whisper(monkeypatch, _CountingModel)

    SpeechToText().load_model()

    assert "cpu_threads" not in _CountingModel.model_kwargs


def test_app_repassa_configuracoes_do_stt(monkeypatch) -> None:
    from jarvis.core.config import load_settings
    from jarvis.ui import api as api_module

    capturado: dict[str, object] = {}

    class _Captura:
        def __init__(self, **kwargs) -> None:
            capturado.update(kwargs)

        def transcribe_from_bytes(self, *args, **kwargs) -> str:  # noqa: ANN002, ANN003
            return ""

    monkeypatch.setattr(api_module, "SpeechToText", _Captura)
    settings = load_settings(
        _env_file=None, stt_beam_size=1, stt_cpu_threads=3, stt_warmup=False
    )
    api_module.create_app(manager=FakeChatManager(), settings=settings, load_tts=False)

    assert capturado["beam_size"] == 1
    assert capturado["cpu_threads"] == 3


def test_warmup_do_stt_carrega_o_modelo_e_nao_derruba_o_app() -> None:
    import threading

    from jarvis.ui.api import _warm_up_stt

    carregado = threading.Event()

    class _WarmSTT:
        def load_model(self) -> None:
            carregado.set()

    _warm_up_stt(_WarmSTT())
    assert carregado.is_set()

    class _BrokenSTT:
        def load_model(self) -> None:
            raise RuntimeError("falha")

    _warm_up_stt(_BrokenSTT())
    _warm_up_stt(object())
