"""API local do JARVIS: wiring de middlewares, routers e lifespan.

A superfície pública continua sendo ``create_app`` e ``app`` (resolvido sob
demanda, PEP 562). Regras de negócio ficam em ``routes_http``/``routes_ws``;
validação em ``schemas``; serialização em ``serializers``; segurança em
``middlewares``; análise pura de áudio em ``voice_analysis``.

Uma configuração, um container (C-01): o ``Settings`` resolvido aqui é o mesmo
usado pelo banco, memória, provedores e cérebro.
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
from jarvis.core.config import Settings, load_settings
from jarvis.core.container import build_container
from jarvis.core.logger import get_logger
from jarvis.memory.memory_manager import warm_up_embeddings
from jarvis.ui.middlewares import (
    LOCAL_DEV_ORIGIN_REGEX,
    MAX_REQUEST_BODY_BYTES,
    LoopbackClientMiddleware,
    RequestBodyLimitMiddleware,
    security_headers,
)
from jarvis.ui.routes_automation import build_automation_router
from jarvis.ui.routes_http import STATIC_DIR, build_http_router
from jarvis.ui.routes_ws import build_ws_router
from jarvis.vision.screenshot import ScreenCapture
from jarvis.voice.filler import FillerBank
from jarvis.voice.stt import SpeechToText
from jarvis.voice.tts import TextToSpeech

__all__ = ["create_app", "app", "MAX_REQUEST_BODY_BYTES"]

logger = get_logger(__name__)


def _load_project_tts() -> TextToSpeech | None:
    """Carrega o Piper dos modelos do projeto. Devolve ``None`` se faltar."""
    project_root = Path(__file__).resolve().parent.parent.parent
    models_dir = project_root / "data" / "voice" / "models"
    onnx_path = models_dir / "pt_BR-jeff-medium.onnx"
    config_path = models_dir / "pt_BR-jeff-medium.onnx.json"

    if not onnx_path.exists() or not config_path.exists():
        logger.info("Modelos TTS não encontrados em %s", models_dir)
        return None

    try:
        tts = TextToSpeech(model_path=str(onnx_path), config_path=str(config_path))
        tts.load_model()
    except Exception as exc:  # noqa: BLE001 - TTS é opcional
        logger.warning("Não foi possível carregar TTS automático (%s).", type(exc).__name__)
        return None

    logger.info("TTS automático carregado dos modelos do projeto")
    return tts


def _create_wake_word(settings: Settings, stt: Any | None = None) -> Any | None:
    """Cria o detector de Wake Word no ciclo de vida do app (D-021/D-02).

    O detector é sempre criado para o botão da interface poder ligar e desligar
    a escuta. Ele só começa escutando quando ``JARVIS_WAKE_WORD_ENABLED=true``.
    Sem áudio disponível, o detector fica parado e o app continua por texto.
    """
    try:
        from jarvis.voice.wake_word import WakeWordDetector

        detector = WakeWordDetector(
            wake_words=[settings.wake_word_phrase],
            stt=stt,
            debug=settings.wake_word_debug,
            required_hits=settings.wake_word_hits,
        )
        detector.set_callback(lambda phrase: logger.info("Wake word detectada: %s", phrase))
        if settings.wake_word_enabled:
            detector.start_listening()
    except Exception as exc:  # noqa: BLE001 - voz é opcional
        logger.warning("Wake word indisponível (%s).", type(exc).__name__)
        return None

    logger.info(
        "Wake word %s para a palavra '%s'",
        "ativa" if settings.wake_word_enabled else "pronta",
        settings.wake_word_phrase,
    )
    return detector


def _warm_up_stt(stt: Any) -> None:
    """Carrega o modelo de fala em segundo plano. Falha não derruba o app."""
    load_model = getattr(stt, "load_model", None)
    if not callable(load_model):
        return
    try:
        load_model()
        logger.info("STT pré-carregado em segundo plano")
    except Exception as exc:  # noqa: BLE001 - voz é opcional
        logger.warning("Não foi possível pré-carregar o STT (%s).", type(exc).__name__)


def _warm_up_vad(engine: Any) -> None:
    """Carrega o Silero VAD fora do primeiro turno (Fase 3)."""
    try:
        engine.ensure_loaded()
        logger.info("VAD Silero pré-carregado")
    except Exception as exc:  # noqa: BLE001 - cai no endpoint do cliente
        logger.warning(
            "VAD Silero indisponível (%s); mantendo fim por silêncio do cliente.",
            type(exc).__name__,
        )


def _warm_up_memory(memory_manager: Any, model_name: str) -> None:
    """Carrega o modelo de embeddings e sincroniza o índice fora do turno."""
    if not warm_up_embeddings(model_name):
        return
    sync = getattr(memory_manager, "sync_embedding_index", None)
    if sync is None:
        return
    try:
        sync()
    except Exception as exc:  # noqa: BLE001 - warm-up não derruba o app
        logger.warning(
            "Sincronização do índice vetorial falhou (%s).", type(exc).__name__
        )


def create_app(
    manager: ConversationManager | Any | None = None,
    tts: TextToSpeech | None = None,
    load_tts: bool = True,
    stt: SpeechToText | None = None,
    settings: Settings | None = None,
    capture: ScreenCapture | None = None,
    voice_fillers: Any | None = None,
    vad_engine: Any | None = None,
) -> FastAPI:
    """Cria a aplicação FastAPI.

    ``settings`` explícito tem prioridade. Sem ele, a configuração do
    ``ConversationManager`` injetado é reaproveitada (testes e apps de teste) e,
    por último, ``load_settings()`` é chamado uma única vez.
    """
    resolved: Settings = (
        settings or getattr(manager, "settings", None) or load_settings()
    )

    if manager is None:
        container = build_container(resolved)
        manager = container.conversation_manager

    # Pools separados: chat/streaming não competem com STT/TTS (Q-03).
    chat_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="jarvis-chat")
    voice_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="jarvis-voice")

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        nonlocal tts
        bootstrap(resolved)

        # O import de ``sentence_transformers`` leva cerca de 25 s nesta máquina
        # e a carga do modelo mais 4 s. Rodar em segundo plano tira essa espera
        # do primeiro delta de ``/ws/chat`` e deixa o servidor aceitar conexões.
        Thread(
            target=_warm_up_memory,
            args=(getattr(manager, "memory_manager", None), resolved.embedding_model),
            name="jarvis-embedding-warmup",
            daemon=True,
        ).start()

        if tts is None and load_tts:
            tts = _load_project_tts()

        # Testes usam ``load_tts=False`` como modo hermético; a voz só é
        # pré-carregada quando o app sobe com voz habilitada.
        if resolved.stt_warmup and (load_tts or stt is not None):
            Thread(
                target=_warm_up_stt,
                args=(speech_to_text,),
                name="jarvis-stt-warmup",
                daemon=True,
            ).start()

        # Fase 3: modelo Silero carrega em segundo plano quando a flag está
        # ligada, para a primeira fala não pagar a carga.
        engine = getattr(application.state, "vad_engine", None)
        if (
            engine is not None
            and hasattr(engine, "ensure_loaded")
            and (load_tts or stt is not None)
        ):
            Thread(
                target=_warm_up_vad,
                args=(engine,),
                name="jarvis-vad-warmup",
                daemon=True,
            ).start()

        # Frases de espera fixas: pré-sintetizadas em memória na subida.
        bank = voice_fillers
        if (
            bank is None
            and resolved.voice_filler_enabled
            and tts is not None
            and load_tts
        ):
            bank = FillerBank()
            Thread(
                target=bank.prime,
                args=(tts,),
                name="jarvis-voice-fillers",
                daemon=True,
            ).start()
        application.state.voice_fillers = bank

        detector = _create_wake_word(resolved, speech_to_text)
        application.state.wake_word = detector

        try:
            yield
        finally:
            if detector is not None:
                detector.stop_listening()
            # Encerramento coordenado: nenhum worker fica pendente (Q-03).
            chat_executor.shutdown(wait=True, cancel_futures=True)
            voice_executor.shutdown(wait=True, cancel_futures=True)

    app = FastAPI(title="Jarvis", version="0.1.0", lifespan=lifespan)
    # Frases de espera injetadas já valem antes do lifespan (testes).
    app.state.voice_fillers = voice_fillers
    # Fase 3: motor do Silero VAD só existe com JARVIS_VOICE_VAD=true.
    if vad_engine is None and resolved.voice_vad:
        from jarvis.voice.vad import SileroOnnxEngine

        vad_engine = SileroOnnxEngine()
    app.state.vad_engine = vad_engine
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

    # O STT carrega o modelo na primeira fala. A construção é barata.
    speech_to_text = stt or SpeechToText(
        model_size=resolved.stt_model_size,
        language=resolved.stt_language or None,
        timeout_seconds=resolved.stt_timeout_seconds,
        beam_size=resolved.stt_beam_size,
        cpu_threads=resolved.stt_cpu_threads,
    )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(
        build_http_router(
            manager,
            lambda: tts,
            settings=resolved,
            capture=capture,
            get_wake_word=lambda: getattr(app.state, "wake_word", None),
        )
    )
    app.include_router(build_automation_router(resolved))
    app.include_router(
        build_ws_router(
            manager,
            chat_executor,
            speech_to_text,
            lambda: tts,
            voice_executor=voice_executor,
            get_wake_word=lambda: getattr(app.state, "wake_word", None),
            wake_min_rms=resolved.wake_word_rms,
            wake_debug=resolved.wake_word_debug,
            voice_latency_log=resolved.voice_latency_log,
            tts_streaming=resolved.tts_streaming,
            get_voice_fillers=lambda: getattr(app.state, "voice_fillers", None),
            voice_filler_delay_ms=resolved.voice_filler_delay_ms,
            vad_engine=vad_engine if resolved.voice_vad else None,
            voice_vad_threshold=resolved.voice_vad_threshold,
            voice_vad_silence_ms=resolved.voice_vad_silence_ms,
            voice_vad_min_speech_ms=resolved.voice_vad_min_speech_ms,
            voice_vad_debug=resolved.voice_vad_debug,
        )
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
