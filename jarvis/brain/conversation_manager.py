"""Cérebro conversacional do JARVIS.

O ``ConversationManager`` conhece apenas a abstração ``AIClient`` e a fábrica
``ProviderRegistry`` (B-004): nenhum cliente concreto é importado aqui.
"""

from __future__ import annotations

from collections.abc import Iterator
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
from jarvis.integrations.ai_client import AIClient, NonRetryableError
from jarvis.integrations.provider_registry import (
    ProviderRegistry,
    build_default_registry,
)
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
    registry: ProviderRegistry | None = None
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
    _provider_clients: dict[str, AIClient] = field(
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
        self.registry = self.registry or build_default_registry(self.settings)
        self.memory_manager = MemoryManager(session_manager=self.session_manager)

        # O roteador aprende os modelos da fábrica: um provedor novo registrado
        # aqui já resolve modelo sem alterar o cérebro (B-004).
        for name in self.registry.names():
            model = self.registry.model(name)
            if model:
                self.model_router.register_model(name, model)

        provider_order = [self.settings.default_provider]
        for name in self.registry.names():
            if name not in provider_order:
                provider_order.append(name)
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

    # ------------------------------------------------------------------
    # Provedores (fábrica + fallback)
    # ------------------------------------------------------------------
    def _client_for(self, provider: str) -> AIClient:
        """Devolve o cliente do provedor, criando-o pela fábrica na 1ª vez."""
        client = self._provider_clients.get(provider)
        if client is not None:
            return client
        if self.registry is None or not self.registry.is_registered(provider):
            raise ValueError(f"Provedor desconhecido: {provider}")
        client = self.registry.create(provider)
        self._provider_clients[provider] = client
        return client

    def _provider_sequence(self, start_provider: str | None = None) -> list[str]:
        """Ordem de tentativa, começando pelo provedor pedido (se houver)."""
        fallback = [self.settings.default_provider]
        if self.registry is not None:
            fallback.extend(self.registry.names())
        provider_order = self.model_router.providers or fallback
        ordered = list(dict.fromkeys(provider_order))
        if start_provider and start_provider in ordered:
            index = ordered.index(start_provider)
            return ordered[index:] + ordered[:index]
        return ordered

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
        client = self._client_for(provider)

        # Verificar disponibilidade antes de tentar
        if not client.is_available():
            exc_type = self.registry.error_type(provider) if self.registry else RuntimeError
            raise exc_type(
                f"Provedor {provider} nao esta disponível (sem configuracao)"
            )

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

    def _generate_stream_with_provider(
        self,
        provider: str,
        model: str,
        prompt: str,
        system_prompt: str,
    ) -> Iterator[str]:
        """Transmite a resposta do provedor em deltas (C-006).

        Provedores sem SSE caem no ``generate_stream`` padrão de ``AIClient``,
        que entrega a resposta inteira em um delta. Sem retry: repetir um
        stream já iniciado duplicaria texto no cliente.
        """
        client = self._client_for(provider)
        if not client.is_available():
            exc_type = self.registry.error_type(provider) if self.registry else RuntimeError
            raise exc_type(
                f"Provedor {provider} nao esta disponível (sem configuracao)"
            )

        yield from client.generate_stream(
            prompt=prompt,
            system_prompt=system_prompt,
            model=model,
            temperature=0.7,
            top_p=0.95,
            max_tokens=2048,
        )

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
        last_error: Exception | None = None
        for provider in self._provider_sequence(start_provider):
            model = self.model_router.resolve_model(provider)
            try:
                response = self._generate_with_provider(
                    provider, model, prompt, system_prompt
                )
                return response, provider
            except Exception as exc:
                last_error = exc
                logger.warning("Provedor %s falhou: %s", provider, exc)
                continue

        # Se chegou aqui, todos falharam
        error_msg = "Todos os provedores de IA estao indisponíveis"
        if last_error:
            error_msg += f" (ultimo erro: {last_error})"
        logger.exception(error_msg)
        raise RuntimeError(error_msg)

    # ------------------------------------------------------------------
    # Turno: prompt, geração e persistência
    # ------------------------------------------------------------------
    def _build_prompt(self, session_key: str, message: str) -> tuple[str, str]:
        """Monta (prompt, system_prompt) com histórico e memórias relevantes."""
        session = self.session_manager.get_session(session_key)
        history = [
            f"{item.role}: {item.content}"
            for item in session.messages[-(MAX_CONTEXT_MESSAGES - 1) :]
        ]
        relevant_memories = self.memory_manager.semantic_search(
            query=message, n_results=5, session_id=session_key
        )
        if relevant_memories:
            history.append("memórias relevantes: " + " | ".join(relevant_memories))
        prompt = self.prompt_builder.build_prompt(message, history)
        system_prompt = self.prompt_builder.build_system_prompt()
        return prompt, system_prompt

    def _finalize_turn(
        self,
        session_id: str,
        session_key: str,
        message: str,
        response: str,
        used_provider: str,
        request_key: tuple[str, str] | None,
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

        result = {
            "session_id": session_id,
            "title": session.title,
            "response": response,
            "model": self.model_router.resolve_model(used_provider),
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

            prompt, system_prompt = self._build_prompt(session_key, message)
            provider = self.settings.default_provider

            try:
                response, used_provider = self._try_all_providers(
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
            )

    def chat_stream(
        self,
        session_id: str,
        message: str,
        request_id: str | None = None,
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

            prompt, system_prompt = self._build_prompt(session_key, message)
            start_provider = self.settings.default_provider

            parts: list[str] = []
            used_provider = start_provider
            completed = False
            last_error: Exception | None = None

            for provider in self._provider_sequence(start_provider):
                model = self.model_router.resolve_model(provider)
                yielded = False
                try:
                    for delta in self._generate_stream_with_provider(
                        provider, model, prompt, system_prompt
                    ):
                        if not delta:
                            continue
                        yielded = True
                        parts.append(delta)
                        yield {"type": "delta", "text": delta}
                except Exception as exc:  # noqa: BLE001 - fallback por provedor
                    last_error = exc
                    logger.warning(
                        "Provedor %s falhou no streaming: %s", provider, exc
                    )
                    if yielded:
                        # Deltas já entregues ao cliente: repetir duplicaria.
                        raise RuntimeError(
                            f"Falha ao transmitir a resposta de {provider}: {exc}"
                        ) from exc
                    parts.clear()
                    continue

                if parts:
                    used_provider = provider
                    completed = True
                    break
                parts.clear()
                last_error = last_error or RuntimeError(
                    f"Provedor {provider} não retornou texto"
                )

            if not completed:
                error_msg = "Todos os provedores de IA estao indisponíveis"
                if last_error:
                    error_msg += f" (ultimo erro: {last_error})"
                logger.error(error_msg)
                raise RuntimeError(error_msg)

            result = self._finalize_turn(
                session_id,
                session_key,
                message,
                "".join(parts),
                used_provider,
                request_key,
            )
            yield {"type": "done", "result": result}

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
