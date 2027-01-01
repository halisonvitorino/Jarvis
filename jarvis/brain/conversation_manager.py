"""Cérebro conversacional do JARVIS.

O ``ConversationManager`` conhece apenas a abstração ``AIClient`` e o registro
``ProviderRegistry`` (B-004): nenhum cliente concreto é importado aqui.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, field
from threading import Lock, RLock
from typing import Any

from jarvis.brain.model_router import ModelRouter
from jarvis.brain.prompt_builder import PromptBuilder
from jarvis.brain.realtime import datetime_reply, is_datetime_question, now_context
from jarvis.brain.session_manager import ChatMessage, ChatSession, SessionManager
from jarvis.core.config import get_settings
from jarvis.core.logger import get_logger
from jarvis.core.retry import retry_with_backoff
from jarvis.integrations.ai_client import (
    AllProvidersUnavailableError,
    NonRetryableError,
    UnsupportedModalityError,
    VisionUnsupportedError,
)
from jarvis.integrations.provider_registry import (
    ProviderRegistry,
    ProviderSpec,
    build_default_registry,
)
from jarvis.integrations.page_reader import PageReader
from jarvis.integrations.external_context import (
    detect_external_request,
    disabled_reply,
    failure_line,
    format_calendar_events,
    format_github_issues,
    format_github_pulls,
    not_configured_reply,
)
from jarvis.integrations.external_http import ExternalIntegrationError
from jarvis.integrations.github_client import GitHubClient
from jarvis.integrations.google_calendar import GoogleCalendarClient
from jarvis.integrations.web_search import (
    WebSearch,
    extract_search_query,
    format_web_context,
    needs_web_search,
)
from jarvis.integrations.web_research import (
    WebResearch,
    extract_save_topic,
    extract_urls,
    format_research_context,
    is_compare_request,
    is_save_discovery_command,
    needs_deep_research,
)
from jarvis.memory import MemoryManager
from jarvis.memory.knowledge_base import (
    extract_knowledge_command,
    is_knowledge_refresh_command,
)
from jarvis.memory.memory_manager import PROFILE_KEY

logger = get_logger(__name__)
MAX_CONTEXT_MESSAGES = 20
MAX_COMPLETED_REQUESTS = 1000
#: Teto de locks por sessão mantidos em memória (Q-03).
MAX_SESSION_LOCKS = 512
#: Rótulo do provedor usado quando a resposta veio de um comando de automação.
AUTOMATION_PROVIDER = "automation"
#: Rótulo do provedor usado em respostas locais (hora/data).
LOCAL_PROVIDER = "local"
LOCAL_MODEL = "relogio"
#: Rótulo do provedor usado em respostas de descoberta salva (Fase 6).
WEB_PROVIDER = "web"
#: Rótulo do provedor usado em respostas da base de conhecimento.
KNOWLEDGE_PROVIDER = "knowledge"
KNOWLEDGE_MODEL = "conhecimento"
#: Rótulo do provedor usado em respostas fixas de integrações externas (Fase 7).
EXTERNAL_PROVIDER = "external"

# Palavras que encerram a frase declarada. Sem esta lista, a captura antiga
# gravava a frase inteira: "meu nome é João e sou dev" virava
# "João E Sou Desenvolvedor" no perfil.
PROFILE_STOPWORDS = frozenset({"mas", "porque", "quando", "que", "tambem", "também"})
# Verbos que iniciam uma frase nova depois de "e": "gosto de café e moro em X".
PROFILE_VERBS = frozenset(
    {"sou", "moro", "trabalho", "gosto", "prefiro", "estou", "tenho", "quero"}
)
# Em um nome, "e" e "eu" sempre encerram a captura: "João e sou dev".
PROFILE_NAME_STOPWORDS = PROFILE_STOPWORDS | {"e", "eu"} | PROFILE_VERBS
MAX_NAME_WORDS = 3
MAX_PREFERENCE_WORDS = 6
_NEGATED_PREFERENCE = re.compile(
    r"\b(?:eu\s+)?n[ãa]o\s+(gosto|prefiro)\s+(?:muito\s+)?(?:de\s+)?([^\n.!?,;:]+)",
    re.IGNORECASE,
)
_NAME_DECLARATION = re.compile(
    r"\b(?:meu nome é|meu nome e|me chamo|sou o|sou a)\s+([^\n.!?,;:]+)",
    re.IGNORECASE,
)
_PREFERENCE_DECLARATION = re.compile(
    r"\b(?:eu\s+)?(?:gosto muito de|gosto de|prefiro)\s+([^\n.!?,;:]+)",
    re.IGNORECASE,
)


def _take_words(
    text: str,
    limit: int,
    stopwords: frozenset[str],
    *,
    stop_e_before_verb: bool,
) -> str:
    """Devolve até ``limit`` palavras e para na primeira palavra de corte."""
    words = re.findall(r"[A-Za-zÀ-ÿ]+", text)
    kept: list[str] = []
    for index, word in enumerate(words):
        lowered = word.lower()
        if lowered in stopwords:
            break
        if stop_e_before_verb and lowered == "e":
            next_word = words[index + 1].lower() if index + 1 < len(words) else ""
            if not next_word or next_word in PROFILE_VERBS:
                break
        kept.append(word)
        if len(kept) == limit:
            break
    return " ".join(kept)


def _extract_name(message: str) -> str | None:
    """Devolve o nome declarado na mensagem, ou ``None``."""
    match = _NAME_DECLARATION.search(message)
    if match is None:
        return None
    nome = _take_words(
        match.group(1),
        MAX_NAME_WORDS,
        PROFILE_NAME_STOPWORDS,
        stop_e_before_verb=False,
    ).title()
    return nome if len(nome) > 1 else None


def _extract_preference(message: str) -> str | None:
    """Devolve a preferência declarada na mensagem, ou ``None``.

    Guarda também a preferência negada ("não gosto de X", "não prefiro X")
    com o termo de negação para o modelo saber o que o usuário evita.
    """
    negated = _NEGATED_PREFERENCE.search(message)
    if negated is not None:
        verb = negated.group(1).lower()
        words = _take_words(
            negated.group(2),
            MAX_PREFERENCE_WORDS,
            PROFILE_STOPWORDS,
            stop_e_before_verb=True,
        )
        if len(words) <= 2:
            return None
        if verb == "gosto":
            return f"não gosto de {words}"
        return f"não prefiro {words}"
    match = _PREFERENCE_DECLARATION.search(message)
    if match is None:
        return None
    preferencia = _take_words(
        match.group(1),
        MAX_PREFERENCE_WORDS,
        PROFILE_STOPWORDS,
        stop_e_before_verb=True,
    )
    return preferencia if len(preferencia) > 2 else None


class IdempotencyConflictError(RuntimeError):
    """Indica que uma chave de envio já pertence a outra mensagem."""


@dataclass(slots=True)
class ConversationManager:
    session_manager: SessionManager | None = None
    settings: object = field(default_factory=get_settings)
    memory_manager: MemoryManager | None = None
    registry: ProviderRegistry | None = None
    #: Interpretador de comandos de automação (Fase 5). Opcional: sem ele o
    #: chat só conversa.
    command_handler: Any | None = None
    #: Busca na web (Fase 6). Opcional: os testes injetam um dublê.
    web_search: Any | None = None
    #: Pesquisa aprofundada (Fase 6). Opcional: os testes injetam um dublê.
    web_research: Any | None = None
    #: Clientes de integrações externas (Fase 7). Opcionais nos testes.
    github_client: Any | None = None
    google_calendar_client: Any | None = None
    model_router: ModelRouter = field(init=False)
    prompt_builder: PromptBuilder = field(default_factory=PromptBuilder)
    _session_locks: dict[str, RLock] = field(default_factory=dict, init=False, repr=False)
    _locks_guard: Lock = field(default_factory=Lock, init=False, repr=False)
    _completed_requests: dict[tuple[str, str], tuple[str, dict[str, str]]] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _completed_requests_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    #: Último provedor/modelo usado em cada sessão (para a interface).
    _session_llm: dict[str, dict[str, str]] = field(
        default_factory=dict, init=False, repr=False
    )
    _session_llm_lock: Lock = field(default_factory=Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        """Monta o cérebro a partir do ``Settings`` recebido (C-01).

        Dependências injetadas são preservadas; as ausentes são criadas com os
        caminhos e timeouts desta configuração, nunca com valores globais.
        """
        settings = self.settings
        if self.session_manager is None:
            self.session_manager = SessionManager(database_path=settings.database_path)

        self.model_router = ModelRouter(
            provider=settings.default_provider,
            primary_model=settings.gemini_model,
            nvidia_model=settings.nvidia_model,
            omniroute_model=settings.omniroute_model,
        )
        registry = self.registry or build_default_registry(settings)
        self.registry = registry

        if self.memory_manager is None:
            self.memory_manager = MemoryManager(
                storage_dir=str(settings.memory_dir),
                chroma_db_path=str(settings.chroma_path),
                session_manager=self.session_manager,
                min_relevance=settings.memory_min_relevance,
                timeout=settings.memory_search_timeout_seconds,
                embedding_model=settings.embedding_model,
            )

        # O roteador aprende os modelos do registro: um provedor novo já resolve
        # modelo sem alterar o cérebro (B-004).
        for name in registry.names():
            self.model_router.register_model(name, registry.spec(name).model)

        # B-03: a ordem vem de ``Settings.provider_order``; provedores do
        # registro que não estão ali entram no fim.
        order = [item for item in settings.provider_order if item in registry.names()]
        for name in registry.names():
            if name not in order:
                order.append(name)
        self.model_router.set_providers(order)

        if self.web_search is None and getattr(settings, "web_search_enabled", True):
            self.web_search = WebSearch(
                base_url=settings.web_search_base_url,
                timeout=settings.web_search_timeout_seconds,
                max_results=settings.web_search_max_results,
            )

        if (
            self.web_research is None
            and getattr(settings, "web_research_enabled", False)
            and self.web_search is not None
        ):
            page_reader = None
            if getattr(settings, "web_read_enabled", False):
                page_reader = PageReader(
                    timeout=settings.web_read_timeout_seconds,
                    max_bytes=settings.web_read_max_bytes,
                    max_chars=settings.web_read_max_chars,
                )
            self.web_research = WebResearch(
                web_search=self.web_search,
                page_reader=page_reader,
                max_queries=settings.web_research_max_queries,
                max_pages=settings.web_research_max_pages,
                max_total_chars=settings.web_max_total_chars,
                max_chars_per_page=settings.web_read_max_chars,
            )

        if self.github_client is None and getattr(settings, "github_enabled", False):
            self.github_client = GitHubClient(settings)
        if self.google_calendar_client is None and getattr(
            settings, "google_calendar_enabled", False
        ):
            self.google_calendar_client = GoogleCalendarClient(settings)

    def create_session(self, title: str = "Nova conversa") -> ChatSession:
        return self.session_manager.create_session(title)

    def add_message(self, session_id: str, role: str, content: str) -> ChatMessage:
        session_key = str(session_id)
        self.session_manager.get_session(session_key)
        with self._get_session_lock(session_key):
            return self.session_manager.add_message(session_key, role, content)

    def get_session(self, session_id: str) -> ChatSession:
        session_key = str(session_id)
        self.session_manager.get_session(session_key)
        with self._get_session_lock(session_key):
            return deepcopy(self.session_manager.get_session(session_key))

    def list_sessions(self) -> list[ChatSession]:
        sessions = [self.get_session(session.id) for session in self.session_manager.list_sessions()]
        return sorted(sessions, key=lambda session: session.updated_at, reverse=True)

    def llm_status(self, session_id: str | None = None) -> dict[str, Any]:
        """Devolve o provedor e o modelo ativos para a sessão pedida.

        Depois de um turno, usa o provedor/modelo que respondeu naquela sessão.
        Antes do primeiro turno, usa o primeiro provedor disponível na ordem
        configurada, com o primeiro modelo da cadeia.
        """
        if session_id:
            with self._session_llm_lock:
                stored = self._session_llm.get(str(session_id))
            if stored is not None:
                return {**stored, "source": "session"}
        provider = self._default_active_provider()
        models = self.model_router.resolve_models(provider)
        return {
            "provider": provider,
            "model": models[0] if models else "",
            "source": "default",
        }

    def _default_active_provider(self) -> str:
        """Primeiro provedor disponível na ordem configurada."""
        assert self.registry is not None  # definido em __post_init__
        for name in self.model_router.providers:
            try:
                if self.registry.spec(name).client.is_available():
                    return name
            except Exception:  # noqa: BLE001 - provedor inválido é ignorado
                continue
        return self.model_router.provider

    def _remember_session_llm(
        self, session_key: str, provider: str, model: str
    ) -> None:
        """Guarda o provedor/modelo do último turno da sessão (limitado)."""
        with self._session_llm_lock:
            self._session_llm[session_key] = {"provider": provider, "model": model}
            while len(self._session_llm) > MAX_SESSION_LOCKS:
                oldest = next(iter(self._session_llm))
                del self._session_llm[oldest]

    def _get_session_lock(self, session_id: str) -> RLock:
        """Lock por sessão, com poda dos locks livres quando o mapa cresce (Q-03)."""
        with self._locks_guard:
            lock = self._session_locks.get(session_id)
            if lock is None:
                if len(self._session_locks) >= MAX_SESSION_LOCKS:
                    self._prune_locks()
                lock = RLock()
                self._session_locks[session_id] = lock
            return lock

    def _prune_locks(self) -> None:
        """Remove locks que não estão em uso. Deve rodar com ``_locks_guard``."""
        for key, lock in list(self._session_locks.items()):
            if lock.acquire(blocking=False):
                try:
                    self._session_locks.pop(key, None)
                finally:
                    lock.release()

    # ------------------------------------------------------------------
    # Provedores (registro + fallback)
    # ------------------------------------------------------------------
    def _provider(self, provider: str) -> ProviderSpec:
        """Especificação do provedor, exigindo que esteja disponível."""
        assert self.registry is not None  # definido em __post_init__
        spec = self.registry.spec(provider)
        if not spec.client.is_available():
            raise spec.error_type(
                f"Provedor {provider} nao esta disponível (sem configuracao)"
            )
        return spec

    def _provider_sequence(self, start_provider: str | None = None) -> list[str]:
        """Ordem de tentativa, começando pelo provedor pedido (se houver)."""
        providers = self.model_router.providers
        if start_provider in providers:
            index = providers.index(start_provider)
            return providers[index:] + providers[:index]
        return providers

    def _generate_with_provider(
        self,
        provider: str,
        model: str,
        prompt: str,
        system_prompt: str,
    ) -> str:
        """Gera resposta usando o provedor especificado via abstracao AIClient.

        Args:
            provider: Nome do provedor (gemini, nvidia, omniroute).
            model: Nome do modelo a ser usado.
            prompt: Mensagem do usuario.
            system_prompt: Instrucao do sistema.

        Returns:
            Texto da resposta gerada.

        Raises:
            AIClientError: Se o provedor nao estiver disponível ou falhar.
        """
        spec = self._provider(provider)
        kwargs = {
            "prompt": prompt,
            "system_prompt": system_prompt,
            "temperature": 0.7,
            "top_p": 0.95,
            "max_tokens": 2048,
        }

        @retry_with_backoff(
            max_retries=2,
            base_delay=1.0,
            max_delay=10.0,
            backoff_factor=2.0,
            exceptions=(Exception,),
            non_retryable_exceptions=(NonRetryableError,),
        )
        def _generate_with_retry() -> str:
            return spec.client.generate(model=model, **kwargs)

        return _generate_with_retry()

    def _generate_stream_with_provider(
        self,
        provider: str,
        model: str,
        prompt: str,
        system_prompt: str,
        max_tokens: int = 2048,
    ) -> Iterator[str]:
        """Transmite a resposta do provedor em deltas (C-006).

        Provedores sem SSE caem no ``generate_stream`` padrão de ``AIClient``,
        que entrega a resposta inteira em um delta. Sem retry: repetir um
        stream já iniciado duplicaria texto no cliente.
        """
        spec = self._provider(provider)
        yield from spec.client.generate_stream(
            prompt=prompt,
            system_prompt=system_prompt,
            model=model,
            temperature=0.7,
            top_p=0.95,
            max_tokens=max_tokens,
        )

    def _try_all_providers(
        self,
        prompt: str,
        system_prompt: str,
        start_provider: str | None = None,
    ) -> tuple[str, str, str]:
        """Tenta gerar resposta iterando sobre provedores e seus modelos.

        Usa is_available() para pular provedores nao configurados, tenta os
        modelos de cada provedor na ordem do ``.env`` e faz fallback automatico
        para o proximo provedor na ordem definida.

        Returns:
            Tupla (resposta, nome_do_provedor_usado, modelo_usado).

        Raises:
            RuntimeError: Se todos os provedores falharem.
        """
        last_error: Exception | None = None
        for provider in self._provider_sequence(start_provider):
            for model in self.model_router.resolve_models(provider):
                try:
                    response = self._generate_with_provider(
                        provider, model, prompt, system_prompt
                    )
                    return response, provider, model
                except Exception as exc:
                    last_error = exc
                    logger.warning(
                        "Provedor %s (modelo %s) falhou: %s", provider, model, exc
                    )
                    continue

        # Se chegou aqui, todos falharam. B-05: erro de domínio -> HTTP 503.
        logger.error(
            "Todos os provedores de IA estão indisponíveis (%s).",
            type(last_error).__name__ if last_error is not None else "sem provedor",
        )
        raise AllProvidersUnavailableError(
            "Todos os provedores de IA estão indisponíveis."
        ) from last_error

    # ------------------------------------------------------------------
    # Turno: prompt, geração e persistência
    # ------------------------------------------------------------------
    def _build_prompt(
        self, session_key: str, message: str, *, voice_mode: bool = False
    ) -> tuple[str, str]:
        """Monta (prompt, system_prompt) com histórico, perfil e memórias.

        Falha da memória vetorial não derruba o turno (A-04): o histórico
        recente e o perfil continuam disponíveis, e o log guarda apenas o tipo
        do erro — nunca a consulta (D-04).
        """
        session = self.session_manager.get_session(session_key)
        history = [
            f"{item.role}: {item.content}"
            for item in session.messages[-(MAX_CONTEXT_MESSAGES - 1) :]
        ]
        relevant_memories = self._semantic_memories(message, history)
        if relevant_memories:
            history.append("memórias relevantes: " + " | ".join(relevant_memories))
        web_context, web_compare = self._web_context(message)
        external_context = self._external_context(message)
        prompt = self.prompt_builder.build_prompt(message, history)
        system_prompt = self.prompt_builder.build_system_prompt(
            profile=self._profile_context(),
            now_text=now_context(),
            web_context=web_context,
            voice_mode=voice_mode,
            web_compare=web_compare,
            knowledge=self._knowledge_context(),
            external_context=external_context,
        )
        return prompt, system_prompt

    def _semantic_memories(self, message: str, history: list[str]) -> list[str]:
        """Memórias relevantes de qualquer sessão do usuário (B-01).

        Descarta memórias que já aparecem no histórico recente, para o modelo
        não receber a mesma frase duas vezes, e respeita o limite de resultados
        de ``Settings``.
        """
        limit = int(getattr(self.settings, "memory_max_results", 5))
        try:
            memories = self.memory_manager.semantic_search(
                query=message, n_results=limit, session_id=None
            )
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Busca semântica indisponível (%s); seguindo com histórico recente.",
                type(exc).__name__,
            )
            return []

        recent = "\n".join(history)
        selected: list[str] = []
        for memory in memories:
            text = str(memory).strip()
            if not text or text in recent or text in selected:
                continue
            selected.append(text)
            if len(selected) >= limit:
                break
        return selected

    def _profile_context(self) -> str:
        """Resumo do perfil persistente que entra no prompt do sistema (B-01)."""
        try:
            return self.memory_manager.profile_context()
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("Perfil do usuário indisponível (%s).", type(exc).__name__)
            return ""

    def _knowledge_context(self) -> str:
        """Resumo da base de conhecimento que entra no prompt do sistema."""
        resolver = getattr(self.memory_manager, "knowledge_context", None)
        if not callable(resolver):
            return ""
        try:
            return resolver()
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Base de conhecimento indisponível (%s).", type(exc).__name__
            )
            return ""

    def _finalize_turn(
        self,
        session_id: str,
        session_key: str,
        message: str,
        response: str,
        used_provider: str,
        request_key: tuple[str, str] | None,
        used_model: str | None = None,
    ) -> dict[str, str]:
        """Persiste o turno concluído e devolve o resultado do chat."""
        session = self.session_manager.get_session(session_key)
        if session.title == "Nova conversa" and not session.messages:
            session.title = message.strip().splitlines()[0][:60]
        self.add_message(session_id, "user", message)
        self.add_message(session_id, "assistant", response)
        # Indexar no vetor; o histórico já está no SQLite (A-006)
        try:
            self.memory_manager.index_message(session_key, "user", message)
            self.memory_manager.index_message(session_key, "assistant", response)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning("Falha ao indexar interação na memória: %s", exc)
        # Extrair e armazenar informações de perfil quando apropriado (JARVIS-A-012)
        try:
            self._extract_and_save_profile(message, session_key)
        except Exception as exc:  # pylint: disable=broad-except
            logger.debug("Falha ao extrair perfil da mensagem: %s", exc)

        if used_provider == AUTOMATION_PROVIDER:
            model = AUTOMATION_PROVIDER
        elif used_provider == LOCAL_PROVIDER:
            model = LOCAL_MODEL
        elif used_provider == WEB_PROVIDER:
            model = WEB_PROVIDER
        elif used_provider == KNOWLEDGE_PROVIDER:
            model = KNOWLEDGE_MODEL
        elif used_provider == EXTERNAL_PROVIDER:
            model = EXTERNAL_PROVIDER
        else:
            model = used_model or self.model_router.resolve_model(used_provider)
        self._remember_session_llm(session_key, used_provider, model)
        result = {
            "session_id": session_id,
            "title": session.title,
            "response": response,
            "model": model,
        }
        if request_key is not None:
            with self._completed_requests_lock:
                self._completed_requests[request_key] = (message, dict(result))
                if len(self._completed_requests) > MAX_COMPLETED_REQUESTS:
                    oldest_request = next(iter(self._completed_requests))
                    del self._completed_requests[oldest_request]
        return result

    def _cached_turn(
        self, request_key: tuple[str, str] | None, message: str
    ) -> dict[str, str] | None:
        """Resultado de um ``request_id`` já concluído (idempotência)."""
        if request_key is None:
            return None
        with self._completed_requests_lock:
            cached_request = self._completed_requests.get(request_key)
        if cached_request is None:
            return None
        previous_message, previous_result = cached_request
        if previous_message != message:
            raise IdempotencyConflictError(
                "O identificador do envio já foi usado com outra mensagem."
            )
        return dict(previous_result)

    @staticmethod
    def _local_reply(message: str) -> str | None:
        """Resposta direta para perguntas de hora ou data atuais."""
        if is_datetime_question(message):
            return datetime_reply()
        return None

    def _web_context(self, message: str) -> tuple[str, bool]:
        """Contexto de web para o prompt e indicador de comparação (Fase 6).

        Com a pesquisa aprofundada disponível e um pedido adequado, lê várias
        fontes e numera as citações. Sem ela, usa a busca simples atual. Falha
        de rede ou de página nunca derruba o turno: o modelo segue com o que
        chegou.
        """
        total_chars = int(getattr(self.settings, "web_max_total_chars", 12000))
        compare_enabled = bool(getattr(self.settings, "web_compare_enabled", False))
        if self.web_research is not None and needs_deep_research(message):
            try:
                result = self.web_research.run(message)
                compare = (
                    compare_enabled
                    and is_compare_request(message)
                    and bool(result.sources)
                )
                context = format_research_context(
                    result,
                    compare=compare,
                    consulted_at=now_context(),
                    max_total_chars=total_chars,
                )
                return context, compare
            except Exception as exc:  # noqa: BLE001 - rede é melhor esforço
                logger.warning(
                    "Pesquisa aprofundada falhou (%s); seguindo com a busca simples.",
                    type(exc).__name__,
                )
        if self.web_search is None or not needs_web_search(message):
            return "", False
        query = extract_search_query(message)
        results: list[Any] = []
        try:
            results = list(self.web_search.search(query) or [])
        except Exception as exc:  # noqa: BLE001 - rede é melhor esforço
            logger.warning(
                "Busca na web falhou (%s); seguindo sem resultados.",
                type(exc).__name__,
            )
        return format_web_context(query, results, now_context()), False

    def _discovery_reply(self, session_key: str, message: str) -> str | None:
        """Resposta do comando de salvar a última pesquisa (Fase 6).

        Exige ``JARVIS_WEB_SAVE_ENABLED=true`` e um comando explícito. Sem a
        flag ou sem comando, devolve ``None`` e o turno segue normal.
        """
        if not is_save_discovery_command(message):
            return None
        if not getattr(self.settings, "web_save_enabled", False):
            return "O salvamento de descobertas está desligado. Nada foi gravado."
        save_discovery = getattr(self.memory_manager, "save_discovery", None)
        if not callable(save_discovery):
            return None
        session = self.session_manager.get_session(session_key)
        summary = ""
        last_user = ""
        for item in reversed(session.messages):
            if item.role == "assistant" and not summary:
                summary = str(item.content or "").strip()
            elif item.role == "user" and not last_user:
                last_user = str(item.content or "").strip()
            if summary and last_user:
                break
        if not summary or not (
            needs_web_search(last_user) or needs_deep_research(last_user)
        ):
            return "Não há pesquisa nesta sessão para salvar."
        query = extract_save_topic(message) or last_user or summary[:80]
        sources = extract_urls(summary)
        for url in extract_urls(last_user):
            if url not in sources:
                sources.append(url)
        try:
            save_discovery(query=query, summary=summary, sources=sources)
        except Exception as exc:  # noqa: BLE001 - memória é opcional
            logger.warning(
                "Falha ao salvar a descoberta (%s).", type(exc).__name__
            )
            return "Não foi possível salvar a descoberta."
        return f'Salvei a descoberta sobre "{query}" na memória.'

    def _knowledge_reply(self, session_key: str, message: str) -> str | None:
        """Resposta de comando da base de conhecimento, ou ``None``.

        Reconhece comandos explícitos para guardar projetos, documentos,
        rotinas e conhecimentos e para atualizar a base com as descobertas web
        salvas. Sem a flag ou sem comando, devolve ``None``.
        """
        refresh = is_knowledge_refresh_command(message)
        command = None if refresh else extract_knowledge_command(message)
        if not refresh and command is None:
            return None
        if not getattr(self.settings, "knowledge_enabled", True):
            return "A base de conhecimento está desligada. Nada foi gravado."

        if refresh:
            refresh_fn = getattr(self.memory_manager, "refresh_knowledge_base", None)
            if not callable(refresh_fn):
                return None
            try:
                result = refresh_fn()
            except Exception as exc:  # noqa: BLE001 - memória é opcional
                logger.warning(
                    "Falha ao atualizar a base de conhecimento (%s).",
                    type(exc).__name__,
                )
                return "Não foi possível atualizar a base de conhecimento."
            total = int(result.get("total", 0))
            added = int(result.get("added", 0))
            logger.info(
                "Base de conhecimento atualizada na sessão %s (%d novas)",
                session_key,
                added,
            )
            total_label = "entrada" if total == 1 else "entradas"
            added_label = "nova" if added == 1 else "novas"
            return (
                f"Base de conhecimento atualizada: {total} {total_label} no total, "
                f"{added} {added_label} a partir das descobertas."
            )

        save = getattr(self.memory_manager, "save_knowledge", None)
        if not callable(save):
            return None
        try:
            entry = save(command["kind"], command["title"], command["content"])
        except Exception as exc:  # noqa: BLE001 - memória é opcional
            logger.warning(
                "Falha ao salvar na base de conhecimento (%s).", type(exc).__name__
            )
            return "Não foi possível salvar na base de conhecimento."
        kind = entry.get("kind", command["kind"])
        title = entry.get("title", command["title"])
        logger.info(
            "Comando de conhecimento '%s' processado na sessão %s",
            kind,
            session_key,
        )
        if entry.get("created", True):
            return f'Guardei na base de conhecimento ({kind}): "{title}".'
        return f'Já estava na base de conhecimento ({kind}): "{title}".'

    def _external_enabled(self, provider: str) -> bool:
        """Flag da integração externa no Settings (padrão desligado)."""
        if provider == "github":
            return bool(getattr(self.settings, "github_enabled", False))
        if provider == "google_calendar":
            return bool(getattr(self.settings, "google_calendar_enabled", False))
        return False

    def _external_client(self, provider: str) -> Any | None:
        if provider == "github":
            return self.github_client
        if provider == "google_calendar":
            return self.google_calendar_client
        return None

    @staticmethod
    def _external_configured(client: Any) -> bool:
        status_fn = getattr(client, "status", None)
        if not callable(status_fn):
            return False
        try:
            status = status_fn()
        except Exception as exc:  # noqa: BLE001 - integração é opcional
            logger.warning(
                "Falha ao consultar o estado da integração externa (%s).",
                type(exc).__name__,
            )
            return False
        return bool(isinstance(status, dict) and status.get("configured"))

    def _external_reply(self, message: str) -> str | None:
        """Resposta fixa de integração desligada ou sem credencial (Fase 7)."""
        request = detect_external_request(message)
        if request is None:
            return None
        if not self._external_enabled(request.provider):
            return disabled_reply(request.provider)
        client = self._external_client(request.provider)
        if client is None or not self._external_configured(client):
            return not_configured_reply(request.provider)
        return None

    def _external_context(self, message: str) -> str:
        """Bloco externo para o prompt, ou linha de falha (Fase 7).

        Falha de rede ou da API nunca derruba o turno. O log guarda só o
        provedor e o tipo do erro (D-04).
        """
        request = detect_external_request(message)
        if request is None or not self._external_enabled(request.provider):
            return ""
        client = self._external_client(request.provider)
        if client is None or not self._external_configured(client):
            return ""
        max_chars = int(getattr(self.settings, "external_max_output_chars", 4000))
        consulted_at = now_context()
        try:
            if request.provider == "github":
                if request.kind == "issues":
                    result = client.list_assigned_issues()
                    return format_github_issues(
                        result.items,
                        consulted_at,
                        max_chars,
                        truncated=result.truncated,
                    )
                items = client.list_open_pull_requests(request.owner, request.repo)
                return format_github_pulls(items, consulted_at, max_chars)
            if request.scope == "today":
                result = client.list_today_events()
            else:
                result = client.list_upcoming_events(request.days)
            return format_calendar_events(
                result.items,
                consulted_at,
                max_chars,
                truncated=result.truncated,
            )
        except Exception as exc:  # noqa: BLE001 - integração é opcional
            error_type = (
                exc.code if isinstance(exc, ExternalIntegrationError) else type(exc).__name__
            )
            logger.warning(
                "Falha na integração externa (provedor=%s, erro=%s).",
                request.provider,
                error_type,
            )
            return failure_line(request.provider)

    def _automation_reply(self, session_key: str, message: str) -> str | None:
        """Resposta de um comando de automação, ou ``None`` para o provedor.

        Falha do interpretador nunca derruba o turno: o texto segue para o
        modelo, como antes.
        """
        if self.command_handler is None:
            return None
        try:
            return self.command_handler.handle(session_key, message)
        except Exception as exc:  # noqa: BLE001 - automação é opcional
            logger.warning(
                "Comando de automação falhou (%s); seguindo com o modelo.",
                type(exc).__name__,
            )
            return None

    def chat(
        self,
        session_id: str,
        message: str,
        request_id: str | None = None,
    ) -> dict[str, str]:
        session_key = str(session_id)
        self.get_session(session_key)
        session_lock = self._get_session_lock(session_key)

        with session_lock:
            request_key = (session_key, request_id) if request_id else None
            cached_result = self._cached_turn(request_key, message)
            if cached_result is not None:
                return cached_result

            local_reply = self._local_reply(message)
            if local_reply is not None:
                return self._finalize_turn(
                    session_id,
                    session_key,
                    message,
                    local_reply,
                    LOCAL_PROVIDER,
                    request_key,
                )

            discovery_reply = self._discovery_reply(session_key, message)
            if discovery_reply is not None:
                return self._finalize_turn(
                    session_id,
                    session_key,
                    message,
                    discovery_reply,
                    WEB_PROVIDER,
                    request_key,
                )

            knowledge_reply = self._knowledge_reply(session_key, message)
            if knowledge_reply is not None:
                return self._finalize_turn(
                    session_id,
                    session_key,
                    message,
                    knowledge_reply,
                    KNOWLEDGE_PROVIDER,
                    request_key,
                )

            command_reply = self._automation_reply(session_key, message)
            if command_reply is not None:
                return self._finalize_turn(
                    session_id,
                    session_key,
                    message,
                    command_reply,
                    AUTOMATION_PROVIDER,
                    request_key,
                )

            external_reply = self._external_reply(message)
            if external_reply is not None:
                return self._finalize_turn(
                    session_id,
                    session_key,
                    message,
                    external_reply,
                    EXTERNAL_PROVIDER,
                    request_key,
                )

            prompt, system_prompt = self._build_prompt(session_key, message)
            provider = self.settings.default_provider

            try:
                response, used_provider, used_model = self._try_all_providers(
                    prompt, system_prompt, start_provider=provider
                )
            except RuntimeError as exc:
                logger.exception("Falha ao gerar resposta: %s", exc)
                raise

            return self._finalize_turn(
                session_id,
                session_key,
                message,
                response,
                used_provider,
                request_key,
                used_model=used_model,
            )

    def chat_with_image(
        self,
        session_id: str,
        message: str,
        image_bytes: bytes,
        mime_type: str,
        request_id: str | None = None,
    ) -> dict[str, str]:
        """Executa um turno com texto e imagem (D-007).

        Tenta os provedores na ordem. Provedor sem visão levanta
        ``UnsupportedModalityError`` e o cérebro segue para o próximo.

        O histórico guarda a mensagem com a marca ``[imagem]``. O binário não
        vai para o banco.

        Args:
            session_id: Identificador da sessão.
            message: Texto da pergunta.
            image_bytes: Conteúdo da imagem.
            mime_type: Tipo da imagem.
            request_id: Identificador de envio para idempotência.

        Returns:
            Mesmo dicionário de ``chat()``.

        Raises:
            VisionUnsupportedError: Nenhum provedor aceita imagem.
            RuntimeError: Todos os provedores falharam por outro motivo.
        """
        session_key = str(session_id)
        self.get_session(session_key)
        session_lock = self._get_session_lock(session_key)

        with session_lock:
            request_key = (session_key, request_id) if request_id else None
            cached_result = self._cached_turn(request_key, message)
            if cached_result is not None:
                return cached_result

            prompt, system_prompt = self._build_prompt(session_key, message)
            last_error: Exception | None = None
            only_unsupported = True

            for provider in self._provider_sequence(self.settings.default_provider):
                try:
                    spec = self._provider(provider)
                except Exception as exc:  # noqa: BLE001 - provedor sem chave
                    last_error = exc
                    continue

                for model in self.model_router.resolve_models(provider):
                    try:
                        response = spec.client.generate_with_image(
                            prompt=prompt,
                            image_bytes=image_bytes,
                            mime_type=mime_type,
                            system_prompt=system_prompt,
                            model=model,
                            temperature=0.7,
                            top_p=0.95,
                            max_tokens=2048,
                        )
                    except UnsupportedModalityError as exc:
                        last_error = exc
                        logger.debug("Provedor %s não aceita imagem", provider)
                        # Modalidade não depende do modelo: tenta o próximo provedor.
                        break
                    except Exception as exc:  # noqa: BLE001 - fallback por modelo
                        only_unsupported = False
                        last_error = exc
                        logger.warning(
                            "Provedor %s (modelo %s) falhou com imagem: %s",
                            provider,
                            model,
                            exc,
                        )
                        continue

                    if not response or not response.strip():
                        only_unsupported = False
                        last_error = RuntimeError(
                            f"Provedor {provider} (modelo {model}) não retornou texto"
                        )
                        continue

                    return self._finalize_turn(
                        session_id,
                        session_key,
                        f"{message}\n[imagem]",
                        response,
                        provider,
                        request_key,
                        used_model=model,
                    )

            if only_unsupported:
                raise VisionUnsupportedError(
                    "Nenhum provedor de IA disponível aceita imagem."
                )
            raise AllProvidersUnavailableError(
                "Todos os provedores de IA falharam com a imagem."
            ) from last_error

    def _voice_start_provider(self) -> str:
        """Provedor preferido do turno de voz, com fallback para a ordem normal."""
        configured = (getattr(self.settings, "voice_provider", "") or "").strip().lower()
        if configured and configured in self.model_router.providers:
            return configured
        return self.settings.default_provider

    def chat_stream(
        self,
        session_id: str,
        message: str,
        request_id: str | None = None,
        voice_mode: bool = False,
    ) -> Iterator[dict[str, Any]]:
        """Executa um turno transmitindo a resposta em deltas (C-006).

        Yields:
            ``{"type": "delta", "text": ...}`` por trecho recebido e, ao final,
            ``{"type": "done", "result": {...}}`` com o mesmo dicionário que
            ``chat()`` devolve. Se nenhum provedor responder, levanta
            ``RuntimeError`` sem persistir um turno incompleto.
        """
        session_key = str(session_id)
        self.get_session(session_key)
        session_lock = self._get_session_lock(session_key)

        with session_lock:
            request_key = (session_key, request_id) if request_id else None
            cached_result = self._cached_turn(request_key, message)
            if cached_result is not None:
                yield {"type": "delta", "text": cached_result.get("response", "")}
                yield {"type": "done", "result": cached_result}
                return

            local_reply = self._local_reply(message)
            if local_reply is not None:
                yield {"type": "delta", "text": local_reply}
                yield {
                    "type": "done",
                    "result": self._finalize_turn(
                        session_id,
                        session_key,
                        message,
                        local_reply,
                        LOCAL_PROVIDER,
                        request_key,
                    ),
                }
                return

            discovery_reply = self._discovery_reply(session_key, message)
            if discovery_reply is not None:
                yield {"type": "delta", "text": discovery_reply}
                yield {
                    "type": "done",
                    "result": self._finalize_turn(
                        session_id,
                        session_key,
                        message,
                        discovery_reply,
                        WEB_PROVIDER,
                        request_key,
                    ),
                }
                return

            knowledge_reply = self._knowledge_reply(session_key, message)
            if knowledge_reply is not None:
                yield {"type": "delta", "text": knowledge_reply}
                yield {
                    "type": "done",
                    "result": self._finalize_turn(
                        session_id,
                        session_key,
                        message,
                        knowledge_reply,
                        KNOWLEDGE_PROVIDER,
                        request_key,
                    ),
                }
                return

            command_reply = self._automation_reply(session_key, message)
            if command_reply is not None:
                yield {"type": "delta", "text": command_reply}
                yield {
                    "type": "done",
                    "result": self._finalize_turn(
                        session_id,
                        session_key,
                        message,
                        command_reply,
                        AUTOMATION_PROVIDER,
                        request_key,
                    ),
                }
                return

            external_reply = self._external_reply(message)
            if external_reply is not None:
                yield {"type": "delta", "text": external_reply}
                yield {
                    "type": "done",
                    "result": self._finalize_turn(
                        session_id,
                        session_key,
                        message,
                        external_reply,
                        EXTERNAL_PROVIDER,
                        request_key,
                    ),
                }
                return

            prompt, system_prompt = self._build_prompt(
                session_key, message, voice_mode=voice_mode
            )
            start_provider = (
                self._voice_start_provider()
                if voice_mode
                else self.settings.default_provider
            )
            voice_max_tokens = int(getattr(self.settings, "voice_max_tokens", 2048))

            parts: list[str] = []
            used_provider: str | None = None
            used_model: str | None = None
            last_error: Exception | None = None

            for provider in self._provider_sequence(start_provider):
                for model in self.model_router.resolve_models(provider):
                    try:
                        if voice_mode:
                            stream_iter = self._generate_stream_with_provider(
                                provider,
                                model,
                                prompt,
                                system_prompt,
                                max_tokens=voice_max_tokens,
                            )
                        else:
                            stream_iter = self._generate_stream_with_provider(
                                provider, model, prompt, system_prompt
                            )
                        for delta in stream_iter:
                            if delta:
                                parts.append(delta)
                                yield {"type": "delta", "text": delta}
                    except Exception as exc:  # noqa: BLE001 - fallback por modelo
                        if parts:
                            # Deltas já entregues ao cliente: repetir duplicaria.
                            raise RuntimeError(
                                f"Falha ao transmitir a resposta de {provider}: {exc}"
                            ) from exc
                        last_error = exc
                        logger.warning(
                            "Provedor %s (modelo %s) falhou no streaming: %s",
                            provider,
                            model,
                            exc,
                        )
                        continue

                    if parts:
                        used_provider = provider
                        used_model = model
                        break
                    last_error = last_error or RuntimeError(
                        f"Provedor {provider} (modelo {model}) não retornou texto"
                    )

                if used_provider is not None:
                    break

            if used_provider is None:
                logger.error(
                    "Todos os provedores de IA estão indisponíveis no streaming (%s).",
                    type(last_error).__name__ if last_error is not None else "sem provedor",
                )
                raise AllProvidersUnavailableError(
                    "Todos os provedores de IA estão indisponíveis."
                ) from last_error

            result = self._finalize_turn(
                session_id,
                session_key,
                message,
                "".join(parts),
                used_provider,
                request_key,
                used_model=used_model,
            )
            yield {"type": "done", "result": result}

    def _extract_and_save_profile(self, message: str, session_key: str) -> None:
        """Extrai informações de perfil (nome, preferências) da mensagem do usuário.

        Usa ``_extract_name`` e ``_extract_preference``. A captura para na
        primeira palavra de corte: "meu nome é João e sou dev" grava "João".
        Salva o perfil de longo prazo único (``PROFILE_KEY``). O perfil
        pertence ao usuário, não à sessão: gravar por ``session_id`` fazia uma
        sessão nova perder o nome e desfazia a consolidação da reconciliação.

        Args:
            message: Mensagem do usuário
            session_key: Identificador da sessão (apenas para log)
        """
        profile_updates: dict[str, list[str]] = {}

        nome = _extract_name(message)
        if nome:
            profile_updates["nome"] = [nome]

        preferencia = _extract_preference(message)
        if preferencia:
            profile_updates["preferencias"] = [preferencia]

        if profile_updates:
            try:
                existing = self.memory_manager.get_user_profile(PROFILE_KEY)
                merged: dict[str, Any] = dict(existing)
                for key, values in profile_updates.items():
                    current = merged.get(key, [])
                    if isinstance(current, list):
                        merged[key] = list(dict.fromkeys([*current, *values]))
                    else:
                        merged[key] = values
                self.memory_manager.save_user_profile(PROFILE_KEY, merged)
                logger.debug(
                    "Perfil ('%s') atualizado na sessão %s: %s",
                    PROFILE_KEY,
                    session_key,
                    profile_updates,
                )
            except Exception as exc:
                logger.debug("Falha ao salvar perfil: %s", exc)
