"""Captura de tela com confirmação, limites e sem arquivo em disco (D-006).

O capturador é um dublê. Nenhum teste lê a tela real.
"""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from api_fixtures import create_test_manager
from jarvis.core.config import load_settings
from jarvis.ui.api import create_app
from jarvis.vision.screenshot import (
    InvalidMonitorError,
    ScreenCapture,
    ScreenshotError,
)


class FakeCapture:
    """Capturador que devolve um PNG fixo."""

    def __init__(self, png: bytes) -> None:
        self.png = png
        self.chamadas: list[int] = []

    def capture_monitor(self, monitor_index=None) -> bytes:  # noqa: ANN001
        self.chamadas.append(monitor_index if monitor_index is not None else 0)
        return self.png

    def list_monitors(self) -> list[dict]:
        return [
            {"index": 1, "left": 0, "top": 0, "width": 1920, "height": 1080, "primary": True},
            {"index": 2, "left": 1920, "top": 0, "width": 1280, "height": 1024, "primary": False},
        ]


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


def test_lista_monitores_e_tela_combinada(make_client) -> None:
    resposta = make_client(_app(FakeCapture(_png()))).get("/api/vision/monitors")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "available": True,
        "count": 2,
        "monitors": [
            {"index": 1, "left": 0, "top": 0, "width": 1920, "height": 1080, "primary": True},
            {"index": 2, "left": 1920, "top": 0, "width": 1280, "height": 1024, "primary": False},
        ],
        "combined": {"left": 0, "top": 0, "width": 3200, "height": 1080},
    }


def test_captura_de_todos_os_monitores_usa_indice_zero(make_client) -> None:
    capturador = FakeCapture(_png(160, 45))

    resposta = make_client(_app(capturador)).post(
        "/api/vision/capture", json={"monitor": 0, "confirm": True}
    )

    assert resposta.status_code == 200
    assert resposta.json()["width"] == 160
    assert capturador.chamadas == [0]


def test_captura_de_um_monitor_secundario(make_client) -> None:
    capturador = FakeCapture(_png())

    resposta = make_client(_app(capturador)).post(
        "/api/vision/capture", json={"monitor": 2, "confirm": True}
    )

    assert resposta.status_code == 200
    assert capturador.chamadas == [2]


class _ValidatingCapture(FakeCapture):
    """Recusa índice fora dos dois monitores do dublê."""

    def capture_monitor(self, monitor_index=None) -> bytes:  # noqa: ANN001
        idx = monitor_index if monitor_index is not None else 0
        if idx < 0 or idx > 2:
            raise InvalidMonitorError(
                f"Monitor {idx} não existe. Use 0 (todos os monitores) ou de 1 a 2."
            )
        return super().capture_monitor(monitor_index)


def test_monitor_inexistente_devolve_400(make_client) -> None:
    capturador = _ValidatingCapture(_png())

    resposta = make_client(_app(capturador)).post(
        "/api/vision/capture", json={"monitor": 7, "confirm": True}
    )

    assert resposta.status_code == 400
    assert resposta.json()["error"] == "invalid_monitor"
    assert capturador.chamadas == []


class _BrokenMonitors(FakeCapture):
    def list_monitors(self) -> list[dict]:
        raise ScreenshotError("Falha ao listar monitores")


def test_lista_indisponivel_quando_captura_falha(make_client) -> None:
    resposta = make_client(_app(_BrokenMonitors(_png()))).get("/api/vision/monitors")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "available": False,
        "count": 0,
        "monitors": [],
        "combined": None,
    }


class _FakeShot:
    def __init__(self, size: tuple[int, int]) -> None:
        self.rgb = b""
        self.size = size


class _FakeSct:
    def __init__(self, monitors: list[dict], grabbed: list[dict]) -> None:
        self.monitors = monitors
        self._grabbed = grabbed

    def grab(self, monitor: dict) -> _FakeShot:
        self._grabbed.append(monitor)
        return _FakeShot((monitor["width"], monitor["height"]))


class _FakeMSS:
    """Dublê do módulo mss com dois monitores reais e a área combinada."""

    def __init__(self) -> None:
        self.monitors = [
            {"left": -2560, "top": 0, "width": 4480, "height": 1080},
            {"left": 0, "top": 0, "width": 1920, "height": 1080},
            {"left": 1920, "top": 0, "width": 2560, "height": 1440},
            {"left": -2560, "top": 0, "width": 2560, "height": 1440},
        ]
        self.grabbed: list[dict] = []
        self.tools = SimpleNamespace(
            to_png=lambda rgb, size: f"png-{size[0]}x{size[1]}".encode()
        )

    def mss(self):
        fake = self

        class _CM:
            def __enter__(self) -> _FakeSct:
                return _FakeSct(fake.monitors, fake.grabbed)

            def __exit__(self, *exc) -> bool:
                return False

        return _CM()


def _capture_with_fake_mss() -> tuple[ScreenCapture, _FakeMSS]:
    capture = ScreenCapture()
    fake = _FakeMSS()
    capture._mss = fake  # noqa: SLF001 - dublê do módulo mss
    return capture, fake


def test_capture_full_pega_todos_os_monitores() -> None:
    capture, fake = _capture_with_fake_mss()

    png = capture.capture_full()

    assert png == b"png-4480x1080"
    assert fake.grabbed == [fake.monitors[0]]


def test_capture_monitor_individual_e_combinado() -> None:
    capture, fake = _capture_with_fake_mss()

    assert capture.capture_monitor(2) == b"png-2560x1440"
    assert capture.capture_monitor(0) == b"png-4480x1080"
    assert fake.grabbed == [fake.monitors[2], fake.monitors[0]]


def test_capture_monitor_invalido_levanta_erro() -> None:
    capture, fake = _capture_with_fake_mss()

    for idx in (4, -1):
        try:
            capture.capture_monitor(idx)
        except InvalidMonitorError:
            pass
        else:
            raise AssertionError(f"Monitor {idx} deveria falhar")
    assert fake.grabbed == []


def test_list_monitors_do_mss_ignora_area_combinada() -> None:
    capture, _ = _capture_with_fake_mss()

    monitors = capture.list_monitors()

    assert [item["index"] for item in monitors] == [1, 2, 3]
    assert [item["primary"] for item in monitors] == [True, False, False]
    assert monitors[2] == {
        "index": 3,
        "left": -2560,
        "top": 0,
        "width": 2560,
        "height": 1440,
        "primary": False,
    }
