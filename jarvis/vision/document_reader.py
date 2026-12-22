"""Leitura de documentos (PDF, DOCX e texto) sem gravar em disco.

Extrai o texto de documentos enviados em bytes. O texto é limitado a
``MAX_DOCUMENT_TEXT_CHARS`` caracteres para caber no turno do chat.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

#: Maior documento aceito, em bytes.
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
#: Maior texto extraído, em caracteres.
MAX_DOCUMENT_TEXT_CHARS = 10_000
#: Extensões de texto simples.
TEXT_EXTENSIONS = frozenset(
    {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".xml"}
)
#: Extensões aceitas pelo leitor.
SUPPORTED_EXTENSIONS = frozenset({".pdf", ".docx", *TEXT_EXTENSIONS})
#: Lista de formatos para mensagens de erro.
SUPPORTED_FORMATS_LABEL = "PDF, DOCX, TXT, MD, CSV, JSON, LOG ou XML"


class DocumentError(Exception):
    """Erro base da leitura de documentos."""


class UnsupportedDocumentError(DocumentError):
    """O tipo ou o nome do documento não é aceito."""


class DocumentReadError(DocumentError):
    """O documento não pôde ser lido ou não tem texto."""


@dataclass(frozen=True)
class DocumentResult:
    """Texto extraído e metadados de um documento."""

    filename: str
    format: str
    text: str
    pages: Optional[int]
    char_count: int
    truncated: bool


class DocumentReader:
    """Lê PDF, DOCX e arquivos de texto a partir de bytes."""

    def read_bytes(self, data: bytes, filename: str) -> DocumentResult:
        """Extrai o texto de ``data`` conforme a extensão de ``filename``.

        Raises:
            UnsupportedDocumentError: Nome vazio ou extensão não suportada.
            DocumentReadError: Documento vazio, protegido, sem texto ou com
                falha de leitura.
        """
        name = Path((filename or "").strip()).name
        if not name:
            raise UnsupportedDocumentError("Informe o nome do arquivo do documento.")
        extension = Path(name).suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            shown = extension or "sem extensão"
            raise UnsupportedDocumentError(
                f"Tipo de documento '{shown}' não suportado. "
                f"Use {SUPPORTED_FORMATS_LABEL}."
            )
        if not data:
            raise DocumentReadError("O documento está vazio.")
        if len(data) > MAX_DOCUMENT_BYTES:
            raise DocumentReadError("O documento passa do limite de 5 MiB.")

        if extension == ".pdf":
            text, pages = self._read_pdf(data)
            format_name = "pdf"
        elif extension == ".docx":
            text = self._read_docx(data)
            pages = None
            format_name = "docx"
        else:
            text = self._read_text(data)
            pages = None
            format_name = "text"

        return self._finish(name, format_name, text, pages)

    def _finish(
        self,
        filename: str,
        format_name: str,
        text: str,
        pages: Optional[int],
    ) -> DocumentResult:
        normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized:
            raise DocumentReadError("Nenhum texto foi encontrado no documento.")
        char_count = len(normalized)
        truncated = char_count > MAX_DOCUMENT_TEXT_CHARS
        if truncated:
            normalized = normalized[:MAX_DOCUMENT_TEXT_CHARS].rstrip()
        logger.debug(
            "Documento lido: filename=%s format=%s pages=%s chars=%d truncated=%s",
            filename,
            format_name,
            pages,
            char_count,
            truncated,
        )
        return DocumentResult(
            filename=filename,
            format=format_name,
            text=normalized,
            pages=pages,
            char_count=char_count,
            truncated=truncated,
        )

    def _read_pdf(self, data: bytes) -> tuple[str, int]:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            logger.error("pypdf not installed: %s", exc)
            raise DocumentReadError(
                "O pacote pypdf não está instalado para ler PDF."
            ) from exc
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception as exc:  # pylint: disable=broad-except
                    raise DocumentReadError(
                        "PDF protegido por senha não é suportado."
                    ) from exc
            pages = list(reader.pages)
            parts = []
            for page in pages:
                content = (page.extract_text() or "").strip()
                if content:
                    parts.append(content)
            return "\n\n".join(parts), len(pages)
        except DocumentError:
            raise
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to read PDF document: %s", exc)
            raise DocumentReadError(f"Falha ao ler o documento PDF: {exc}") from exc

    def _read_docx(self, data: bytes) -> str:
        try:
            import docx
        except ImportError as exc:
            logger.error("python-docx not installed: %s", exc)
            raise DocumentReadError(
                "O pacote python-docx não está instalado para ler DOCX."
            ) from exc
        try:
            document = docx.Document(io.BytesIO(data))
            parts = [
                paragraph.text.strip()
                for paragraph in document.paragraphs
                if paragraph.text.strip()
            ]
            for table in document.tables:
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    if any(cells):
                        parts.append(" | ".join(cells))
            return "\n".join(parts)
        except DocumentError:
            raise
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to read DOCX document: %s", exc)
            raise DocumentReadError(f"Falha ao ler o documento DOCX: {exc}") from exc

    def _read_text(self, data: bytes) -> str:
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        # latin-1 aceita qualquer byte; fecha a leitura sem erro.
        return data.decode("latin-1")
