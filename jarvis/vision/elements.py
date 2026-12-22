"""Identificação de elementos visuais em imagens e capturas de tela (item 10).

O detector lê o texto com posição (OCR do Tesseract) e procura molduras
retangulares (botões, campos e painéis) com OpenCV. Não grava arquivos em
disco e não chama a rede.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence

from jarvis.vision.ocr import OCRProcessingError, TesseractProcessor

logger = logging.getLogger(__name__)

#: Menor moldura aceita, em pixels.
MIN_BOX_WIDTH = 32
MIN_BOX_HEIGHT = 20
#: Menor área de moldura aceita, em pixels quadrados.
MIN_BOX_AREA = 800
#: Fração mínima de borda em cada lado da caixa para aceitar a moldura.
MIN_BOX_COVERAGE = 0.85
#: Limite de elementos devolvidos por imagem.
DEFAULT_MAX_ELEMENTS = 200
#: Tipos aceitos para elementos vindos do HTML da página.
HTML_KINDS = frozenset(
    {"button", "input", "link", "heading", "text", "select", "textarea", "box"}
)


class ElementDetectionError(Exception):
    """A imagem não pôde ser lida para identificar elementos."""


@dataclass(frozen=True)
class VisualElement:
    """Um elemento visível na imagem: linha de texto ou moldura retangular."""

    kind: str
    text: str
    x: int
    y: int
    width: int
    height: int
    confidence: Optional[float]


@dataclass(frozen=True)
class ElementDetection:
    """Resultado da identificação: tamanho da imagem e elementos."""

    width: int
    height: int
    elements: List[VisualElement]


class ElementDetector:
    """Identifica textos e molduras retangulares em uma imagem."""

    def __init__(
        self,
        ocr: Optional[TesseractProcessor] = None,
        max_elements: int = DEFAULT_MAX_ELEMENTS,
    ) -> None:
        self.ocr = ocr or TesseractProcessor(languages=["pt", "en"])
        self.max_elements = max_elements

    def detect(
        self,
        image_bytes: bytes,
        html_elements: Sequence[Mapping[str, Any]] | None = None,
    ) -> ElementDetection:
        """Lê ``image_bytes`` e devolve os elementos encontrados.

        ``html_elements`` são elementos da página (HTML) já com posição na
        imagem. Quando presentes, eles têm prioridade: linhas de OCR e molduras
        que se sobrepõem a um elemento HTML são descartadas.

        Raises:
            ElementDetectionError: Bytes vazios ou imagem inválida.
            OCRProcessingError: Tesseract, pytesseract, Pillow ou OpenCV
                indisponíveis, ou falha do OCR.
        """
        if not image_bytes:
            raise ElementDetectionError("A imagem está vazia.")
        image = self._open_image(image_bytes)
        width, height = image.size
        lines = self.ocr.extract_lines_with_boxes(image_bytes)
        boxes = self._detect_boxes(image, width, height)
        html = _html_elements(html_elements, width, height)
        merged = self._merge(lines, boxes)
        elements = _merge_html(html, merged)
        elements.sort(key=lambda item: (item.y, item.x, item.kind))
        logger.debug(
            "Elementos identificados: %dx%d boxes=%d lines=%d html=%d total=%d",
            width,
            height,
            len(boxes),
            len(lines),
            len(html),
            len(elements),
        )
        return ElementDetection(
            width=width,
            height=height,
            elements=elements[: self.max_elements],
        )

    @staticmethod
    def _open_image(image_bytes: bytes):
        try:
            from PIL import Image
        except ImportError as exc:
            raise OCRProcessingError(
                "O pacote Pillow não está instalado para ler imagens."
            ) from exc
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:
                image.load()
                return image.convert("RGB")
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Imagem inválida para identificação de elementos: %s",
                type(exc).__name__,
            )
            raise ElementDetectionError("A imagem não pôde ser lida.") from exc

    @staticmethod
    def _detect_boxes(image, width: int, height: int) -> List[tuple[int, int, int, int]]:
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise OCRProcessingError(
                "O pacote opencv-python-headless não está instalado para "
                "identificar elementos."
            ) from exc

        array = np.array(image)
        gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray, 30, 120)
        # Alarga a borda 2 px para tolerar o deslocamento de 1 px do Canny.
        mask = cv2.dilate(edges, np.ones((5, 5), np.uint8))
        contours, _ = cv2.findContours(
            edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
        )
        image_area = max(1, width * height)
        found: set[tuple[int, int, int, int]] = set()
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w < MIN_BOX_WIDTH or h < MIN_BOX_HEIGHT:
                continue
            area = w * h
            if area < MIN_BOX_AREA or area >= image_area * 0.9:
                continue
            if _frame_coverage(mask, x, y, w, h) < MIN_BOX_COVERAGE:
                continue
            found.add((int(x), int(y), int(w), int(h)))
        return _dedupe_boxes(found)

    @staticmethod
    def _merge(
        lines: List[dict], boxes: List[tuple[int, int, int, int]]
    ) -> List[VisualElement]:
        """Junta caixas e linhas. O texto dentro de uma caixa fica na caixa."""
        elements: List[VisualElement] = []
        used_lines: set[int] = set()
        for box in boxes:
            bx, by, bw, bh = box
            inside = [
                index
                for index, line in enumerate(lines)
                if _center_inside(line, bx, by, bw, bh)
            ]
            used_lines.update(inside)
            text = " ".join(
                str(lines[index]["text"])
                for index in inside
                if lines[index].get("text")
            )
            confidence = (
                round(
                    sum(float(lines[index]["confidence"]) for index in inside)
                    / len(inside),
                    2,
                )
                if inside
                else None
            )
            elements.append(
                VisualElement(
                    kind="box",
                    text=text,
                    x=bx,
                    y=by,
                    width=bw,
                    height=bh,
                    confidence=confidence,
                )
            )
        for index, line in enumerate(lines):
            if index in used_lines:
                continue
            elements.append(
                VisualElement(
                    kind="text",
                    text=str(line.get("text", "")),
                    x=int(line.get("x", 0)),
                    y=int(line.get("y", 0)),
                    width=int(line.get("width", 0)),
                    height=int(line.get("height", 0)),
                    confidence=round(float(line.get("confidence", 0.0)), 2),
                )
            )
        return elements


def _html_elements(
    items: Sequence[Mapping[str, Any]] | None, width: int, height: int
) -> List[VisualElement]:
    """Converte elementos HTML válidos dentro dos limites da imagem."""
    elements: List[VisualElement] = []
    for item in items or []:
        try:
            x = int(item.get("x", 0))
            y = int(item.get("y", 0))
            w = int(item.get("width", 0))
            h = int(item.get("height", 0))
        except (TypeError, ValueError):
            continue
        if w < 4 or h < 4 or x >= width or y >= height:
            continue
        x = max(0, x)
        y = max(0, y)
        w = min(w, width - x)
        h = min(h, height - y)
        if w < 4 or h < 4:
            continue
        kind = str(item.get("kind", "text"))
        if kind not in HTML_KINDS:
            kind = "text"
        elements.append(
            VisualElement(
                kind=kind,
                text=str(item.get("text", ""))[:500],
                x=x,
                y=y,
                width=w,
                height=h,
                confidence=None,
            )
        )
    return elements


def _overlaps(item: VisualElement, html: VisualElement) -> bool:
    """True quando o elemento está dentro de um elemento HTML ou muito perto."""
    cx = item.x + item.width / 2
    cy = item.y + item.height / 2
    if (
        html.x - 4 <= cx <= html.x + html.width + 4
        and html.y - 4 <= cy <= html.y + html.height + 4
    ):
        return True
    left = max(item.x, html.x)
    top = max(item.y, html.y)
    right = min(item.x + item.width, html.x + html.width)
    bottom = min(item.y + item.height, html.y + html.height)
    if right <= left or bottom <= top:
        return False
    intersection = (right - left) * (bottom - top)
    smaller = max(1, min(item.width * item.height, html.width * html.height))
    return intersection / smaller >= 0.5


def _merge_html(
    html: List[VisualElement], detected: List[VisualElement]
) -> List[VisualElement]:
    """Junta os elementos HTML (prioridade) com os detectados na imagem."""
    if not html:
        return list(detected)
    return [*html, *[item for item in detected if not any(_overlaps(item, h) for h in html)]]


def _frame_coverage(mask, x: int, y: int, w: int, h: int) -> float:
    """Fração dos quatro lados da caixa que tem borda por perto."""
    points = []
    for offset in range(0, w, 2):
        points.append((x + offset, y))
        points.append((x + offset, y + h - 1))
    for offset in range(0, h, 2):
        points.append((x, y + offset))
        points.append((x + w - 1, y + offset))
    if not points:
        return 0.0
    hits = sum(1 for px, py in points if mask[py, px] > 0)
    return hits / len(points)


def _center_inside(
    line: dict, bx: int, by: int, bw: int, bh: int, margin: int = 2
) -> bool:
    cx = float(line.get("x", 0)) + float(line.get("width", 0)) / 2
    cy = float(line.get("y", 0)) + float(line.get("height", 0)) / 2
    return (
        bx - margin <= cx <= bx + bw + margin
        and by - margin <= cy <= by + bh + margin
    )


def _dedupe_boxes(
    boxes: set[tuple[int, int, int, int]],
) -> List[tuple[int, int, int, int]]:
    """Remove molduras contidas em outra maior (bordas duplicadas)."""
    ordered = sorted(boxes, key=lambda box: box[2] * box[3], reverse=True)
    kept: List[tuple[int, int, int, int]] = []
    for box in ordered:
        if not any(_contains(outer, box) for outer in kept):
            kept.append(box)
    return kept


def _contains(
    outer: tuple[int, int, int, int],
    inner: tuple[int, int, int, int],
    margin: int = 2,
) -> bool:
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return (
        ix >= ox - margin
        and iy >= oy - margin
        and ix + iw <= ox + ow + margin
        and iy + ih <= oy + oh + margin
    )
