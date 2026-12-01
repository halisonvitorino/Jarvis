"""Testes da validação de configuração por provedor (A-001)."""

import pytest

from jarvis.core.config import get_settings, load_settings
from jarvis.core.errors import ConfigurationError


def test_aceita_provedor_nvidia_sem_chave_gemini():
    settings = load_settings(
        _env_file=None,
        default_provider="nvidia",
        nvidia_api_key="k",
        gemini_api_key="",
    )

    assert settings.default_provider == "nvidia"


def test_aceita_provedor_omniroute_sem_chave_gemini():
    settings = load_settings(
        _env_file=None,
        default_provider="omniroute",
        omniroute_api_key="k",
        gemini_api_key="",
    )

    assert settings.default_provider == "omniroute"


def test_rejeita_gemini_sem_chave():
    with pytest.raises(ConfigurationError, match="JARVIS_GEMINI_API_KEY"):
        load_settings(_env_file=None, default_provider="gemini", gemini_api_key="")


def test_rejeita_nvidia_sem_chave():
    with pytest.raises(ConfigurationError, match="JARVIS_NVIDIA_API_KEY"):
        load_settings(_env_file=None, default_provider="nvidia", nvidia_api_key="")


def test_rejeita_provedor_invalido():
    with pytest.raises(ConfigurationError, match="inválido"):
        load_settings(_env_file=None, default_provider="xyz", gemini_api_key="k")


def test_normaliza_provedor_com_maiusculas_e_espacos():
    settings = load_settings(
        _env_file=None,
        default_provider="  NVIDIA ",
        nvidia_api_key="k",
        gemini_api_key="",
    )

    assert settings.default_provider == "  NVIDIA "


def teardown_module() -> None:
    get_settings.cache_clear()
