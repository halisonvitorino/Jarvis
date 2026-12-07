"""Comportamento do decorador de retry com backoff (nucleo)."""

from __future__ import annotations

import pytest

from jarvis.core.retry import retry_with_backoff
from jarvis.integrations.ai_client import NonRetryableError


def test_max_retries_negativo_e_rejeitado() -> None:
    """Sem tentativas o decorador nao pode nem ser construido."""
    with pytest.raises(ValueError):
        retry_with_backoff(max_retries=-1)


def test_erro_nao_retryable_sobe_na_primeira_tentativa() -> None:
    chamadas: list[int] = []

    @retry_with_backoff(
        max_retries=3,
        base_delay=0,
        exceptions=(Exception,),
        non_retryable_exceptions=(NonRetryableError,),
    )
    def falha() -> None:
        chamadas.append(1)
        raise NonRetryableError("quota excedida")

    with pytest.raises(NonRetryableError):
        falha()

    assert len(chamadas) == 1


def test_retry_esgota_tentativas_e_propaga_o_ultimo_erro() -> None:
    chamadas: list[int] = []

    @retry_with_backoff(max_retries=2, base_delay=0, exceptions=(ValueError,))
    def falha() -> None:
        chamadas.append(1)
        raise ValueError("falhou")

    with pytest.raises(ValueError, match="falhou"):
        falha()

    assert len(chamadas) == 3


def test_retry_para_na_primeira_resposta_bem_sucedida() -> None:
    chamadas: list[int] = []

    @retry_with_backoff(max_retries=3, base_delay=0)
    def responde() -> str:
        chamadas.append(1)
        return "ok"

    assert responde() == "ok"
    assert len(chamadas) == 1
