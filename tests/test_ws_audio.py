"""Canal de áudio do navegador para o backend (D-001).

O STT é um dublê. Nenhum teste carrega modelo de voz.
"""

from __future__ import annotations

import base64
from pathlib import Path

from jarvis.ui.api import create_app
from jarvis.ui.ws_protocol import MAX_UTTERANCE_BYTES
from jarvis.voice.utterance import temporary_audio
from voice_fakes import (
    FakeChatManager,
    FakeSTT,
    abrir_ws,
    enviar,
    make_pcm16,
    receber,
    receber_ate,
)


def _app(stt=None, manager=None):
    return create_app(
        manager=manager or FakeChatManager(),
        stt=stt or FakeSTT(),
        load_tts=False,
    )


def _bloco(seq: int, pcm: bytes | None = None) -> dict[str, object]:
    return {
        "type": "audio_chunk",
        "seq": seq,
        "data": base64.b64encode(pcm or make_pcm16()).decode("ascii"),
    }


def _iniciar(ws, rate: int = 16000) -> None:
    enviar(
        ws,
        type="audio_start",
        sample_rate=rate,
        format="pcm16",
        session_id="sess-ok",
    )


def test_fala_curta_vira_transcricao(make_client) -> None:
    stt = FakeSTT(text="olá")
    manager = FakeChatManager()
    with abrir_ws(make_client(_app(stt, manager))) as ws:
        receber(ws)  # hello
        _iniciar(ws)
        enviar(ws, **_bloco(0))
        enviar(ws, type="audio_end", session_id="sess-ok")
        eventos = receber_ate(ws, "transcript")

    assert eventos[0] == {"v": 1, "type": "state", "value": "listening"}
    assert eventos[1]["type"] == "audio"
    assert len(eventos[1]["bands"]) == 8
    assert eventos[-1]["type"] == "transcript"
    assert eventos[-1]["text"] == "olá"
    assert manager.chat_recebido == [("sess-ok", "olá")]
    assert stt.calls and stt.calls[0][0] > 0


def test_base64_invalido_gera_erro_e_mantem_conexao(make_client) -> None:
    with abrir_ws(make_client(_app())) as ws:
        receber(ws)
        _iniciar(ws)
        assert receber(ws)["value"] == "listening"
        enviar(ws, type="audio_chunk", seq=0, data="não-é-base64")
        erro = receber(ws)

        enviar(ws, type="ping")
        pong = receber(ws)

    assert erro["type"] == "error"
    assert erro["code"] == "invalid_audio"
    assert pong == {"v": 1, "type": "pong"}


def test_sequencia_repetida_gera_erro(make_client) -> None:
    with abrir_ws(make_client(_app())) as ws:
        receber(ws)
        _iniciar(ws)
        assert receber(ws)["value"] == "listening"
        enviar(ws, **_bloco(1))
        assert receber(ws)["type"] == "audio"
        enviar(ws, **_bloco(1))
        erro = receber(ws)

    assert erro["code"] == "invalid_sequence"


def test_audio_end_sem_start_gera_erro_de_estado(make_client) -> None:
    with abrir_ws(make_client(_app())) as ws:
        receber(ws)
        enviar(ws, type="audio_end", session_id="sess-ok")
        erro = receber(ws)
        enviar(ws, type="ping")
        pong = receber(ws)

    assert erro["code"] == "invalid_state"
    assert pong["type"] == "pong"


def test_fala_acima_do_limite_gera_audio_too_large(make_client) -> None:
    bloco = base64.b64encode(bytes(45000)).decode("ascii")
    with abrir_ws(make_client(_app())) as ws:
        receber(ws)
        _iniciar(ws)
        assert receber(ws)["value"] == "listening"
        erro = None
        for seq in range(128):
            enviar(ws, type="audio_chunk", seq=seq, data=bloco)
            mensagem = receber(ws)
            if mensagem.get("type") == "error":
                erro = mensagem
                break

    assert erro is not None
    assert erro["code"] == "audio_too_large"


def test_limite_de_bytes_do_protocolo() -> None:
    assert MAX_UTTERANCE_BYTES == 2 * 1024 * 1024


def test_nenhum_arquivo_de_audio_fica_no_disco(make_client, tmp_path) -> None:
    pasta_dados = Path("data")
    antes = sorted(path.name for path in pasta_dados.glob("**/*"))

    with abrir_ws(make_client(_app())) as ws:
        receber(ws)
        _iniciar(ws)
        enviar(ws, **_bloco(0))
        enviar(ws, type="audio_end", session_id="sess-ok")
        receber_ate(ws, "transcript")

    depois = sorted(path.name for path in pasta_dados.glob("**/*"))
    assert antes == depois

    with temporary_audio(make_wav_bytes(), directory=tmp_path) as arquivo:
        assert arquivo.exists()
        assert arquivo.parent == tmp_path
    assert not arquivo.exists()


def make_wav_bytes() -> bytes:
    from voice_fakes import make_wav

    return make_wav(0.05)
