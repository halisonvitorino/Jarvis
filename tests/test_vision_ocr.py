"""Tesseract como alternativa de OCR (item 8 das pendências).

O pytesseract é um dublê. Nenhum teste depende do programa Tesseract instalado,
exceto o teste de integração no fim, que é pulado quando o executável falta.
"""

from __future__ import annotations

import io
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

from jarvis.vision.ocr import (
    OCRProcessingError,
    TesseractProcessor,
    _find_tesseract,
)


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (20, 10), (255, 255, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


def _fake_pytesseract(version="5.3.0", data=None):
    chamadas: list[dict] = []

    def image_to_data(image, lang=None, output_type=None):  # noqa: ANN001
        chamadas.append({"lang": lang, "output_type": output_type})
        if data is not None:
            return data
        return {
            "text": ["JARVIS", "TESTE", "", "ruido", "Segunda"],
            "conf": ["95.0", "85.0", "90.0", "-1", "70.0"],
            "block_num": [1, 1, 1, 1, 2],
            "par_num": [1, 1, 1, 1, 1],
            "line_num": [1, 1, 1, 1, 1],
        }

    def get_tesseract_version():
        if isinstance(version, Exception):
            raise version
        return version

    fake = SimpleNamespace(
        pytesseract=SimpleNamespace(tesseract_cmd=""),
        Output=SimpleNamespace(DICT="dict"),
        get_tesseract_version=get_tesseract_version,
        image_to_data=image_to_data,
    )
    return fake, chamadas


def _use_fake(monkeypatch, fake) -> None:
    monkeypatch.setitem(sys.modules, "pytesseract", fake)


def test_extrai_texto_agrupado_em_linhas(monkeypatch) -> None:
    fake, chamadas = _fake_pytesseract()
    _use_fake(monkeypatch, fake)
    processador = TesseractProcessor(
        languages=["pt", "en"], tesseract_cmd="C:/fake/tesseract.exe"
    )

    resultado = processador.extract_text_from_bytes(_png())

    assert resultado.text == "JARVIS TESTE Segunda"
    assert resultado.num_detections == 2
    assert resultado.average_confidence == pytest.approx(80.0)
    assert resultado.lines[0] == {"text": "JARVIS TESTE", "confidence": 90.0}
    assert resultado.lines[1] == {"text": "Segunda", "confidence": 70.0}
    assert chamadas == [{"lang": "por+eng", "output_type": "dict"}]
    assert fake.pytesseract.tesseract_cmd == "C:/fake/tesseract.exe"
    assert processador.language_string == "por+eng"


def test_extrai_texto_de_arquivo(monkeypatch, tmp_path) -> None:
    fake, _ = _fake_pytesseract()
    _use_fake(monkeypatch, fake)
    caminho = tmp_path / "tela.png"
    caminho.write_bytes(_png())
    processador = TesseractProcessor(tesseract_cmd="fake")

    resultado = processador.extract_text_from_path(str(caminho))

    assert "JARVIS" in resultado.text


def test_erro_quando_tesseract_nao_esta_instalado(monkeypatch) -> None:
    fake, _ = _fake_pytesseract()
    _use_fake(monkeypatch, fake)
    monkeypatch.setattr(
        "jarvis.vision.ocr._find_tesseract", lambda: None
    )
    processador = TesseractProcessor()

    with pytest.raises(OCRProcessingError, match="Tesseract não encontrado"):
        processador.load_model()


def test_erro_quando_pytesseract_nao_esta_instalado(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "pytesseract", None)
    processador = TesseractProcessor(tesseract_cmd="fake")

    with pytest.raises(OCRProcessingError, match="pytesseract"):
        processador.load_model()


def test_erro_quando_executavel_falha(monkeypatch) -> None:
    fake, _ = _fake_pytesseract(version=RuntimeError("binário inválido"))
    _use_fake(monkeypatch, fake)
    processador = TesseractProcessor(tesseract_cmd="fake")

    with pytest.raises(OCRProcessingError, match="Não foi possível carregar"):
        processador.load_model()


def test_fonte_invalida_devolve_erro(monkeypatch) -> None:
    fake, _ = _fake_pytesseract()
    _use_fake(monkeypatch, fake)
    processador = TesseractProcessor(tesseract_cmd="fake")

    with pytest.raises(OCRProcessingError, match="path"):
        processador.extract_text(SimpleNamespace())


def test_imagem_invalida_devolve_erro(monkeypatch) -> None:
    fake, _ = _fake_pytesseract()
    _use_fake(monkeypatch, fake)
    processador = TesseractProcessor(tesseract_cmd="fake")

    with pytest.raises(OCRProcessingError, match="Falha no processamento OCR"):
        processador.extract_text_from_bytes(b"nao e imagem")


def test_env_define_o_caminho_do_tesseract(monkeypatch, tmp_path) -> None:
    executavel = tmp_path / "tesseract.exe"
    executavel.write_bytes(b"")
    monkeypatch.setenv("JARVIS_TESSERACT_CMD", str(executavel))

    assert _find_tesseract() == str(executavel)


@pytest.mark.skipif(
    _find_tesseract() is None, reason="Tesseract não está instalado"
)
def test_integracao_com_tesseract_real(tmp_path) -> None:
    from PIL import ImageDraw, ImageFont

    imagem = Image.new("RGB", (600, 160), (255, 255, 255))
    try:
        fonte = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        fonte = ImageFont.load_default()
    ImageDraw.Draw(imagem).text((20, 40), "JARVIS 12345", fill=(0, 0, 0), font=fonte)
    caminho = tmp_path / "texto.png"
    imagem.save(caminho, format="PNG")

    resultado = TesseractProcessor(languages=["en"]).extract_text_from_path(
        str(caminho)
    )

    assert "JARVIS" in resultado.text.upper()
