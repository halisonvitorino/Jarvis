"""Identificação de elementos visuais (item 10 das pendências).

O OCR é um dublê, exceto no teste de integração no fim, que é pulado quando o
Tesseract não está instalado. Retângulos são analisados de verdade com OpenCV
em imagens PNG geradas em memória.
"""

from __future__ import annotations

import base64
import io
import sys
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from api_fixtures import create_test_manager
from jarvis.ui.api import create_app
from jarvis.vision.elements import (
    ElementDetectionError,
    ElementDetector,
)
from jarvis.vision.ocr import (
    OCRProcessingError,
    TesseractProcessor,
    _find_tesseract,
)


class FakeOCR:
    """Dublê do OCR: devolve linhas com caixas fixas."""

    def __init__(self, lines=None, error=None) -> None:
        self.lines = lines or []
        self.error = error
        self.chamadas: list[int] = []

    def extract_lines_with_boxes(self, image_bytes: bytes):
        self.chamadas.append(len(image_bytes))
        if self.error is not None:
            raise self.error
        return list(self.lines)


def _linha(text: str, x: int, y: int, width: int, height: int, conf: float = 90.0) -> dict:
    return {
        "text": text,
        "confidence": conf,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }


def _png_com_caixa() -> bytes:
    """PNG 300x160 com uma moldura retangular azul em (20, 20, 180, 70)."""
    imagem = Image.new("RGB", (300, 160), (245, 245, 245))
    desenho = ImageDraw.Draw(imagem)
    desenho.rectangle([20, 20, 180, 70], outline=(20, 90, 200), width=2)
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG")
    return buffer.getvalue()


def _png_vazio() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (200, 100), (245, 245, 245)).save(buffer, format="PNG")
    return buffer.getvalue()


def _app(detector: ElementDetector):
    return create_app(
        manager=create_test_manager(),
        tts=None,
        load_tts=False,
        elements=detector,
    )


def _post_elementos(cliente, png: bytes, mime: str = "image/png"):
    return cliente.post(
        "/api/vision/elements",
        json={
            "image": base64.b64encode(png).decode("ascii"),
            "image_mime": mime,
        },
    )


def test_detecta_caixa_com_texto_e_posicao() -> None:
    ocr = FakeOCR([_linha("Salvar", 50, 35, 60, 20, 95.0)])
    detector = ElementDetector(ocr=ocr)

    resultado = detector.detect(_png_com_caixa())

    assert (resultado.width, resultado.height) == (300, 160)
    caixas = [item for item in resultado.elements if item.kind == "box"]
    assert len(caixas) == 1
    caixa = caixas[0]
    assert caixa.text == "Salvar"
    assert caixa.confidence == pytest.approx(95.0)
    assert caixa.x <= 50 and caixa.y <= 35
    assert caixa.width >= 140 and caixa.height >= 40
    # O texto dentro da caixa fica na caixa, sem elemento "text" duplicado.
    assert not any(
        item.kind == "text" and item.text == "Salvar" for item in resultado.elements
    )
    assert ocr.chamadas == [len(_png_com_caixa())]


def test_texto_fora_de_caixa_fica_como_texto() -> None:
    ocr = FakeOCR([_linha("Titulo", 40, 120, 70, 18, 88.0)])
    detector = ElementDetector(ocr=ocr)

    resultado = detector.detect(_png_com_caixa())

    textos = [item for item in resultado.elements if item.kind == "text"]
    assert len(textos) == 1
    assert textos[0].text == "Titulo"
    assert (textos[0].x, textos[0].y, textos[0].width, textos[0].height) == (
        40,
        120,
        70,
        18,
    )
    assert textos[0].confidence == pytest.approx(88.0)


def test_caixa_sem_texto_tem_confianca_nula() -> None:
    detector = ElementDetector(ocr=FakeOCR())

    resultado = detector.detect(_png_com_caixa())

    caixas = [item for item in resultado.elements if item.kind == "box"]
    assert len(caixas) == 1
    assert caixas[0].text == ""
    assert caixas[0].confidence is None


def test_imagem_sem_caixa_nao_inventa_moldura() -> None:
    detector = ElementDetector(ocr=FakeOCR([_linha("Nota", 10, 10, 40, 14)]))

    resultado = detector.detect(_png_vazio())

    assert [item.kind for item in resultado.elements] == ["text"]


def test_ordena_elementos_por_posicao() -> None:
    ocr = FakeOCR(
        [
            _linha("Depois", 10, 120, 40, 14),
            _linha("Antes", 10, 10, 40, 14),
        ]
    )
    detector = ElementDetector(ocr=ocr)

    resultado = detector.detect(_png_vazio())

    assert [item.text for item in resultado.elements] == ["Antes", "Depois"]


def test_limita_numero_de_elementos() -> None:
    linhas = [_linha(f"Linha {i}", 10, 5 + i * 12, 40, 10) for i in range(6)]
    detector = ElementDetector(ocr=FakeOCR(linhas), max_elements=3)

    resultado = detector.detect(_png_vazio())

    assert len(resultado.elements) == 3


def test_rejeita_imagem_invalida() -> None:
    detector = ElementDetector(ocr=FakeOCR())

    with pytest.raises(ElementDetectionError, match="não pôde ser lida"):
        detector.detect(b"nao e imagem")


def test_rejeita_bytes_vazios() -> None:
    detector = ElementDetector(ocr=FakeOCR())

    with pytest.raises(ElementDetectionError, match="vazia"):
        detector.detect(b"")


def test_falha_do_ocr_propaga() -> None:
    detector = ElementDetector(
        ocr=FakeOCR(error=OCRProcessingError("Tesseract não encontrado"))
    )

    with pytest.raises(OCRProcessingError, match="Tesseract não encontrado"):
        detector.detect(_png_vazio())


def test_tesseract_extrai_linhas_com_caixas(monkeypatch) -> None:
    dados = {
        "text": ["JARVIS", "TESTE", ""],
        "conf": ["95.0", "85.0", "90.0"],
        "block_num": [1, 1, 1],
        "par_num": [1, 1, 1],
        "line_num": [1, 1, 1],
        "left": [30, 90, 0],
        "top": [40, 44, 0],
        "width": [50, 60, 0],
        "height": [20, 18, 0],
    }
    fake = SimpleNamespace(
        pytesseract=SimpleNamespace(tesseract_cmd=""),
        Output=SimpleNamespace(DICT="dict"),
        get_tesseract_version=lambda: "5.3.0",
        image_to_data=lambda image, lang=None, output_type=None: dados,
    )
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    processador = TesseractProcessor(languages=["pt", "en"], tesseract_cmd="fake")

    linhas = processador.extract_lines_with_boxes(_png_vazio())

    assert linhas == [
        {
            "text": "JARVIS TESTE",
            "confidence": 90.0,
            "x": 30,
            "y": 40,
            "width": 120,
            "height": 22,
        }
    ]
    # A saída antiga do OCR continua igual, sem campos de caixa.
    resultado = processador.extract_text_from_bytes(_png_vazio())
    assert resultado.lines == [{"text": "JARVIS TESTE", "confidence": 90.0}]


def test_rota_devolve_elementos(make_client) -> None:
    detector = ElementDetector(
        ocr=FakeOCR([_linha("Salvar", 50, 35, 60, 20, 95.0)])
    )
    cliente = make_client(_app(detector))

    resposta = _post_elementos(cliente, _png_com_caixa())

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert (corpo["width"], corpo["height"]) == (300, 160)
    assert corpo["count"] == len(corpo["elements"])
    assert corpo["count"] >= 1
    caixa = next(item for item in corpo["elements"] if item["kind"] == "box")
    assert caixa["text"] == "Salvar"
    assert set(caixa) == {
        "kind",
        "text",
        "x",
        "y",
        "width",
        "height",
        "confidence",
    }


def test_elemento_html_tem_prioridade_sobre_ocr() -> None:
    ocr = FakeOCR([_linha("Salvar", 50, 35, 60, 20, 95.0)])
    detector = ElementDetector(ocr=ocr)

    resultado = detector.detect(
        _png_com_caixa(),
        [
            {
                "kind": "button",
                "text": "Salvar",
                "x": 20,
                "y": 20,
                "width": 160,
                "height": 50,
            }
        ],
    )

    botoes = [item for item in resultado.elements if item.kind == "button"]
    assert len(botoes) == 1
    assert botoes[0].text == "Salvar"
    assert botoes[0].confidence is None
    # O texto e a moldura que coincidem com o botão HTML não são repetidos.
    assert not any(item.kind in {"text", "box"} for item in resultado.elements)


def test_elemento_html_fora_da_imagem_e_descartado() -> None:
    detector = ElementDetector(ocr=FakeOCR())

    resultado = detector.detect(
        _png_vazio(),
        [
            {
                "kind": "button",
                "text": "Fora",
                "x": 500,
                "y": 500,
                "width": 80,
                "height": 30,
            }
        ],
    )

    assert resultado.elements == []


def test_rota_aceita_elementos_html(make_client) -> None:
    detector = ElementDetector(ocr=FakeOCR())
    cliente = make_client(_app(detector))

    resposta = cliente.post(
        "/api/vision/elements",
        json={
            "image": base64.b64encode(_png_vazio()).decode("ascii"),
            "image_mime": "image/png",
            "html_elements": [
                {
                    "kind": "button",
                    "text": "Enviar",
                    "x": 10,
                    "y": 10,
                    "width": 80,
                    "height": 30,
                }
            ],
        },
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["count"] == 1
    assert corpo["elements"][0]["kind"] == "button"
    assert corpo["elements"][0]["text"] == "Enviar"


def test_rota_rejeita_mime_invalido(make_client) -> None:
    cliente = make_client(_app(ElementDetector(ocr=FakeOCR())))

    resposta = _post_elementos(cliente, _png_vazio(), mime="image/gif")

    assert resposta.status_code == 422


def test_rota_rejeita_base64_invalido(make_client) -> None:
    cliente = make_client(_app(ElementDetector(ocr=FakeOCR())))

    resposta = cliente.post(
        "/api/vision/elements",
        json={"image": "nao e base64!", "image_mime": "image/png"},
    )

    assert resposta.status_code == 422
    assert "base64" in resposta.json()["detail"]


def test_rota_rejeita_imagem_invalida(make_client) -> None:
    cliente = make_client(_app(ElementDetector(ocr=FakeOCR())))

    resposta = _post_elementos(cliente, b"nao e imagem")

    assert resposta.status_code == 422
    assert "imagem_invalida" in resposta.json()["detail"]


def test_rota_rejeita_imagem_acima_de_5_mib(make_client) -> None:
    cliente = make_client(_app(ElementDetector(ocr=FakeOCR())))
    grande = b"x" * (5 * 1024 * 1024 + 1)

    resposta = _post_elementos(cliente, grande)

    assert resposta.status_code == 413


def test_rota_devolve_503_sem_tesseract(make_client) -> None:
    detector = ElementDetector(
        ocr=FakeOCR(error=OCRProcessingError("Tesseract não encontrado."))
    )
    cliente = make_client(_app(detector))

    resposta = _post_elementos(cliente, _png_vazio())

    assert resposta.status_code == 503
    assert resposta.json()["error"] == "elements_unavailable"


@pytest.mark.skipif(
    _find_tesseract() is None, reason="Tesseract não está instalado"
)
def test_integracao_real_identifica_texto_e_moldura() -> None:
    imagem = Image.new("RGB", (620, 200), (255, 255, 255))
    desenho = ImageDraw.Draw(imagem)
    desenho.rectangle([20, 20, 260, 90], outline=(20, 90, 200), width=2)
    try:
        fonte = ImageFont.truetype("arial.ttf", 32)
    except OSError:
        fonte = ImageFont.load_default()
    desenho.text((40, 40), "JARVIS 12345", fill=(0, 0, 0), font=fonte)
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG")

    resultado = ElementDetector().detect(buffer.getvalue())

    textos = [item.text.upper() for item in resultado.elements]
    assert any("JARVIS" in texto for texto in textos)
    assert any(item.kind == "box" for item in resultado.elements)
