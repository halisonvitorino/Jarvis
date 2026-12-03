"""Testes da validação de configuração por provedor (A-001)."""

import pytest

from jarvis.core.config import load_settings
from jarvis.core.errors import ConfigurationError

PROVIDERS = ["gemini", "nvidia", "omniroute"]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_aceita_provedor_com_sua_chave(provider):
    settings = load_settings(
        _env_file=None,
        default_provider=provider,
        **{f"{provider}_api_key": "k"},
    )

    assert settings.default_provider == provider


@pytest.mark.parametrize("provider", PROVIDERS)
def test_rejeita_provedor_sem_chave(provider):
    with pytest.raises(ConfigurationError, match=f"JARVIS_{provider.upper()}_API_KEY"):
        load_settings(
            _env_file=None,
            default_provider=provider,
            **{f"{provider}_api_key": "   "},
        )


def test_rejeita_provedor_invalido():
    with pytest.raises(ConfigurationError, match="inválido"):
        load_settings(_env_file=None, default_provider="xyz", gemini_api_key="k")


def test_normaliza_provedor_com_maiusculas_e_espacos():
    settings = load_settings(
        _env_file=None,
        default_provider="  NVIDIA ",
        nvidia_api_key="k",
    )

    assert settings.default_provider == "nvidia"
