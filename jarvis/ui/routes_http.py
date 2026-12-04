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
from jarvis.core.config import Settings, get_settings
from jarvis.integrations.ai_client import AIClientError, VisionUnsupportedError
from jarvis.ui.schemas import (
    CaptureRequest,
    ChatRequest,
    SessionCreateRequest,
    SpeakRequest,
)
from jarvis.ui.serializers import serialize_message, serialize_session
from jarvis.vision.screenshot import ScreenCapture, ScreenshotError
from jarvis.voice.tts import TextToSpeech, TTSError

STATIC_DIR = Path(__file__).with_name("static")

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
) -> APIRouter:
    router = APIRouter()
    current_settings = settings or get_settings()
    screen_capture = capture or ScreenCapture()
    last_capture: dict[str, float] = {}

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

        try:
            if image_bytes is not None:
                result = conversation_manager.chat_with_image(
                    payload.session_id,
                    payload.message,
                    image_bytes,
                    payload.image_mime or "image/png",
                    request_id=payload.request_id,
                )
            else:
                result = conversation_manager.chat(
                    payload.session_id,
                    payload.message,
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
        # AIClientError herda de RuntimeError: precisa vir ANTES do except
        # genérico, senão toda falha de provedor viraria 500 (A-002).
        except AIClientError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Provedor de IA indisponível: {exc}",
            ) from exc
        except RuntimeError as exc:
            # Captura erros de dependências faltando (ex: sentence-transformers)
            raise HTTPException(
                status_code=500,
                detail=f"Erro de configuração: {exc}",
            ) from exc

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
        except ScreenshotError as exc:
            return JSONResponse(
                status_code=503,
                content={"error": "capture_failed", "message": str(exc)},
            )

        image = _shrink_png(image, MAX_IMAGE_BYTES)
        width, height = _png_size(image)
        return JSONResponse(
            content={
                "image": base64.b64encode(image).decode("ascii"),
                "width": width,
                "height": height,
                "format": "png",
            },
            headers={"Cache-Control": "no-store"},
        )

    @router.delete("/api/test/sessions")
    def clear_all_sessions() -> dict[str, str]:
        """Limpa todas as sessões (apenas para testes)."""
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
