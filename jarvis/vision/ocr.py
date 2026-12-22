"""
OCR processing module for J.A.R.V.I.S.

Uses EasyOCR for text extraction from images.
Supports single-language and multi-language OCR with automatic language detection.

Princípios ASD-STE100:
- Código direto e claro, sem ambiguidade
- Tratamento de erros explícito com OCRProcessingError
- Logging ativo em todas as operações
- Processamento otimizado para uso em assistente pessoal
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

#: Converte códigos de idioma do EasyOCR ("en", "pt") para os do Tesseract.
_TESSERACT_LANG_CODES = {
    "en": "eng",
    "pt": "por",
    "es": "spa",
    "fr": "fra",
    "de": "deu",
    "it": "ita",
    "ja": "jpn",
    "ko": "kor",
    "zh": "chi_sim",
    "ru": "rus",
}


def _find_tesseract() -> Optional[str]:
    """Procura o executável do Tesseract no PATH, no JARVIS_TESSERACT_CMD e no Windows."""
    import shutil

    configured = os.environ.get("JARVIS_TESSERACT_CMD", "").strip()
    if configured:
        return configured if os.path.isfile(configured) else None
    found = shutil.which("tesseract")
    if found:
        return found
    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(
            os.path.join(local, "Programs", "Tesseract-OCR", "tesseract.exe")
        )
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


class OCRProcessingError(Exception):
    """Erro específico do modulo de processamento OCR."""


@dataclass
class OCRResult:
    """Result structure from OCR processing."""

    text: str
    lines: List[dict]
    average_confidence: float
    num_detections: int


class EasyOCRProcessor:
    """Processador de O usando EasyOCR para extração de texto de imagens.

    Responsibilities:
    - Initialize EasyOCR reader (can be slow, cached after init)
    - Extract text from image bytes or file paths
    - Support multiple languages
    - Return structured results with bounding boxes and confidence
    """

    def __init__(
        self,
        languages: List[str] = None,
        use_gpu: bool = False,
        gpu_memory_fraction: float = 0.5,
    ) -> None:
        """Inicializa o processador EasyOCR.

        Args:
            languages: List of language codes (ex: ['en'], ['pt'], ['en', 'pt']).
                       None = default to English.
            use_gpu: Whether to use GPU for OCR processing.
            gpu_memory_fraction: Fraction of GPU memory to use (if GPU enabled).

        Princípios ASD-STE100:
        - Initialize once, reuse for multiple captures (Eficiência de recursos)
        - Nomes de parâmetros descriptivos em inglês
        - Logging de todas as operações críticas
        """
        if languages is None:
            languages = ["en"]
        self.languages = languages
        self.use_gpu = use_gpu
        self.gpu_memory_fraction = gpu_memory_fraction
        self._reader = None
        self._initialized = False
        logger.info(
            "EasyOCRProcessor configurado: idiomas=%s, GPU=%s",
            languages,
            use_gpu,
        )

    def load_model(self) -> None:
        """Load the EasyOCR model.

        Must be called before OCR processing. The model is cached after first load.

        Raises:
            OCRProcessingError: If EasyOCR is not available or model fails to load.
        """
        if self._initialized:
            logger.debug("EasyOCR model already loaded")
            return

        try:
            from easyocr import Reader

            self._reader = Reader(
                self.languages,
                gpu=self.use_gpu,
                gpu_memory_fraction=self.gpu_memory_fraction,
            )
            self._initialized = True
            logger.info(
                "EasyOCR model loaded successfully: languages=%s, GPU=%s",
                self.languages,
                self.use_gpu,
            )
        except ImportError as exc:
            logger.error("EasyOCR not installed: %s", exc)
            raise OCRProcessingError(
                f"EasyOCR não disponível: {exc}"
            ) from exc
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to load EasyOCR model: %s", exc)
            raise OCRProcessingError(
                f"Não foi possível carregar o modelo EasyOCR: {exc}"
            ) from exc

    def extract_text(self, image_source: "ImageSource") -> OCRResult:
        """Extract text from an image.

        Args:
            image_source: ImageSource object (file path or bytes).

        Returns:
            OCRResult with extracted text and metadata.

        Raises:
            OCRProcessingError: If image cannot be processed or OCR fails.
        """
        if not self._initialized:
            self.load_model()

        if self._reader is None:
            raise OCRProcessingError("EasyOCR reader not initialized")

        try:
            # Get the image as bytes or path
            if hasattr(image_source, "path"):
                # File path
                result = self._reader.readtext(image_source.path)
            elif hasattr(image_source, "bytes"):
                # Bytes - write to temp file for EasyOCR
                import tempfile
                import os

                with tempfile.NamedTemporaryFile(
                    suffix=".png", delete=False
                ) as tmp:
                    tmp.write(image_source.bytes)
                    tmp_path = tmp.name
                try:
                    result = self._reader.readtext(tmp_path)
                finally:
                    os.unlink(tmp_path)
            else:
                raise OCRProcessingError(
                    "ImageSource must have 'path' or 'bytes' attribute"
                )

            # Process results into structured format
            text_lines = []
            total_confidence = 0.0
            valid_detections = 0

            for detection in result:
                text = detection[1]
                confidence = detection[2]
                text_lines.append(
                    {"text": text, "confidence": confidence}
                )
                total_confidence += confidence
                valid_detections += 1

            avg_confidence = (
                total_confidence / valid_detections if valid_detections > 0 else 0.0
            )

            logger.debug(
                "OCR extraction completed: %d detections, avg confidence: %.2f",
                valid_detections,
                avg_confidence,
            )

            return OCRResult(
                text=" ".join(line["text"] for line in text_lines if line["text"]),
                lines=text_lines,
                average_confidence=avg_confidence,
                num_detections=valid_detections,
            )

        except Exception as exc:  # pylint: disable=broad-except
            logger.error("OCR processing failed: %s", exc)
            raise OCRProcessingError(f"Falha no processamento OCR: {exc}") from exc

    def extract_text_from_bytes(self, image_bytes: bytes) -> OCRResult:
        """Extract text from image bytes.

        Convenience method that creates a temporary image source from bytes.

        Args:
            image_bytes: Raw image bytes (PNG, JPEG, etc.).

        Returns:
            OCRResult with extracted text and metadata.

        Raises:
            OCRProcessingError: If image cannot be processed or OCR fails.
        """

        class _ImageBytesSource:
            def __init__(self, b: bytes):
                self.bytes = b

        return self.extract_text(_ImageBytesSource(image_bytes))

    def extract_text_from_path(self, image_path: str) -> OCRResult:
        """Extract text from an image file path.

        Convenience method.

        Args:
            image_path: Path to the image file.

        Returns:
            OCRResult with extracted text and metadata.

        Raises:
            OCRProcessingError: If image cannot be processed or OCR fails.
        """

        class _ImagePathSource:
            def __init__(self, p: str):
                self.path = p

        return self.extract_text(_ImagePathSource(image_path))


class TesseractProcessor:
    """Processador de OCR com Tesseract, alternativa ao EasyOCR.

    Usa a mesma interface do ``EasyOCRProcessor`` e devolve ``OCRResult``.
    Exige o pacote Python ``pytesseract`` e o programa Tesseract instalado.
    O caminho do executável pode ser definido em ``JARVIS_TESSERACT_CMD``.
    """

    def __init__(
        self,
        languages: List[str] = None,
        tesseract_cmd: Optional[str] = None,
    ) -> None:
        """Inicializa o processador Tesseract.

        Args:
            languages: Códigos de idioma (ex: ['en'], ['pt'], ['en', 'pt']).
                       None usar apenas inglês.
            tesseract_cmd: Caminho do executável do Tesseract. None procura no
                       sistema.
        """
        if languages is None:
            languages = ["en"]
        self.languages = languages
        self.tesseract_cmd = tesseract_cmd
        self._pytesseract = None
        self._initialized = False
        logger.info(
            "TesseractProcessor configurado: idiomas=%s, cmd=%s",
            languages,
            tesseract_cmd,
        )

    @property
    def language_string(self) -> str:
        """Idiomas no formato do Tesseract (ex.: ``por+eng``)."""
        return "+".join(
            _TESSERACT_LANG_CODES.get(code.lower(), code)
            for code in self.languages
        )

    def load_model(self) -> None:
        """Verifica o pacote e o executável do Tesseract.

        Raises:
            OCRProcessingError: Se o pytesseract ou o Tesseract não estiverem
                disponíveis.
        """
        if self._initialized:
            logger.debug("Tesseract model already loaded")
            return

        try:
            import pytesseract
        except ImportError as exc:
            logger.error("pytesseract not installed: %s", exc)
            raise OCRProcessingError(
                f"pytesseract não disponível: {exc}"
            ) from exc

        command = self.tesseract_cmd or _find_tesseract()
        if not command:
            logger.error("Tesseract executable not found")
            raise OCRProcessingError(
                "Tesseract não encontrado. Instale o Tesseract OCR "
                "(ex.: winget install UB-Mannheim.TesseractOCR) ou defina "
                "JARVIS_TESSERACT_CMD com o caminho do executável."
            )

        pytesseract.pytesseract.tesseract_cmd = command
        try:
            version = pytesseract.get_tesseract_version()
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to load Tesseract: %s", exc)
            raise OCRProcessingError(
                f"Não foi possível carregar o Tesseract: {exc}"
            ) from exc

        self._pytesseract = pytesseract
        self.tesseract_cmd = command
        self._initialized = True
        logger.info(
            "Tesseract loaded successfully: version=%s, languages=%s",
            version,
            self.language_string,
        )

    def _run_data(self, image_source: "ImageSource") -> dict:
        """Abre a imagem e devolve os dados brutos do ``image_to_data``.

        Raises:
            OCRProcessingError: Fonte inválida ou falha ao abrir a imagem.
        """
        if not self._initialized:
            self.load_model()

        if self._pytesseract is None:
            raise OCRProcessingError("Tesseract reader not initialized")

        has_path = getattr(image_source, "path", None) is not None
        has_bytes = getattr(image_source, "bytes", None) is not None
        if not has_path and not has_bytes:
            raise OCRProcessingError(
                "ImageSource must have 'path' or 'bytes' attribute"
            )

        try:
            import io

            from PIL import Image

            if has_path:
                image = Image.open(image_source.path)
            else:
                image = Image.open(io.BytesIO(image_source.bytes))

            with image:
                return self._pytesseract.image_to_data(
                    image,
                    lang=self.language_string,
                    output_type=self._pytesseract.Output.DICT,
                )
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("OCR processing failed: %s", exc)
            raise OCRProcessingError(f"Falha no processamento OCR: {exc}") from exc

    def extract_text(self, image_source: "ImageSource") -> OCRResult:
        """Extrai texto de uma imagem.

        Args:
            image_source: Objeto com ``path`` ou ``bytes``.

        Returns:
            OCRResult com texto, linhas, confiança média e número de linhas.

        Raises:
            OCRProcessingError: Se a imagem não puder ser lida ou o OCR falhar.
        """
        data = self._run_data(image_source)

        text_lines = _tesseract_lines(data)
        avg_confidence = (
            sum(line["confidence"] for line in text_lines) / len(text_lines)
            if text_lines
            else 0.0
        )

        logger.debug(
            "OCR extraction completed: %d lines, avg confidence: %.2f",
            len(text_lines),
            avg_confidence,
        )

        return OCRResult(
            text=" ".join(line["text"] for line in text_lines if line["text"]),
            lines=text_lines,
            average_confidence=avg_confidence,
            num_detections=len(text_lines),
        )

    def extract_text_from_bytes(self, image_bytes: bytes) -> OCRResult:
        """Extrai texto de bytes de imagem."""
        return self.extract_text(ImageSource(bytes_data=image_bytes))

    def extract_text_from_path(self, image_path: str) -> OCRResult:
        """Extrai texto de um arquivo de imagem."""
        return self.extract_text(ImageSource(path=image_path))

    def extract_lines_with_boxes(self, image_bytes: bytes) -> List[dict]:
        """Extrai as linhas de texto com a caixa delimitadora de cada uma.

        Returns:
            Lista de dicionários com ``text``, ``confidence``, ``x``, ``y``,
            ``width`` e ``height``. Usada pela identificação de elementos.

        Raises:
            OCRProcessingError: Se a imagem não puder ser lida ou o OCR falhar.
        """
        data = self._run_data(ImageSource(bytes_data=image_bytes))
        return _tesseract_lines(data, with_boxes=True)


def _tesseract_lines(data: dict, *, with_boxes: bool = False) -> List[dict]:
    """Agrupa as palavras do Tesseract em linhas com confiança média."""
    texts = data.get("text", [])
    confidences = data.get("conf", [])
    blocks = data.get("block_num", [])
    paragraphs = data.get("par_num", [])
    line_numbers = data.get("line_num", [])
    lefts = data.get("left", [])
    tops = data.get("top", [])
    widths = data.get("width", [])
    heights = data.get("height", [])
    grouped: dict = {}
    for index, raw_text in enumerate(texts):
        text = (raw_text or "").strip()
        if not text:
            continue
        try:
            confidence = float(confidences[index])
        except (IndexError, TypeError, ValueError):
            continue
        if confidence < 0:
            continue
        key = (
            blocks[index] if index < len(blocks) else 0,
            paragraphs[index] if index < len(paragraphs) else 0,
            line_numbers[index] if index < len(line_numbers) else 0,
        )
        entry = grouped.setdefault(key, {"words": [], "confidences": []})
        entry["words"].append(text)
        entry["confidences"].append(confidence)
        if (
            with_boxes
            and index < len(lefts)
            and index < len(tops)
            and index < len(widths)
            and index < len(heights)
        ):
            left = float(lefts[index])
            top = float(tops[index])
            entry.setdefault("lefts", []).append(left)
            entry.setdefault("tops", []).append(top)
            entry.setdefault("rights", []).append(left + float(widths[index]))
            entry.setdefault("bottoms", []).append(top + float(heights[index]))

    lines = []
    for entry in grouped.values():
        words = entry["words"]
        values = entry["confidences"]
        line = {
            "text": " ".join(words),
            "confidence": round(sum(values) / len(values), 4),
        }
        if with_boxes:
            left_values = entry.get("lefts") or [0.0]
            top_values = entry.get("tops") or [0.0]
            right_values = entry.get("rights") or [0.0]
            bottom_values = entry.get("bottoms") or [0.0]
            x = int(round(min(left_values)))
            y = int(round(min(top_values)))
            line.update(
                {
                    "x": x,
                    "y": y,
                    "width": int(round(max(right_values))) - x,
                    "height": int(round(max(bottom_values))) - y,
                }
            )
        lines.append(line)
    return lines


class ImageSource:
    """Generic image source abstraction for OCR processing.

    Accepts either a file path or raw bytes as the image source.
    """

    def __init__(self, path: str = None, bytes_data: bytes = None) -> None:
        """Inicializa a fonte de imagem.

        Args:
            path: File path to the image.
            bytes_data: Raw image bytes.
        """
        self.path = path
        self.bytes = bytes_data