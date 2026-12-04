"""Captura de tela com confirmação, limites e sem arquivo em disco (D-006).

O capturador é um dublê. Nenhum teste lê a tela real.
"""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path

from PIL import Image

from api_fixtures import create_test_manager
from jarvis.core.config import load_settings
from jarvis.ui.api import create_app


class FakeCapture:
    """Capturador que devolve um PNG fixo."""

    def __init__(self, png: bytes) -> None:
        self.png = png
        self.chamadas: list[int] = []

    def capture_monitor(self, monitor_index=None) -> bytes:  # noqa: ANN001
        self.chamadas.append(monitor_index if monitor_index is not None else 0)
        return self.png


def _png(width: int = 64, height: int = 32) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


def _png_grande() -> bytes:
    """PNG com ruído, acima de 5 MiB."""
    buffer = io.BytesIO()
    image = Image.frombytes("RGB", (1400, 1400), os.urandom(1400 * 1400 * 3))
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _app(capture, capture_enabled: bool = True):
    settings = load_settings(
        _env_file=None,
        default_provider="gemini",
        gemini_api_key="test-key",
        capture_enabled=capture_enabled,
    )
    return create_app(
        manager=create_test_manager(),
        tts=None,
        load_tts=False,
        settings=settings,
        capture=capture,
    )


def test_captura_devolve_png_com_tamanho(make_client) -> None:
    capturador = FakeCapture(_png(80, 40))

    resposta = make_client(_app(capturador)).post(
        "/api/vision/capture", json={"monitor": 1, "confirm": True}
    )

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert corpo["format"] == "png"
    assert corpo["width"] == 80
    assert corpo["height"] == 40
    assert base64.b64decode(corpo["image"])[:8] == b"\x89PNG\r\n\x1a\n"
    assert capturador.chamadas == [1]


def test_sem_confirmacao_devolve_400(make_client) -> None:
    capturador = FakeCapture(_png())

    resposta = make_client(_app(capturador)).post(
        "/api/vision/capture", json={"monitor": 1, "confirm": False}
    )

    assert resposta.status_code == 400
    assert resposta.json()["error"] == "confirmation_required"
    assert capturador.chamadas == []


def test_captura_desligada_devolve_403(make_client) -> None:
    capturador = FakeCapture(_png())

    resposta = make_client(_app(capturador, capture_enabled=False)).post(
        "/api/vision/capture", json={"monitor": 1, "confirm": True}
    )

    assert resposta.status_code == 403
    assert resposta.json()["error"] == "capture_disabled"
    assert capturador.chamadas == []


def test_duas_capturas_seguidas_devolvem_429(make_client) -> None:
    cliente = make_client(_app(FakeCapture(_png())))

    primeira = cliente.post(
        "/api/vision/capture", json={"monitor": 1, "confirm": True}
    )
    segunda = cliente.post(
        "/api/vision/capture", json={"monitor": 1, "confirm": True}
    )

    assert primeira.status_code == 200
    assert segunda.status_code == 429


def test_imagem_grande_e_reduzida(make_client) -> None:
    grande = _png_grande()
    assert len(grande) > 5 * 1024 * 1024

    resposta = make_client(_app(FakeCapture(grande))).post(
        "/api/vision/capture", json={"monitor": 1, "confirm": True}
    )

    assert resposta.status_code == 200
    imagem = base64.b64decode(resposta.json()["image"])
    assert len(imagem) <= 5 * 1024 * 1024
    assert resposta.json()["width"] > 0


def test_captura_nao_grava_arquivo(make_client, tmp_path) -> None:
    pasta_dados = Path("data")
    antes = sorted(path.name for path in pasta_dados.glob("**/*"))

    make_client(_app(FakeCapture(_png()))).post(
        "/api/vision/capture", json={"monitor": 1, "confirm": True}
    )

    depois = sorted(path.name for path in pasta_dados.glob("**/*"))
    assert antes == depois
