from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from threading import Lock, RLock
from typing import Any

from jarvis.brain.model_router import ModelRouter
from jarvis.brain.prompt_builder import PromptBuilder
from jarvis.brain.session_manager import ChatMessage, ChatSession, SessionManager
from jarvis.core.config import get_settings
from jarvis.core.logger import get_logger
from jarvis.core.retry import retry_with_backoff
from jarvis.integrations.ai_client import NonRetryableError
from jarvis.integrations.ai_client import AIClient
from jarvis.integrations.gemini_client import GeminiClient, GeminiError
from jarvis.integrations.nvidia_client import NvidiaClient, NvidiaError
from jarvis.integrations.ollama_client import OllamaClient, OllamaError
from jarvis.integrations.ollama_client import OmnirouteClient, OmnirouteError
from jarvis.memory import MemoryManager
from jarvis.memory.memory_manager import PROFILE_KEY

logger = get_logger(__name__)
MAX_CONTEXT_MESSAGES = 20
MAX_COMPLETED_REQUESTS = 1000


class IdempotencyConflictError(RuntimeError):
    """Indica que uma chave de envio já pertence a outra mensagem."""

@dataclass(slots=True)
class ConversationManager:
    session_manager: SessionManager = field(default_factory=SessionManager)
    settings: object = field(default_factory=get_settings)
    memory_manager: MemoryManager = field(default_factory=MemoryManager)
    model_router: ModelRouter = field(init=False)
    omniroute_client: OmnirouteClient = field(init=False)
    gemini_client: GeminiClient = field(init=False)
    nvidia_client: NvidiaClient = field(init=False)
    ollama_client: OllamaClient = field(init=False)
    prompt_builder: PromptBuilder = field(default_factory=PromptBuilder)
    _session_locks: dict[str, RLock] = field(default_factory=dict, init=False, repr=False)
    _locks_guard: Lock = field(default_factory=Lock, init=False, repr=False)
    _completed_requests: dict[tuple[str, str], tuple[str, dict[str, str]]] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _completed_requests_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _provider_clients: dict[str, AIClient] = field(
        default_factory=dict, init=False, repr=False
    )
    _provider_errors: dict[str, type[Exception]] = field(
        default_factory=dict, init=False, repr=False
    )

    def __post_init__(self) -> None:
        self.model_router = ModelRouter(
            provider=self.settings.default_provider,
            primary_model=self.settings.gemini_model,
            fallback_model=self.settings.gemini_model,
            nvidia_model=self.settings.nvidia_model,
            omniroute_model=self.settings.omniroute_model,
        )
        self.gemini_client = GeminiClient(
            api_key=self.settings.gemini_api_key,
            model=self.settings.gemini_model,
        )
        self.nvidia_client = NvidiaClient(
            api_key=self.settings.nvidia_api_key,
            base_url=self.settings.nvidia_base_url,
            model=self.settings.nvidia_model,
        )
        self.omniroute_client = OmnirouteClient(
            base_url=self.settings.omniroute_base_url,
            api_key=self.settings.omniroute_api_key,
        )
        self.ollama_client = OllamaClient(
            base_url=self.settings.ollama_base_url,
            model=self.settings.ollama_model,
        )
        self.memory_manager = MemoryManager(session_manager=self.session_manager)

        # Registrar provedores e suas excecoes especificas
        self._provider_clients = {
            "gemini": self.gemini_client,
            "nvidia": self.nvidia_client,
            "omniroute": self.omniroute_client,
            "ollama": self.ollama_client,
        }
        self._provider_errors = {
            "gemini": GeminiError,
            "nvidia": NvidiaError,
            "omniroute": OmnirouteError,
            "ollama": OllamaError,
        }

        # Definir ordem de fallback: primario primeiro, depois alternativas
        provider_order = [self.settings.default_provider]
        for p in ("gemini", "nvidia", "omniroute", "ollama"):
            if p not in provider_order:
                provider_order.append(p)
        self.model_router.set_providers(provider_order)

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

    def _get_session_lock(self, session_id: str) -> RLock:
        with self._locks_guard:
            return self._session_locks.setdefault(session_id, RLock())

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
        client = self._provider_clients.get(provider)
        if client is None:
            raise ValueError(f"Provedor desconhecido: {provider}")

        # Verificar disponibilidade antes de tentar
        if not client.is_available():
            exc_type = self._provider_errors.get(provider, RuntimeError)
            raise exc_type(f"Provedor {provider} nao esta disponível (sem configuracao)")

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
            return client.generate(model=model, **kwargs)

        return _generate_with_retry()

    def _try_all_providers(
        self,
        prompt: str,
        system_prompt: str,
        start_provider: str | None = None,
    ) -> tuple[str, str]:
        """Tenta gerar resposta iterando sobre provedores disponiveis.

        Usa is_available() para pular provedores nao configurados e
        faz fallback automatico para o proximo na ordem definida.

        Returns:
            Tupla (resposta, nome_do_provedor_usado).

        Raises:
            RuntimeError: Se todos os provedores falharem.
        """
        provider_order = self.model_router._provider_order or [
            self.settings.default_provider,
            "gemini",
            "nvidia",
            "omniroute",
        ]

        # Se start_provider foi especificado, comecar por ele
        if start_provider and start_provider in provider_order:
            idx = provider_order.index(start_provider)
            ordered = provider_order[idx:] + provider_order[:idx]
        else:
            ordered = provider_order

        last_error: Exception | None = None
        for provider in ordered:
            model = self.model_router.resolve_model(provider)
            try:
                response = self._generate_with_provider(
                    provider, model, prompt, system_prompt
                )
                return response, provider
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Provedor %s falhou: %s", provider, exc
                )
                continue

        # Se chegou aqui, todos falharam
        error_msg = "Todos os provedores de IA estao indisponíveis"
        if last_error:
            error_msg += f" (ultimo erro: {last_error})"
        logger.exception(error_msg)
        raise RuntimeError(error_msg)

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
            session = self.session_manager.get_session(session_key)
            request_key = (session_key, request_id) if request_id else None
            cached_request = None
            if request_key is not None:
                with self._completed_requests_lock:
                    cached_request = self._completed_requests.get(request_key)
            if cached_request is not None:
                previous_message, previous_result = cached_request
                if previous_message != message:
                    raise IdempotencyConflictError(
                        "O identificador do envio já foi usado com outra mensagem."
                    )
                return dict(previous_result)

            history = [
                f"{item.role}: {item.content}"
                for item in session.messages[-(MAX_CONTEXT_MESSAGES - 1) :]
            ]
            # Recuperar memórias relevantes da memória de longo prazo
            relevant_memories = self.memory_manager.semantic_search(
                query=message, n_results=5, session_id=session_key
            )
            if relevant_memories:
                history.append(
                    "memórias relevantes: " + " | ".join(relevant_memories)
                )
            prompt = self.prompt_builder.build_prompt(message, history)
            system_prompt = self.prompt_builder.build_system_prompt()

            provider = self.settings.default_provider
            model = self.model_router.resolve_model(provider)

            try:
                response, used_provider = self._try_all_providers(
                    prompt, system_prompt, start_provider=provider
                )
                model = self.model_router.resolve_model(used_provider)
            except RuntimeError as exc:
                logger.exception("Falha ao gerar resposta: %s", exc)
                raise

            if session.title == "Nova conversa" and not session.messages:
                session.title = message.strip().splitlines()[0][:60]
            self.add_message(session_id, "user", message)
            self.add_message(session_id, "assistant", response)
            # Indexar no vetor; o histórico já está no SQLite (A-006)
            try:
                self.memory_manager.index_message(session_key, "user", message)
                self.memory_manager.index_message(session_key, "assistant", response)
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning(
                    "Falha ao indexar interação na memória: %s", exc
                )
            # Extrair e armazenar informações de perfil quando apropriado (JARVIS-A-012)
            try:
                self._extract_and_save_profile(message, session_key)
            except Exception as exc:  # pylint: disable=broad-except
                logger.debug(
                    "Falha ao extrair perfil da mensagem: %s", exc
                )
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

    def _extract_and_save_profile(self, message: str, session_key: str) -> None:
        """Extrai informações de perfil (nome, preferências) da mensagem do usuário.

        Usa padrões simples para detectar declarações de nome e preferências,
        salvando-as no perfil de longo prazo único (``PROFILE_KEY``). O perfil
        pertence ao usuário, não à sessão: gravar por ``session_id`` fazia uma
        sessão nova perder o nome e desfazia a consolidação da reconciliação.

        Args:
            message: Mensagem do usuário
            session_key: Identificador da sessão (apenas para log)
        """
        import re

        message_lower = message.lower().strip()
        profile_updates: dict[str, list[str]] = {}

        # Detectar declaração de nome: "meu nome é X", "me chamo X", "sou o/a X"
        name_patterns = [
            r"meu nome é\s+([a-zA-ZÀ-ÿ\s]+)",
            r"me chamo\s+([a-zA-ZÀ-ÿ\s]+)",
            r"sou o\s+([a-zA-ZÀ-ÿ\s]+)",
            r"sou a\s+([a-zA-ZÀ-ÿ\s]+)",
        ]
        for pattern in name_patterns:
            match = re.search(pattern, message_lower)
            if match:
                nome = match.group(1).strip().title()
                if len(nome) > 1:
                    profile_updates.setdefault("nome", []).append(nome)
                break

        # Detectar preferências: "gosto de X", "prefiro X"
        pref_patterns = [
            r"gosto de\s+([a-zA-ZÀ-ÿ\s]+)",
            r"prefiro\s+([a-zA-ZÀ-ÿ\s]+)",
            r"gosto muito de\s+([a-zA-ZÀ-ÿ\s]+)",
        ]
        for pattern in pref_patterns:
            match = re.search(pattern, message_lower)
            if match:
                pref = match.group(1).strip()
                if len(pref) > 2:
                    profile_updates.setdefault("preferencias", []).append(pref)
                break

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
