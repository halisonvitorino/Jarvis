"""Detecção contínua da palavra de ativação (D-005).

O provedor é falso: nenhum teste carrega modelo de voz.
"""

from __future__ import annotations

import threading

import pytest

from jarvis.voice.wake_word import (
    MAX_PENDING_WINDOWS,
    REQUIRED_HITS,
    TranscriptWakeWordProvider,
    WakeWordDetector,
    WakeWordError,
    WakeWordProvider,
)


class ProvedorFalso:
    """Provedor que devolve as confianças na ordem recebida."""

    def __init__(self, scores: list[float]) -> None:
        self.scores = list(scores)
        self.chamadas = 0

    def detect(self, samples) -> float:  # noqa: ANN001 - contrato do provedor
        self.chamadas += 1
        if not self.scores:
            return 0.0
        return self.scores.pop(0)


class Relogio:
    """Relógio controlado pelos testes."""

    def __init__(self) -> None:
        self.agora = 0.0

    def __call__(self) -> float:
        return self.agora


def _detector(scores: list[float], clock: Relogio | None = None):
    chamadas: list[str] = []
    detector = WakeWordDetector(
        wake_words=["jarvis"],
        provider=ProvedorFalso(scores),
        clock=clock or Relogio(),
        required_hits=2,
    )
    detector.set_callback(chamadas.append)
    detector.start_listening()
    return detector, chamadas


def test_interface_do_provedor_aceita_o_detector() -> None:
    assert isinstance(ProvedorFalso([1.0]), WakeWordProvider)


def test_provedor_de_transcricao_orienta_o_stt_com_a_palavra() -> None:
    class SttComPrompt:
        def __init__(self) -> None:
            self.prompt = None

        def transcribe_from_bytes(
            self, wav: bytes, sample_rate: int, initial_prompt: str | None = None
        ) -> str:
            self.prompt = initial_prompt
            return "Jarvis."

    stt = SttComPrompt()
    provider = TranscriptWakeWordProvider(stt=stt, wake_words=["jarvis"])

    assert provider.detect([0.0] * 16) == 1.0
    assert stt.prompt is not None
    assert "Jarvis" in stt.prompt


def test_duas_deteccoes_seguidas_acionam_uma_vez() -> None:
    detector, chamadas = _detector([0.9, 0.9])

    assert detector.feed([0.0] * 4) is False
    assert detector.feed([0.0] * 4) is True
    assert len(chamadas) == 1
    assert REQUIRED_HITS == 1


def test_deteccao_isolada_nao_aciona() -> None:
    clock = Relogio()
    detector, chamadas = _detector([0.9, 0.1, 0.9], clock=clock)

    detector.feed([0.0] * 4)
    # Passada a tolerância, o acerto parcial expira e não soma com o próximo.
    clock.agora += 10.0
    detector.feed([0.0] * 4)
    clock.agora += 10.0
    detector.feed([0.0] * 4)

    assert chamadas == []


def test_cooldown_impede_acionamento_repetido() -> None:
    clock = Relogio()
    detector, chamadas = _detector([0.9, 0.9, 0.9, 0.9], clock=clock)

    detector.feed([0.0] * 4)
    detector.feed([0.0] * 4)
    clock.agora += 1.0
    detector.feed([0.0] * 4)
    assert len(chamadas) == 1

    clock.agora += 4.0
    detector.feed([0.0] * 4)
    assert len(chamadas) == 2


def test_stop_listening_impede_o_callback() -> None:
    detector, chamadas = _detector([0.9, 0.9])

    detector.feed([0.0] * 4)
    detector.stop_listening()
    detector.feed([0.0] * 4)

    assert chamadas == []


def test_janelas_em_fila_rodam_no_laco_de_escuta() -> None:
    relogio = Relogio()
    scores = [0.9, 0.9]
    chamadas: list[str] = []
    detector = WakeWordDetector(provider=ProvedorFalso(scores), clock=relogio)
    detector.set_callback(chamadas.append)

    detector.start_listening()
    detector.submit([0.0] * 4)
    detector.submit([0.0] * 4)

    limite = 2.0
    while not chamadas and limite > 0:
        import time

        time.sleep(0.01)
        limite -= 0.01
    detector.stop_listening()

    assert chamadas == ["jarvis"]


def test_provedor_recusa_palavra_dentro_de_outra_palavra() -> None:
    class SttComTrecho:
        def transcribe_from_bytes(
            self, wav: bytes, sample_rate: int, initial_prompt: str | None = None
        ) -> str:
            return "jarvisal"

    provider = TranscriptWakeWordProvider(
        stt=SttComTrecho(), wake_words=["jarvis"]
    )

    assert provider.detect([0.0] * 16) == 0.0


def test_texto_recusa_palavra_dentro_de_outra_palavra() -> None:
    detector, chamadas = _detector([])

    assert detector.check_wake_word("jarvisal") is False
    assert detector.check_wake_word("ei, Jarvis!") is True
    assert chamadas == ["jarvis"]


def test_provedor_aceita_palavra_com_acento() -> None:
    class SttComAcento:
        def transcribe_from_bytes(
            self, wav: bytes, sample_rate: int, initial_prompt: str | None = None
        ) -> str:
            return "Járvis."

    provider = TranscriptWakeWordProvider(stt=SttComAcento(), wake_words=["jarvis"])

    assert provider.detect([0.0] * 16) == 1.0


def test_reset_pending_descarta_janela_em_andamento() -> None:
    class ProvedorLento:
        def __init__(self) -> None:
            self.entrou = threading.Event()
            self.liberar = threading.Event()

        def detect(self, samples) -> float:  # noqa: ANN001 - contrato do provedor
            self.entrou.set()
            self.liberar.wait(2.0)
            return 0.9

    provedor = ProvedorLento()
    chamadas: list[str] = []
    detector = WakeWordDetector(provider=provedor, required_hits=1)
    detector.set_callback(chamadas.append)
    detector.start_listening()
    try:
        detector.submit([0.0] * 4)
        assert provedor.entrou.wait(1.0)
        detector.reset_pending()
        provedor.liberar.set()
        import time

        time.sleep(0.1)
        assert chamadas == []
    finally:
        provedor.liberar.set()
        detector.stop_listening()


def test_start_listening_exige_callback() -> None:
    detector = WakeWordDetector(provider=ProvedorFalso([]))

    with pytest.raises(WakeWordError):
        detector.start_listening()


def test_fala_do_assistente_bloqueia_e_retoma_a_deteccao() -> None:
    detector, chamadas = _detector([0.9, 0.9, 0.9, 0.9])

    detector.set_assistant_speaking(True)
    detector.feed([0.0] * 4)
    detector.feed([0.0] * 4)
    assert chamadas == []

    detector.set_assistant_speaking(False)
    detector.feed([0.0] * 4)
    detector.feed([0.0] * 4)
    assert chamadas == ["jarvis"]


def test_submit_ignora_janela_com_escuta_desligada() -> None:
    detector = WakeWordDetector(provider=ProvedorFalso([]))

    detector.submit([0.0] * 4)

    assert detector.is_listening is False
    assert detector._queue.qsize() == 0


def test_janelas_na_fila_tem_limite() -> None:
    provider = ProvedorBloqueado()
    detector = WakeWordDetector(provider=provider)
    detector.set_callback(lambda texto: None)
    detector.start_listening()
    try:
        for _ in range(12):
            detector.submit([0.0] * 4)
        assert detector._queue.qsize() <= MAX_PENDING_WINDOWS
    finally:
        provider.liberar.set()
        detector.stop_listening()


class ProvedorBloqueado:
    """Provedor que segura o laço de escuta até o teste liberar."""

    def __init__(self) -> None:
        self.liberar = threading.Event()

    def detect(self, samples) -> float:  # noqa: ANN001 - contrato do provedor
        self.liberar.wait(2.0)
        return 0.0


def test_debug_loga_transcricao_da_janela(caplog) -> None:
    class SttFalso:
        def transcribe_from_bytes(
            self, wav: bytes, sample_rate: int, initial_prompt: str | None = None
        ) -> str:
            return "já vi"

    provider = TranscriptWakeWordProvider(
        stt=SttFalso(), wake_words=["jarvis"], debug=True
    )

    with caplog.at_level("INFO"):
        assert provider.detect([0.1] * 16) == 0.0

    assert "[WAKE-DEBUG] janela transcrita: 'já vi'" in caplog.text
    assert "não encontrada" in caplog.text


def test_debug_loga_acerto_e_sequencia_expirada(caplog) -> None:
    clock = Relogio()
    detector = WakeWordDetector(
        wake_words=["jarvis"],
        provider=ProvedorFalso([1.0, 0.0]),
        clock=clock,
        debug=True,
        required_hits=2,
    )
    detector.set_callback(lambda phrase: None)
    detector.start_listening()

    with caplog.at_level("INFO"):
        detector.feed([0.0] * 4)
        clock.agora += 10.0
        detector.feed([0.0] * 4)

    assert "[WAKE-DEBUG] acerto 1/2" in caplog.text
    assert "sequência expirada" in caplog.text


def test_fala_unica_aciona_com_padrao_de_uma_janela() -> None:
    chamadas: list[str] = []
    detector = WakeWordDetector(
        wake_words=["mike"],
        provider=ProvedorFalso([1.0]),
        clock=Relogio(),
    )
    detector.set_callback(chamadas.append)
    detector.start_listening()

    assert detector.feed([0.0] * 4) is True
    assert chamadas == ["mike"]


def test_janela_vazia_nao_zera_acerto_recente() -> None:
    clock = Relogio()
    chamadas: list[str] = []
    detector = WakeWordDetector(
        wake_words=["mike"],
        provider=ProvedorFalso([1.0, 0.0, 1.0]),
        clock=clock,
        required_hits=2,
    )
    detector.set_callback(chamadas.append)
    detector.start_listening()

    assert detector.feed([0.0] * 4) is False
    clock.agora += 1.0
    assert detector.feed([0.0] * 4) is False
    clock.agora += 1.0
    assert detector.feed([0.0] * 4) is True
    assert chamadas == ["mike"]
