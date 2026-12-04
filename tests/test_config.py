"""Testes da validação de configuração por provedor (A-001) e dos extras."""

import subprocess
import sys
import tomllib
from pathlib import Path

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


def test_pyproject_declara_os_extras_de_voz_e_visao():
    raiz = Path(__file__).resolve().parents[1]
    with (raiz / "pyproject.toml").open("rb") as arquivo:
        dados = tomllib.load(arquivo)

    extras = dados["project"]["optional-dependencies"]
    voz = " ".join(extras["voice"])
    visao = " ".join(extras["vision"])

    assert "faster-whisper" in voz
    assert "piper-tts" in voz
    assert "soundfile" in voz
    assert "sounddevice" in voz
    assert "mss" in visao
    assert "easyocr" in visao
    assert "Pillow" in visao


def test_api_importa_sem_baixar_modelo_de_voz():
    codigo = (
        "import sys, jarvis.ui.api;"
        "assert 'faster_whisper' not in sys.modules, 'importou faster_whisper';"
        "assert 'piper' not in sys.modules, 'importou piper';"
        "print('ok')"
    )

    resultado = subprocess.run(
        [sys.executable, "-c", codigo],
        capture_output=True,
        text=True,
        check=False,
    )

    assert resultado.returncode == 0, resultado.stderr
    assert "ok" in resultado.stdout
