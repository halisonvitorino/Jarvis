"""Rotas HTTP da API local."""

from __future__ import annotations

import base64
import binascii
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from jarvis.brain.conversation_manager import (
    ConversationManager,
    IdempotencyConflictError,
)
from jarvis.brain.session_manager import SessionLimitError
from jarvis.core.config import Environment, Settings, get_settings
from jarvis.core.logger import get_logger
from jarvis.integrations.ai_client import (
    AIClientError,
    AllProvidersUnavailableError,
    VisionUnsupportedError,
)
from jarvis.ui.schemas import (
    CaptureRequest,
    ChatRequest,
    ElementsRequest,
    SessionCreateRequest,
    SpeakRequest,
    WakeWordRequest,
)
from jarvis.ui.serializers import serialize_message, serialize_session
from jarvis.vision.document_reader import (
    DocumentError,
    DocumentReader,
    MAX_DOCUMENT_BYTES,
)
from jarvis.vision.elements import ElementDetectionError, ElementDetector
from jarvis.vision.ocr import OCRProcessingError
from jarvis.vision.screenshot import (
    InvalidMonitorError,
    ScreenCapture,
    ScreenshotError,
)
from jarvis.voice.tts import TextToSpeech, TTSError

STATIC_DIR = Path(__file__).with_name("static")

logger = get_logger(__name__)

#: Maior imagem aceita em uma pergunta (D-006/D-007).
MAX_IMAGE_BYTES = 5 * 1024 * 1024
#: Tipos de imagem aceitos pelo cérebro.
ALLOWED_IMAGE_MIME = frozenset({"image/png", "image/jpeg", "image/webp"})
#: Intervalo mínimo entre duas capturas de tela, em segundos (D-006).
CAPTURE_INTERVAL_SECONDS = 2.0


def build_http_router(
    conversation_manager: ConversationManager,
    get_tts: Callable[[], TextToSpeech | None],
    settings: Settings | None = None,
    capture: ScreenCapture | None = None,
    get_wake_word: Callable[[], Any] | None = None,
    elements: ElementDetector | None = None,
) -> APIRouter:
    router = APIRouter()
    current_settings = (
        settings
        or getattr(conversation_manager, "settings", None)
        or get_settings()
    )
    screen_capture = capture or ScreenCapture()
    document_reader = DocumentReader()
    element_detector = elements or ElementDetector()
    last_capture: dict[str, float] = {}
    wake_word_provider = get_wake_word or (lambda: None)

    @router.get("/", response_class=FileResponse)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @router.get("/api/sessions")
    def list_sessions() -> dict[str, list[dict[str, str]]]:
        sessions = conversation_manager.list_sessions()
        return {"sessions": [serialize_session(session) for session in sessions]}

    @router.get("/api/sessions/{session_id}")
    def get_session_detail(session_id: str) -> dict[str, Any]:
        try:
            session = conversation_manager.get_session(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        return {
            "session_id": session.id,
            "title": session.title,
            "created_at": session.created_at.isoformat(),
            "updated_at": session.updated_at.isoformat(),
            "messages": [serialize_message(message) for message in session.messages],
        }

    @router.post("/api/sessions")
    def create_session(payload: SessionCreateRequest) -> dict[str, str]:
        try:
            session = conversation_manager.create_session(payload.title)
        except SessionLimitError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        return {"session_id": session.id, "title": session.title}

    @router.post("/api/chat")
    def chat(payload: ChatRequest) -> dict[str, Any]:
        image_bytes: bytes | None = None
        if payload.image:
            image_bytes = _decode_image(payload.image, payload.image_mime)
        message = payload.message
        if payload.document:
            document_bytes = _decode_document(payload.document)
            try:
                document = document_reader.read_bytes(
                    document_bytes, payload.document_name or ""
                )
            except DocumentError as exc:
                raise HTTPException(
                    status_code=422, detail=f"documento_invalido: {exc}"
                ) from exc
            block = f"[Documento: {document.filename}]\n{document.text}"
            if document.truncated:
                block += "\n[documento truncado]"
            message = f"{payload.message}\n\n{block}"

        try:
            if image_bytes is not None:
                result = conversation_manager.chat_with_image(
                    payload.session_id,
                    message,
                    image_bytes,
                    payload.image_mime or "image/png",
                    request_id=payload.request_id,
                )
            else:
                result = conversation_manager.chat(
                    payload.session_id,
                    message,
                    request_id=payload.request_id,
                )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except VisionUnsupportedError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"vision_unsupported: {exc}",
            ) from exc
        # B-05: provedores esgotados é indisponibilidade (503), não erro interno.
        except AllProvidersUnavailableError:
            raise HTTPException(
                status_code=503,
                detail="Provedor de IA indisponível. Tente de novo.",
            ) from None
        # AIClientError herda de RuntimeError: precisa vir ANTES do except
        # genérico, senão toda falha de provedor viraria 500 (A-002).
        except AIClientError:
            raise HTTPException(
                status_code=503,
                detail="Provedor de IA indisponível. Tente de novo.",
            ) from None
        except RuntimeError as exc:
            # Erro inesperado: 500 sem detalhe interno (C-02/D-04).
            logger.exception("Falha interna no chat (%s).", type(exc).__name__)
            raise HTTPException(
                status_code=500,
                detail="Erro interno ao processar a mensagem.",
            ) from None

        # D-003: o servidor não fala mais. ``spoken`` informa só que o áudio
        # pode ser pedido em ``POST /api/voice/speak``.
        spoken = get_tts() is not None

        return {
            "session_id": result["session_id"],
            "title": result["title"],
            "response": result["response"],
            "model": result["model"],
            "spoken": spoken,
        }

    @router.post("/api/voice/speak")
    def speak(payload: SpeakRequest) -> Response:
        """Sintetiza o texto e devolve o WAV para o navegador (D-003)."""
        tts = get_tts()
        if tts is None:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "tts_unavailable",
                    "message": "O sintetizador de voz não está disponível.",
                },
            )
        try:
            audio = tts.synthesize_bytes(payload.text)
        except TTSError as exc:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "tts_unavailable",
                    "message": f"O sintetizador de voz falhou: {exc}",
                },
            )
        return Response(
            content=audio,
            media_type="audio/wav",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/vision/monitors")
    def list_monitors() -> dict[str, Any]:
        """Lista os monitores que a captura do servidor consegue ver."""
        try:
            monitors = screen_capture.list_monitors()
        except ScreenshotError as exc:
            logger.warning("Falha ao listar monitores (%s).", type(exc).__name__)
            return {
                "available": False,
                "count": 0,
                "monitors": [],
                "combined": None,
            }
        if not monitors:
            return {
                "available": False,
                "count": 0,
                "monitors": [],
                "combined": None,
            }
        left = min(item["left"] for item in monitors)
        top = min(item["top"] for item in monitors)
        right = max(item["left"] + item["width"] for item in monitors)
        bottom = max(item["top"] + item["height"] for item in monitors)
        return {
            "available": True,
            "count": len(monitors),
            "monitors": monitors,
            "combined": {
                "left": left,
                "top": top,
                "width": right - left,
                "height": bottom - top,
            },
        }

    @router.post("/api/vision/capture")
    def capture_screen(payload: CaptureRequest, request: Request) -> Response:
        """Captura a tela depois da confirmação do usuário (D-006)."""
        if not payload.confirm:
            return JSONResponse(
                status_code=400,
                content={
                    "error": "confirmation_required",
                    "message": "Confirme a captura antes do pedido.",
                },
            )
        if not current_settings.capture_enabled:
            return JSONResponse(
                status_code=403,
                content={
                    "error": "capture_disabled",
                    "message": "A captura de tela está desligada nas configurações.",
                },
            )

        client_key = request.client.host if request.client else "local"
        now = time.monotonic()
        previous = last_capture.get(client_key)
        if previous is not None and now - previous < CAPTURE_INTERVAL_SECONDS:
            return JSONResponse(
                status_code=429,
                content={
                    "error": "capture_too_frequent",
                    "message": "Aguarde 2 segundos entre duas capturas.",
                },
            )
        last_capture[client_key] = now

        try:
            image = screen_capture.capture_monitor(payload.monitor)
        except InvalidMonitorError as exc:
            return JSONResponse(
                status_code=400,
                content={"error": "invalid_monitor", "message": str(exc)},
            )
        except ScreenshotError as exc:
            return JSONResponse(
                status_code=503,
                content={"error": "capture_failed", "message": str(exc)},
            )

        image = _shrink_png(image, MAX_IMAGE_BYTES)
        width, height = _png_size(image)
        content: dict[str, Any] = {
            "image": base64.b64encode(image).decode("ascii"),
            "width": width,
            "height": height,
            "format": "png",
        }
        return JSONResponse(
            content=content,
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/api/vision/elements")
    def identify_elements(payload: ElementsRequest) -> dict[str, Any]:
        """Identifica textos e molduras de uma imagem (item 10)."""
        image_bytes = _decode_image(payload.image, payload.image_mime)
        html_elements = [item.model_dump() for item in payload.html_elements]
        try:
            detection = element_detector.detect(image_bytes, html_elements)
        except ElementDetectionError as exc:
            raise HTTPException(
                status_code=422, detail=f"imagem_invalida: {exc}"
            ) from exc
        except OCRProcessingError as exc:
            return JSONResponse(
                status_code=503,
                content={"error": "elements_unavailable", "message": str(exc)},
            )
        found = [
            {
                "kind": item.kind,
                "text": item.text,
                "x": item.x,
                "y": item.y,
                "width": item.width,
                "height": item.height,
                "confidence": item.confidence,
            }
            for item in detection.elements
        ]
        return {
            "width": detection.width,
            "height": detection.height,
            "count": len(found),
            "elements": found,
        }

    @router.get("/api/llm/status")
    def llm_status(session_id: str | None = None) -> dict[str, Any]:
        """Provedor e modelo de IA ativos na sessão (ou o padrão do servidor)."""
        resolver = getattr(conversation_manager, "llm_status", None)
        if callable(resolver):
            return resolver(session_id)
        provider = current_settings.default_provider
        model = current_settings.model_chain(provider)
        return {
            "provider": provider,
            "model": model[0] if model else "",
            "source": "default",
        }

    @router.get("/api/voice/wake-word")
    def wake_word_status() -> dict[str, Any]:
        """Estado da Wake Word sem iniciar captura (D-021)."""
        detector = wake_word_provider()
        return {
            "available": detector is not None,
            "listening": bool(getattr(detector, "is_listening", False)),
            "phrase": current_settings.wake_word_phrase,
        }

    @router.post("/api/voice/wake-word")
    def wake_word_toggle(payload: WakeWordRequest) -> dict[str, Any]:
        """Ativa/desativa a escuta da Wake Word em tempo de execução (D-021)."""
        detector = wake_word_provider()
        if detector is None:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "wake_word_unavailable",
                    "message": "A Wake Word não está configurada neste servidor.",
                },
            )
        try:
            if payload.enabled:
                detector.start_listening()
            else:
                detector.stop_listening()
        except Exception as exc:  # noqa: BLE001 - voz é opcional
            logger.warning("Falha ao alternar a wake word (%s).", type(exc).__name__)
            return JSONResponse(
                status_code=503,
                content={
                    "error": "wake_word_unavailable",
                    "message": "Não foi possível alternar a Wake Word.",
                },
            )
        return {"enabled": bool(payload.enabled)}

    @router.delete("/api/test/sessions")
    def clear_all_sessions() -> dict[str, str]:
        """Limpa todas as sessões (apenas para testes, fora de produção) (N7)."""
        if current_settings.environment is not Environment.DEV:
            raise HTTPException(status_code=404, detail="Rota não encontrada.")
        conversation_manager.session_manager.clear_all_sessions()
        return {"status": "cleared"}

    @router.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> dict[str, str]:
        """Deleta uma sessão específica."""
        try:
            conversation_manager.session_manager.delete_session(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "deleted"}

    return router


def _decode_document(encoded: str) -> bytes:
    """Decodifica o documento em base64 e aplica o limite de tamanho."""
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=422, detail="O documento não é base64 válido."
        ) from exc
    if len(data) > MAX_DOCUMENT_BYTES:
        raise HTTPException(
            status_code=413,
            detail="O documento passa do limite de 5 MiB.",
        )
    return data


def _decode_image(encoded: str, mime_type: str | None) -> bytes:
    """Valida o tipo e decodifica a imagem em base64 (D-007).

    Raises:
        HTTPException: 422 para tipo inválido ou base64 inválido, 413 acima
            do limite de bytes.
    """
    if mime_type not in ALLOWED_IMAGE_MIME:
        raise HTTPException(
            status_code=422,
            detail="O tipo de imagem deve ser image/png, image/jpeg ou image/webp.",
        )
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=422, detail="A imagem não é base64 válido."
        ) from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail="A imagem passa do limite de 5 MiB.",
        )
    return data


def _png_size(data: bytes) -> tuple[int, int]:
    """Lê a largura e a altura do cabeçalho IHDR do PNG."""
    if len(data) < 24 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return 0, 0
    return (
        int.from_bytes(data[16:20], "big"),
        int.from_bytes(data[20:24], "big"),
    )


def _shrink_png(data: bytes, max_bytes: int) -> bytes:
    """Reduz o PNG até ficar abaixo do limite (D-006).

    Raises:
        ScreenshotError: Quando o Pillow não está instalado.
    """
    if len(data) <= max_bytes:
        return data
    try:
        from PIL import Image  # type: ignore
    except ImportError as exc:
        raise ScreenshotError(
            "O pacote Pillow não está instalado para reduzir a imagem."
        ) from exc

    import io

    image = Image.open(io.BytesIO(data))
    image.load()
    for _ in range(12):
        if len(data) <= max_bytes:
            break
        width, height = image.size
        image = image.resize((max(1, width // 2), max(1, height // 2)))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        data = buffer.getvalue()
    return data
