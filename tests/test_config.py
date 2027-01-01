"""Testes da validação de configuração por provedor (A-001) e dos extras."""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from jarvis.core.config import load_settings
from jarvis.core.errors import ConfigurationError

PROVIDERS = ["gemini", "nvidia", "omniroute", "openai"]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_aceita_provedor_com_sua_chave(provider):
    settings = load_settings(
        _env_file=None,
        default_provider=provider,
        **{f"{provider}_api_key": "k"},
    )

    assert settings.default_provider == provider


@pytest.mark.parametrize("provider", PROVIDERS)
def test_rejeita_provedor_sem_chave_em_producao(provider):
    """Em produção, falta de chave do provedor padrão é erro de configuração."""
    with pytest.raises(ConfigurationError, match=f"JARVIS_{provider.upper()}_API_KEY"):
        load_settings(
            _env_file=None,
            environment="prod",
            default_provider=provider,
            **{f"{provider}_api_key": "   "},
        )


@pytest.mark.parametrize("provider", PROVIDERS)
def test_dev_sem_chave_inicia_e_provedor_fica_indisponivel(provider):
    """Em dev (e no CI) a app inicia sem chave; o provedor é ignorado (B-03)."""
    settings = load_settings(
        _env_file=None,
        default_provider=provider,
        **{f"{provider}_api_key": ""},
    )

    assert settings.default_provider == provider


def test_provider_order_configuravel_por_env(monkeypatch):
    """A ordem de fallback vem de ``Settings`` (B-03)."""
    settings = load_settings(
        _env_file=None,
        gemini_api_key="k",
        omniroute_api_key="k",
        provider_order="gemini,omniroute",
    )

    assert settings.provider_order[:2] == ["gemini", "omniroute"]
    # Provedores conhecidos omitidos entram no fim, sem sumir do registro.
    assert set(settings.provider_order) == {"gemini", "nvidia", "omniroute", "openai", "ollama"}


def test_model_chain_aceita_varios_modelos_por_provedor():
    settings = load_settings(
        _env_file=None,
        gemini_model="gemini-3.5-flash-lite, gemini-3.5-flash,gemini-3.5-flash-lite",
        nvidia_model="nvidia/a",
    )

    assert settings.model_chain("gemini") == ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
    assert settings.model_chain("nvidia") == ["nvidia/a"]


def test_provider_order_rejeita_provedor_desconhecido():
    with pytest.raises(ConfigurationError, match="desconhecido"):
        load_settings(_env_file=None, gemini_api_key="k", provider_order="gemini,inexistente")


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


def test_automation_token_vazio_e_permitido():
    settings = load_settings(_env_file=None, automation_token="")

    assert settings.automation_token == ""


def test_automation_token_curto_e_rejeitado():
    with pytest.raises(ConfigurationError, match="JARVIS_AUTOMATION_TOKEN"):
        load_settings(_env_file=None, automation_token="a" * 31)


def test_automation_token_longo_e_aceito():
    token = "a" * 32
    settings = load_settings(_env_file=None, automation_token=token)

    assert settings.automation_token == token


def test_env_example_tem_token_vazio():
    raiz = Path(__file__).resolve().parents[1]
    texto = (raiz / ".env.example").read_text(encoding="utf-8-sig")

    assert "JARVIS_AUTOMATION_TOKEN=\n" in texto.replace("\r\n", "\n")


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
    assert "pytesseract" in visao
    assert "opencv-python-headless" in visao
    assert "pypdf" in visao
    assert "python-docx" in visao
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
