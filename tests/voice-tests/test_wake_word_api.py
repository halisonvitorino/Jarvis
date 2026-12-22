"""Wake Word no ciclo de vida e no WebSocket (D-02).

O STT é um dublê: nenhum teste carrega modelo de voz e nenhum abre microfone.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from jarvis.core.config import load_settings
from jarvis.ui.api import create_app
from jarvis.ui.routes_ws import (
    WAKE_STEP_SAMPLES,
    WAKE_WINDOW_SAMPLES,
    _WakeWindowFeeder,
)
from voice_fakes import FakeChatManager, FakeSTT, abrir_ws, enviar, receber

#: Amostras por quadro enviado em /ws/voice (JSON abaixo de 64 KiB).
FRAME_SAMPLES = 4000


def _settings(tmp_path: Path, **overrides):
    return load_settings(
        _env_file=None,
        automation_enabled=False,
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
        memory_dir=tmp_path / "memory",
        chroma_path=tmp_path / "chroma",
        **overrides,
    )


def _app(tmp_path: Path, stt=None, **overrides):
    return create_app(
        manager=FakeChatManager(),
        stt=stt or FakeSTT(),
        load_tts=False,
        settings=_settings(tmp_path, **overrides),
    )


def _quadro(valor: float = 0.0) -> list[float]:
    return [valor] * FRAME_SAMPLES


def test_get_informa_disponivel_mesmo_com_a_escuta_desligada(make_client, tmp_path) -> None:
    with make_client(_app(tmp_path)) as client:
        resposta = client.get("/api/voice/wake-word")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "available": True,
        "listening": False,
        "phrase": "jarvis",
    }


def test_post_liga_e_desliga_a_escuta(make_client, tmp_path) -> None:
    with make_client(_app(tmp_path)) as client:
        ligar = client.post("/api/voice/wake-word", json={"enabled": True})
        assert ligar.status_code == 200
        assert ligar.json() == {"enabled": True}
        assert client.get("/api/voice/wake-word").json()["listening"] is True

        desligar = client.post("/api/voice/wake-word", json={"enabled": False})
        assert desligar.status_code == 200
        assert desligar.json() == {"enabled": False}
        assert client.get("/api/voice/wake-word").json()["listening"] is False


def test_configuracao_inicia_a_escuta_ligada(make_client, tmp_path) -> None:
    with make_client(_app(tmp_path, wake_word_enabled=True)) as client:
        assert client.get("/api/voice/wake-word").json()["listening"] is True


def test_post_devolve_503_quando_a_wake_word_nao_existe(
    make_client, tmp_path, monkeypatch
) -> None:
    import jarvis.ui.api as api_module

    monkeypatch.setattr(api_module, "_create_wake_word", lambda *args, **kwargs: None)

    with make_client(_app(tmp_path)) as client:
        resposta = client.post("/api/voice/wake-word", json={"enabled": True})
        status = client.get("/api/voice/wake-word")

    assert resposta.status_code == 503
    assert resposta.json()["error"] == "wake_word_unavailable"
    assert status.json()["available"] is False


def test_audio_no_ws_voice_aciona_a_wake_word_e_emite_evento(
    make_client, tmp_path
) -> None:
    stt = FakeSTT(text="Jarvis, tudo bem?")
    app = _app(tmp_path, stt=stt, wake_word_enabled=True)
    with make_client(app) as client:
        with abrir_ws(client, "/ws/voice") as ws:
            receber(ws)  # hello
            # Janela de 24000 amostras e avanço de 12000: 9 quadros geram 2 janelas.
            for _ in range(9):
                enviar(ws, type="audio", audio=_quadro(0.1))
            eventos: list[dict] = []
            for _ in range(40):
                mensagem = receber(ws)
                eventos.append(mensagem)
                if mensagem.get("type") == "wake":
                    break

    wakes = [evento for evento in eventos if evento.get("type") == "wake"]
    assert len(wakes) == 1
    assert wakes[0]["phrase"] == "jarvis"
    assert stt.calls, "o detector deveria transcrever as janelas recebidas"


def test_audio_com_wake_word_desligada_nao_dispara(
    make_client, tmp_path
) -> None:
    app = _app(tmp_path, stt=FakeSTT(text="jarvis"))
    with make_client(app) as client:
        with abrir_ws(client, "/ws/voice") as ws:
            receber(ws)  # hello
            for _ in range(9):
                enviar(ws, type="audio", audio=_quadro(0.1))
                assert receber(ws)["type"] == "audio"
            enviar(ws, type="ping")
            eventos: list[dict] = []
            for _ in range(5):
                mensagem = receber(ws)
                eventos.append(mensagem)
                if mensagem.get("type") == "pong":
                    break

    assert eventos[-1] == {"v": 1, "type": "pong"}
    assert all(evento.get("type") != "wake" for evento in eventos)


class _DetectorFalso:
    """Guarda as janelas que chegam pelo ``submit``."""

    def __init__(self, listening: bool = True) -> None:
        self.is_listening = listening
        self.janelas: list[list[float]] = []

    def submit(self, samples) -> None:  # noqa: ANN001 - contrato do detector
        if not self.is_listening:
            return
        self.janelas.append(list(samples))


def test_feeder_envia_janelas_sobrepostas_ao_detector() -> None:
    detector = _DetectorFalso()
    feeder = _WakeWindowFeeder(detector)

    feeder.feed(np.ones(WAKE_WINDOW_SAMPLES, dtype=np.float32))
    assert len(detector.janelas) == 1
    assert len(detector.janelas[0]) == WAKE_WINDOW_SAMPLES
    assert WAKE_STEP_SAMPLES < WAKE_WINDOW_SAMPLES

    feeder.feed(np.ones(WAKE_STEP_SAMPLES, dtype=np.float32))
    assert len(detector.janelas) == 2


def test_feeder_nao_guarda_amostras_com_escuta_desligada() -> None:
    detector = _DetectorFalso(listening=False)
    feeder = _WakeWindowFeeder(detector)

    feeder.feed(np.ones(WAKE_WINDOW_SAMPLES, dtype=np.float32))
    assert detector.janelas == []

    detector.is_listening = True
    feeder.feed(np.ones(WAKE_STEP_SAMPLES, dtype=np.float32))
    assert detector.janelas == []


def test_feeder_descarta_janela_silenciosa() -> None:
    detector = _DetectorFalso()
    feeder = _WakeWindowFeeder(detector, min_rms=0.05)

    feeder.feed(np.zeros(WAKE_WINDOW_SAMPLES, dtype=np.float32))
    assert detector.janelas == []

    feeder = _WakeWindowFeeder(detector, min_rms=0.05)
    feeder.feed(np.full(WAKE_WINDOW_SAMPLES, 0.2, dtype=np.float32))
    assert len(detector.janelas) == 1


def test_filtro_rms_da_configuracao_ignora_audio_baixo(make_client, tmp_path) -> None:
    stt = FakeSTT(text="Jarvis")
    app = _app(tmp_path, stt=stt, wake_word_enabled=True, wake_word_rms=0.5)
    with make_client(app) as client:
        with abrir_ws(client, "/ws/voice") as ws:
            receber(ws)  # hello
            for _ in range(9):
                enviar(ws, type="audio", audio=_quadro(0.1))
                assert receber(ws)["type"] == "audio"
            enviar(ws, type="ping")
            eventos: list[dict] = []
            for _ in range(5):
                mensagem = receber(ws)
                eventos.append(mensagem)
                if mensagem.get("type") == "pong":
                    break

    assert eventos[-1] == {"v": 1, "type": "pong"}
    assert all(evento.get("type") != "wake" for evento in eventos)
    assert stt.calls == []


def test_segunda_conexao_recebe_wake_busy_e_dona_libera_ao_fechar(
    make_client, tmp_path
) -> None:
    stt = FakeSTT(text="Jarvis")
    app = _app(tmp_path, stt=stt, wake_word_enabled=True)
    with make_client(app) as client:
        with abrir_ws(client, "/ws/voice") as dona:
            assert receber(dona)["type"] == "hello"
            with abrir_ws(client, "/ws/voice") as segunda:
                assert receber(segunda)["type"] == "hello"
                erro = receber(segunda)
            assert erro["type"] == "error"
            assert erro["code"] == "wake_busy"
            assert "outra aba" in erro["message"]
            enviar(dona, type="ping")
            assert receber(dona)["type"] == "pong"
        with abrir_ws(client, "/ws/voice") as nova:
            assert receber(nova)["type"] == "hello"
            for _ in range(9):
                enviar(nova, type="audio", audio=_quadro(0.1))
            eventos = []
            for _ in range(40):
                mensagem = receber(nova)
                eventos.append(mensagem)
                if mensagem.get("type") == "wake":
                    break

    assert any(evento.get("type") == "wake" for evento in eventos)
