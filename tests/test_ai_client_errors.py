"""Hierarquia de erros e disponibilidade dos clientes de IA.

A hierarquia é contrato: ``AIClientError`` herda de ``RuntimeError`` e é por isso
que o ``except`` de `/api/chat` precisa checar ``AIClientError`` antes do
``RuntimeError`` genérico (A-002).
"""

from __future__ import annotations

import io
import urllib.error
import urllib.request

import pytest

from jarvis.integrations.ai_client import AIClient, AIClientError, NonRetryableError
from jarvis.integrations.gemini_client import GeminiClient, GeminiError
from jarvis.integrations.nvidia_client import NvidiaClient, NvidiaError
from jarvis.integrations.ollama_client import OmnirouteClient, OmnirouteError


def test_hierarquia_de_erros() -> None:
    assert issubclass(AIClientError, RuntimeError)
    assert issubclass(NonRetryableError, AIClientError)
    assert issubclass(GeminiError, AIClientError)
    assert issubclass(NvidiaError, AIClientError)
    assert issubclass(OmnirouteError, AIClientError)


def test_non_retryable_e_capturado_como_erro_de_cliente() -> None:
    with pytest.raises(AIClientError):
        raise NonRetryableError("quota excedida")


def test_ai_client_e_abstrato() -> None:
    with pytest.raises(TypeError):
        AIClient()  # type: ignore[abstract]


@pytest.fixture
def sem_chaves(monkeypatch: pytest.MonkeyPatch) -> None:
    for variavel in (
        "GEMINI_API_KEY",
        "JARVIS_NVIDIA_API_KEY",
        "NVIDIA_API_KEY",
        "OMNIROUTE_API_KEY",
    ):
        monkeypatch.delenv(variavel, raising=False)


def test_clientes_sem_chave_nao_estao_disponiveis(sem_chaves: None) -> None:
    gemini = GeminiClient(api_key=None, model="gemini-pro")
    nvidia = NvidiaClient(api_key=None, model="modelo")
    omniroute = OmnirouteClient(api_key=None)

    assert gemini.is_available() is False
    assert nvidia.is_available() is False
    assert omniroute.is_available() is False


def test_health_check_sem_chave_explica_o_motivo(sem_chaves: None) -> None:
    saude = GeminiClient(api_key=None, model="gemini-pro").health_check()

    assert saude["available"] is False
    assert saude["reason"] == "API key not configured"


def test_clientes_com_chave_estao_disponiveis() -> None:
    assert GeminiClient(api_key="chave", model="gemini-pro").is_available() is True
    assert NvidiaClient(api_key="chave", model="modelo").is_available() is True
    assert OmnirouteClient(api_key="chave").is_available() is True


def _http_error(codigo: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://exemplo.invalid/v1/chat/completions",
        codigo,
        "erro",
        None,
        io.BytesIO(b'{"error": "quota excedida"}'),
    )


def test_nvidia_429_nao_dispara_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Quota esgotada (429) é definitiva: retry não deve repetir a chamada."""
    chamadas: list[int] = []

    def urlopen_sempre_429(*args, **kwargs):
        chamadas.append(1)
        raise _http_error(429)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen_sempre_429)
    cliente = NvidiaClient(api_key="chave", model="modelo")

    with pytest.raises(NonRetryableError):
        cliente.generate("oi")

    assert len(chamadas) == 1


def test_omniroute_429_nao_dispara_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[int] = []

    def urlopen_sempre_429(*args, **kwargs):
        chamadas.append(1)
        raise _http_error(429)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen_sempre_429)
    cliente = OmnirouteClient(api_key="chave")

    with pytest.raises(NonRetryableError):
        cliente.generate("oi")

    assert len(chamadas) == 1


def test_nvidia_erro_500_continua_sendo_erro_do_provedor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Só o 429 é definitivo; outros HTTP continuam erros normais do provedor."""

    def urlopen_500(*args, **kwargs):
        raise _http_error(500)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen_500)
    cliente = NvidiaClient(api_key="chave", model="modelo")

    with pytest.raises(NvidiaError):
        cliente.generate("oi")


def test_health_check_com_chave_nao_expoe_a_chave() -> None:
    saude = GeminiClient(api_key="segredo-nao-vaza", model="gemini-pro").health_check()

    assert saude["available"] is True
    assert "segredo-nao-vaza" not in str(saude)
