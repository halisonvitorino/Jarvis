"""Registro de provedores de IA (B-004).

O cérebro conversa apenas com a abstração ``AIClient`` e com este registro.
Nenhum cliente concreto é importado por ``jarvis.brain.conversation_manager``:
adicionar ou trocar um provedor é só registrá-lo aqui.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from jarvis.integrations.ai_client import AIClient, AIClientError
from jarvis.integrations.gemini_client import GeminiClient, GeminiError
from jarvis.integrations.nvidia_client import NvidiaClient, NvidiaError
from jarvis.integrations.openai_client import OpenAIError, OpenAIClient
from jarvis.integrations.ollama_client import (
    OllamaClient,
    OllamaError,
    OmnirouteClient,
    OmnirouteError,
)


class UnknownProviderError(ValueError):
    """Indica que o provedor pedido não está registrado."""


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """Cliente de um provedor e os metadados que o cérebro precisa."""

    client: AIClient
    error_type: type[Exception] = AIClientError
    model: str | None = None


class ProviderRegistry:
    """Registro de provedores sob a interface ``AIClient``."""

    def __init__(self) -> None:
        self._specs: dict[str, ProviderSpec] = {}

    def register(
        self,
        name: str,
        client: AIClient,
        *,
        error_type: type[Exception] = AIClientError,
        model: str | None = None,
    ) -> None:
        """Registra (ou substitui) o cliente de um provedor."""
        self._specs[name] = ProviderSpec(
            client=client, error_type=error_type, model=model
        )

    def names(self) -> list[str]:
        return list(self._specs)

    def spec(self, name: str) -> ProviderSpec:
        try:
            return self._specs[name]
        except KeyError as exc:
            raise UnknownProviderError(f"Provedor desconhecido: {name}") from exc


def build_default_registry(settings: Any) -> ProviderRegistry:
    """Registra os provedores conhecidos a partir das configurações recebidas.

    Nenhum cliente lê configuração global: o timeout e as credenciais vêm do
    ``Settings`` injetado (B-03/C-01).
    """
    timeout = float(getattr(settings, "request_timeout_seconds", 60.0))
    registry = ProviderRegistry()
    registry.register(
        "gemini",
        GeminiClient(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            timeout=timeout,
        ),
        error_type=GeminiError,
        model=settings.gemini_model,
    )
    registry.register(
        "nvidia",
        NvidiaClient(
            api_key=settings.nvidia_api_key,
            base_url=settings.nvidia_base_url,
            model=settings.nvidia_model,
            timeout=timeout,
            vision_model=getattr(settings, "nvidia_vision_model", ""),
        ),
        error_type=NvidiaError,
        model=settings.nvidia_model,
    )
    registry.register(
        "omniroute",
        OmnirouteClient(
            base_url=settings.omniroute_base_url,
            api_key=settings.omniroute_api_key,
            model=settings.omniroute_model,
            timeout=timeout,
        ),
        error_type=OmnirouteError,
        model=settings.omniroute_model,
    )
    registry.register(
        "openai",
        OpenAIClient(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            timeout=timeout,
        ),
        error_type=OpenAIError,
        model=settings.openai_model,
    )
    registry.register(
        "ollama",
        OllamaClient(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            timeout=timeout,
        ),
        error_type=OllamaError,
        model=settings.ollama_model,
    )
    return registry
