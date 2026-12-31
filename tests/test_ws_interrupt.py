"""Interrupção por voz no /ws/chat.

Enquanto o JARVIS fala, uma fala nova (`audio_start`) ou um texto novo
(`user_text`) corta a fala do turno atual. O turno interrompido não manda
``idle``; a captura nova segue com ``listening``. O TTS é um dublê que devolve
um WAV de 2 s. Nenhum som é reproduzido.
"""

from __future__ import annotations

import base64

from jarvis.ui.api import create_app
from jarvis.voice.wake_word import WakeWordDetector
from voice_fakes import (
    FakeChatManager,
    FakeSTT,
    FakeTTS,
    abrir_ws,
    enviar,
    make_pcm16,
    make_wav,
    receber,
)


def _app(tts=None, stt=None, manager=None):
    return create_app(
        manager=manager or FakeChatManager(),
        stt=stt or FakeSTT(),
        tts=tts,
        load_tts=False,
    )


def _ler_ate(ws, condicao, limite: int = 200) -> list[dict]:
    lidas: list[dict] = []
    for _ in range(limite):
        mensagem = receber(ws)
        lidas.append(mensagem)
        if condicao(mensagem):
            return lidas
    raise AssertionError(f"A condição não chegou em {limite} mensagens")


def _fala(ws) -> list[dict]:
    """Envia um texto e lê até o estado ``speaking``."""
    enviar(ws, type="user_text", text="primeira", session_id="sess-ok")
    return _ler_ate(
        ws,
        lambda m: m.get("type") == "state" and m.get("value") == "speaking",
    )


def test_audio_start_durante_a_fala_interrompe_e_abre_a_captura(make_client) -> None:
    tts = FakeTTS(make_wav(2.0))
    stt = FakeSTT(text="nova pergunta")
    manager = FakeChatManager()
    with abrir_ws(make_client(_app(tts, stt, manager))) as ws:
        receber(ws)
        _fala(ws)

        # O usuário começa a falar no meio da resposta: a fala para.
        enviar(
            ws,
            type="audio_start",
            sample_rate=16000,
            format="pcm16",
            session_id="sess-ok",
        )
        depois = _ler_ate(
            ws,
            lambda m: m.get("type") == "state" and m.get("value") == "listening",
        )

        # O turno novo roda até a transcrição.
        enviar(
            ws,
            type="audio_chunk",
            seq=0,
            data=base64.b64encode(make_pcm16()).decode("ascii"),
        )
        enviar(ws, type="audio_end", session_id="sess-ok")
        fim = _ler_ate(ws, lambda m: m.get("type") == "transcript")
        # O transcript é enviado antes de a tarefa do turno começar. O
        # segundo estado speaking prova que o manager já recebeu a nova
        # pergunta e produziu a resposta.
        _ler_ate(
            ws,
            lambda m: m.get("type") == "state" and m.get("value") == "speaking",
        )

    estados = [m.get("value") for m in depois if m.get("type") == "state"]
    quadros = [m for m in depois if m.get("type") == "audio" and m.get("bands")]
    assert "idle" not in estados
    assert estados[-1] == "listening"
    # Um WAV de 2 s geraria ~50 quadros. A interrupção corta em poucos.
    assert len(quadros) < 15
    assert fim[-1]["text"] == "nova pergunta"
    assert manager.chat_recebido == [
        ("sess-ok", "primeira"),
        ("sess-ok", "nova pergunta"),
    ]


def test_texto_novo_durante_a_fala_interrompe(make_client) -> None:
    tts = FakeTTS(make_wav(2.0))
    manager = FakeChatManager()
    with abrir_ws(make_client(_app(tts, None, manager))) as ws:
        receber(ws)
        _fala(ws)

        enviar(ws, type="user_text", text="segunda", session_id="sess-ok")
        # Não sincronizar só pelo transcript: ele é o eco da entrada e sai
        # antes de start_turn agendar a tarefa. O speaking do segundo turno
        # prova que o manager já foi chamado; até ele, nenhum idle pode
        # aparecer, pois o primeiro turno foi interrompido.
        depois = _ler_ate(
            ws,
            lambda m: m.get("type") == "state" and m.get("value") == "speaking",
        )
        assert any(
            m.get("type") == "transcript" and m.get("text") == "segunda"
            for m in depois
        )

    estados = [m.get("value") for m in depois if m.get("type") == "state"]
    assert "idle" not in estados
    assert manager.chat_recebido == [("sess-ok", "primeira"), ("sess-ok", "segunda")]


class DetectorFalso:
    """Guarda as pausas da Wake Word durante o TTS."""

    def __init__(self) -> None:
        self.historico: list[bool] = []

    def set_assistant_speaking(self, value: bool) -> None:
        self.historico.append(value)

    def start_listening(self) -> None:
        pass

    def stop_listening(self) -> None:
        pass


def test_fala_pausa_a_wake_word_e_retoma_na_interrupcao(make_client) -> None:
    app = _app(FakeTTS(make_wav(2.0)))
    detector = DetectorFalso()
    app.state.wake_word = detector

    with abrir_ws(make_client(app)) as ws:
        receber(ws)
        _fala(ws)
        assert detector.historico == [True]

        enviar(
            ws,
            type="audio_start",
            sample_rate=16000,
            format="pcm16",
            session_id="sess-ok",
        )
        _ler_ate(
            ws,
            lambda m: m.get("type") == "state" and m.get("value") == "listening",
        )

    assert detector.historico == [True, False]


def test_fala_normal_retoma_a_wake_word_no_fim(make_client) -> None:
    app = _app(FakeTTS(make_wav(0.1)))
    detector = DetectorFalso()
    app.state.wake_word = detector

    with abrir_ws(make_client(app)) as ws:
        receber(ws)
        enviar(ws, type="user_text", text="olá", session_id="sess-ok")
        _ler_ate(
            ws,
            lambda m: m.get("type") == "state" and m.get("value") == "idle",
        )

    assert detector.historico == [True, False]


def test_detector_real_aceita_set_assistant_speaking() -> None:
    """O contrato usado pelo /ws/chat existe no detector real."""

    class ProvedorFalso:
        def detect(self, samples) -> float:  # noqa: ANN001 - contrato do provedor
            return 0.0

    detector = WakeWordDetector(provider=ProvedorFalso())
    detector.set_assistant_speaking(True)
    detector.set_assistant_speaking(False)
