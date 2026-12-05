"""API local do JARVIS: wiring de middlewares, routers e lifespan.

A superfície pública continua sendo ``create_app`` e ``app`` (resolvido sob
demanda, PEP 562). Regras de negócio ficam em ``routes_http``/``routes_ws``;
validação em ``schemas``; serialização em ``serializers``; segurança em
``middlewares``; análise pura de áudio em ``voice_analysis``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.core.bootstrap import bootstrap
from jarvis.core.config import Settings
from jarvis.memory.memory_manager import warm_up_embeddings
from jarvis.ui.middlewares import (
    LOCAL_DEV_ORIGIN_REGEX,
    MAX_REQUEST_BODY_BYTES,
    LoopbackClientMiddleware,
    RequestBodyLimitMiddleware,
    security_headers,
)
from jarvis.ui.routes_http import STATIC_DIR, build_http_router
from jarvis.ui.routes_ws import build_ws_router
from jarvis.vision.screenshot import ScreenCapture
from jarvis.voice.stt import SpeechToText
from jarvis.voice.tts import TextToSpeech

__all__ = ["create_app", "app", "MAX_REQUEST_BODY_BYTES"]


def _load_project_tts() -> TextToSpeech | None:
    """Carrega o Piper dos modelos do projeto. Devolve ``None`` se faltar."""
    project_root = Path(__file__).resolve().parent.parent.parent
    models_dir = project_root / "data" / "voice" / "models"
    onnx_path = models_dir / "pt_BR-jeff-medium.onnx"
    config_path = models_dir / "pt_BR-jeff-medium.onnx.json"

    if not onnx_path.exists() or not config_path.exists():
        print(f"Modelos TTS não encontrados em: {models_dir}")
        return None

    try:
        tts = TextToSpeech(model_path=str(onnx_path), config_path=str(config_path))
        tts.load_model()
    except Exception as exc:  # noqa: BLE001 - TTS é opcional
        print(f"Não foi possível carregar TTS automático: {exc}")
        return None

    print("TTS automático carregado dos modelos do projeto")
    return tts


def create_app(
    manager: ConversationManager | None = None,
    tts: TextToSpeech | None = None,
    load_tts: bool = True,
    stt: SpeechToText | None = None,
    settings: Settings | None = None,
    capture: ScreenCapture | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        nonlocal tts
        bootstrap()

        # O import de ``sentence_transformers`` leva cerca de 25 s nesta máquina
        # e a carga do modelo mais 4 s. Rodar em segundo plano tira essa espera
        # do primeiro delta de ``/ws/chat`` e deixa o servidor aceitar conexões.
        Thread(
            target=warm_up_embeddings,
            name="jarvis-embedding-warmup",
            daemon=True,
        ).start()

        if tts is None and load_tts:
            tts = _load_project_tts()

        try:
            yield
        finally:
            executor.shutdown(wait=False)

    app = FastAPI(title="Jarvis", version="0.1.0", lifespan=lifespan)
    # CORS por último na pilha (primeiro add_middleware = mais interno), para
    # que o guard de loopback continue sendo a primeira barreira. O preflight
    # chega de um browser local, então passa pelo guard e é respondido aqui.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=LOCAL_DEV_ORIGIN_REGEX,
        allow_methods=["*"],
        allow_headers=["*"],
        max_age=600,
    )
    app.add_middleware(
        RequestBodyLimitMiddleware, max_body_bytes=MAX_REQUEST_BODY_BYTES
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "::1"],
    )
    app.add_middleware(LoopbackClientMiddleware)
    app.middleware("http")(security_headers)

    conversation_manager = manager or ConversationManager()
    # Thread pool for running synchronous chat() in WebSocket
    executor = ThreadPoolExecutor(max_workers=4)

    # O STT carrega o modelo na primeira fala. A construção é barata.
    speech_to_text = stt or SpeechToText()

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(
        build_http_router(
            conversation_manager,
            lambda: tts,
            settings=settings,
            capture=capture,
        )
    )
    app.include_router(
        build_ws_router(conversation_manager, executor, speech_to_text, lambda: tts)
    )
    return app


def __getattr__(name: str) -> Any:
    """Cria o app de produção sob demanda (PEP 562).

    Importar este módulo não deve abrir ``data/jarvis.db``: os testes importam
    ``create_app`` e constroem o app hermético. ``from jarvis.ui.api import app``
    e ``uvicorn jarvis.ui.api:app`` continuam funcionando.
    """
    if name == "app":
        application = create_app()
        globals()["app"] = application
        return application
    raise AttributeError(f"módulo {__name__!r} não tem atributo {name!r}")
