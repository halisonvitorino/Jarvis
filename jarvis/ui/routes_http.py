"""Rotas HTTP da API local."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from jarvis.brain.conversation_manager import (
    ConversationManager,
    IdempotencyConflictError,
)
from jarvis.brain.session_manager import SessionLimitError
from jarvis.integrations.ai_client import AIClientError
from jarvis.ui.schemas import ChatRequest, SessionCreateRequest
from jarvis.ui.serializers import (
    clean_text_for_tts,
    serialize_message,
    serialize_session,
)
from jarvis.voice.tts import TextToSpeech, TTSError

STATIC_DIR = Path(__file__).with_name("static")


def build_http_router(
    conversation_manager: ConversationManager,
    get_tts: Callable[[], TextToSpeech | None],
) -> APIRouter:
    router = APIRouter()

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
        try:
            result = conversation_manager.chat(
                payload.session_id,
                payload.message,
                request_id=payload.request_id,
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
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

        spoken = False
        if payload.speak:
            tts = get_tts()
            if tts is not None:
                try:
                    tts.synthesize_and_play(
                        clean_text_for_tts(result.get("response", ""))
                    )
                    spoken = True
                except TTSError as exc:
                    print(f"Erro TTS: {exc}")
                    spoken = False
            else:
                print("TTS não disponível - resposta será apenas texto")

        return {
            "session_id": result["session_id"],
            "title": result["title"],
            "response": result["response"],
            "model": result["model"],
            "spoken": spoken,
        }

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
