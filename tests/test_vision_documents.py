"""Leitura de documentos (PDF, DOCX e texto) no item 9 das pendências.

PDF e DOCX são gerados de verdade em memória para testar pypdf e python-docx.
Nenhum arquivo é gravado em disco e nenhuma chamada sai para a rede.
"""

from __future__ import annotations

import base64
import io

import pytest

from api_fixtures import create_test_manager
from jarvis.integrations.ai_client import AIClient
from jarvis.ui.api import create_app
from jarvis.vision.document_reader import (
    MAX_DOCUMENT_BYTES,
    MAX_DOCUMENT_TEXT_CHARS,
    DocumentReadError,
    DocumentReader,
    UnsupportedDocumentError,
)


def _pdf_with_text(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 24 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        (
            b"<< /Length "
            + str(len(stream)).encode()
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def _docx_with_text() -> bytes:
    import docx

    document = docx.Document()
    document.add_paragraph("Relatório do JARVIS")
    document.add_paragraph("Linha do documento")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Nome"
    table.cell(0, 1).text = "Halison"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_le_texto_utf8() -> None:
    resultado = DocumentReader().read_bytes(
        "Ação do JARVIS".encode("utf-8"), "notas.txt"
    )

    assert resultado.format == "text"
    assert resultado.text == "Ação do JARVIS"
    assert resultado.filename == "notas.txt"
    assert resultado.pages is None
    assert resultado.char_count == 14
    assert resultado.truncated is False


def test_le_texto_cp1252_quando_nao_e_utf8() -> None:
    resultado = DocumentReader().read_bytes("Ação".encode("cp1252"), "notas.txt")

    assert resultado.text == "Ação"


def test_rejeita_extensao_nao_suportada() -> None:
    with pytest.raises(UnsupportedDocumentError, match="não suportado"):
        DocumentReader().read_bytes(b"conteudo", "planilha.xlsx")


def test_rejeita_nome_vazio() -> None:
    with pytest.raises(UnsupportedDocumentError, match="nome"):
        DocumentReader().read_bytes(b"conteudo", "   ")


def test_rejeita_documento_vazio() -> None:
    with pytest.raises(DocumentReadError, match="vazio"):
        DocumentReader().read_bytes(b"", "notas.txt")


def test_rejeita_documento_acima_do_limite() -> None:
    with pytest.raises(DocumentReadError, match="5 MiB"):
        DocumentReader().read_bytes(
            b"x" * (MAX_DOCUMENT_BYTES + 1), "notas.txt"
        )


def test_trunca_texto_longo() -> None:
    texto = "a" * (MAX_DOCUMENT_TEXT_CHARS + 50)

    resultado = DocumentReader().read_bytes(texto.encode(), "longo.txt")

    assert resultado.truncated is True
    assert len(resultado.text) == MAX_DOCUMENT_TEXT_CHARS
    assert resultado.char_count == MAX_DOCUMENT_TEXT_CHARS + 50


def test_rejeita_documento_sem_texto() -> None:
    with pytest.raises(DocumentReadError, match="Nenhum texto"):
        DocumentReader().read_bytes(b"   \n\n", "vazio.txt")


def test_le_pdf_real() -> None:
    resultado = DocumentReader().read_bytes(
        _pdf_with_text("JARVIS PDF"), "relatorio.pdf"
    )

    assert resultado.format == "pdf"
    assert resultado.pages == 1
    assert "JARVIS PDF" in resultado.text


def test_rejeita_pdf_invalido() -> None:
    with pytest.raises(DocumentReadError, match="PDF"):
        DocumentReader().read_bytes(b"nao e pdf", "quebrado.pdf")


def test_le_docx_real_com_tabela() -> None:
    resultado = DocumentReader().read_bytes(_docx_with_text(), "relatorio.docx")

    assert resultado.format == "docx"
    assert resultado.pages is None
    assert "Relatório do JARVIS" in resultado.text
    assert "Linha do documento" in resultado.text
    assert "Nome | Halison" in resultado.text


def test_rejeita_docx_invalido() -> None:
    with pytest.raises(DocumentReadError, match="DOCX"):
        DocumentReader().read_bytes(b"nao e docx", "quebrado.docx")


class PromptClient(AIClient):
    """Cliente de texto que registra o prompt recebido."""

    def __init__(self, response: str = "li o documento") -> None:
        self.response = response
        self.prompts: list[str] = []

    def generate(self, prompt, system_prompt=None, model=None, **kwargs) -> str:  # noqa: ANN001
        self.prompts.append(prompt)
        return self.response

    def is_available(self) -> bool:
        return True

    def health_check(self) -> dict:
        return {"available": True}


class VisionClient(PromptClient):
    """Cliente multimodal que registra prompt, imagem e tipo."""

    def __init__(self, response: str = "vi imagem e documento") -> None:
        super().__init__(response)
        self.images: list[dict] = []

    def generate_with_image(
        self, prompt, image_bytes, mime_type, system_prompt=None, model=None, **kwargs
    ) -> str:  # noqa: ANN001
        self.prompts.append(prompt)
        self.images.append({"bytes": image_bytes, "mime_type": mime_type})
        return self.response


def _app(cliente: AIClient):
    manager = create_test_manager()
    anterior = manager.registry.spec("gemini")
    manager.registry.register(
        "gemini", cliente, error_type=anterior.error_type, model=anterior.model
    )
    return create_app(manager=manager, tts=None, load_tts=False)


def _chat_documento(cliente, nome: str, conteudo: bytes, **extra):
    sessao = cliente.post("/api/sessions", json={"title": "documento"}).json()
    corpo = {
        "session_id": sessao["session_id"],
        "message": "resuma este documento",
        "document": base64.b64encode(conteudo).decode("ascii"),
        "document_name": nome,
        **extra,
    }
    return cliente.post("/api/chat", json=corpo)


def test_chat_envia_texto_do_documento_ao_modelo(make_client) -> None:
    modelo = PromptClient()

    resposta = _chat_documento(
        make_client(_app(modelo)), "notas.txt", "JARVIS DOCUMENTO".encode()
    )

    assert resposta.status_code == 200
    assert resposta.json()["response"] == "li o documento"
    assert "[Documento: notas.txt]" in modelo.prompts[-1]
    assert "JARVIS DOCUMENTO" in modelo.prompts[-1]


def test_chat_aceita_pdf_e_docx(make_client) -> None:
    for nome, conteudo, esperado in (
        ("relatorio.pdf", _pdf_with_text("JARVIS PDF"), "JARVIS PDF"),
        ("relatorio.docx", _docx_with_text(), "Relatório do JARVIS"),
    ):
        modelo = PromptClient()
        resposta = _chat_documento(
            make_client(_app(modelo)), nome, conteudo
        )

        assert resposta.status_code == 200
        assert esperado in modelo.prompts[-1]


def test_chat_com_imagem_e_documento_envia_os_dois(make_client) -> None:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (255, 255, 255)).save(buffer, format="PNG")
    modelo = VisionClient()

    resposta = _chat_documento(
        make_client(_app(modelo)),
        "notas.txt",
        b"documento junto com imagem",
        image=base64.b64encode(buffer.getvalue()).decode("ascii"),
        image_mime="image/png",
    )

    assert resposta.status_code == 200
    assert "documento junto com imagem" in modelo.prompts[-1]
    assert modelo.images[-1]["mime_type"] == "image/png"


def test_chat_rejeita_extensao_nao_suportada(make_client) -> None:
    resposta = _chat_documento(
        make_client(_app(PromptClient())), "planilha.xlsx", b"conteudo"
    )

    assert resposta.status_code == 422
    assert "não suportado" in resposta.json()["detail"]


def test_chat_rejeita_documento_sem_nome(make_client) -> None:
    cliente = make_client(_app(PromptClient()))
    sessao = cliente.post("/api/sessions", json={"title": "documento"}).json()
    resposta = cliente.post(
        "/api/chat",
        json={
            "session_id": sessao["session_id"],
            "message": "resuma",
            "document": base64.b64encode(b"conteudo").decode("ascii"),
        },
    )

    assert resposta.status_code == 422
    assert "nome" in resposta.json()["detail"]


def test_chat_rejeita_base64_invalido(make_client) -> None:
    cliente = make_client(_app(PromptClient()))
    sessao = cliente.post("/api/sessions", json={"title": "documento"}).json()
    resposta = cliente.post(
        "/api/chat",
        json={
            "session_id": sessao["session_id"],
            "message": "resuma",
            "document": "nao e base64!",
            "document_name": "notas.txt",
        },
    )

    assert resposta.status_code == 422
    assert "base64" in resposta.json()["detail"]


def test_chat_rejeita_documento_acima_de_5_mib(make_client) -> None:
    grande = b"x" * (MAX_DOCUMENT_BYTES + 1)
    resposta = _chat_documento(
        make_client(_app(PromptClient())), "grande.txt", grande
    )

    assert resposta.status_code == 413
