"""Fábrica de provedores de IA (B-004).

O cérebro conversa apenas com a abstração ``AIClient`` e com este registro.
Nenhum cliente concreto é importado por ``jarvis.brain.conversation_manager``:
adicionar ou trocar um provedor é só registrar uma fábrica aqui.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from jarvis.integrations.ai_client import AIClient, AIClientError
from jarvis.integrations.gemini_client import GeminiClient, GeminiError
from jarvis.integrations.nvidia_client import NvidiaClient, NvidiaError
from jarvis.integrations.ollama_client import (
    OllamaClient,
    OllamaError,
    OmnirouteClient,
    OmnirouteError,
)


class UnknownProviderError(ValueError):
    """Indica que o provedor pedido não está registrado na fábrica."""


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """Metadados de um provedor: como criar, qual erro lançar e qual modelo usa."""

    name: str
    factory: Callable[[], AIClient]
    error_type: type[Exception] = AIClientError
    model: str | None = None


class ProviderRegistry:
    """Registro de provedores sob a interface ``AIClient``."""

    def __init__(self) -> None:
        self._specs: dict[str, ProviderSpec] = {}
        self._instances: dict[str, AIClient] = {}

    def register(
        self,
        name: str,
        factory: Callable[[], AIClient],
        *,
        error_type: type[Exception] = AIClientError,
        model: str | None = None,
    ) -> ProviderSpec:
        """Registra um provedor. Re-registrar substitui a fábrica e o cache."""
        spec = ProviderSpec(
            name=name, factory=factory, error_type=error_type, model=model
        )
        self._specs[name] = spec
        self._instances.pop(name, None)
        return spec

    def is_registered(self, name: str) -> bool:
        return name in self._specs

    def names(self) -> list[str]:
        return list(self._specs)

    def spec(self, name: str) -> ProviderSpec:
        try:
            return self._specs[name]
        except KeyError as exc:
            raise UnknownProviderError(f"Provedor desconhecido: {name}") from exc

    def error_type(self, name: str) -> type[Exception]:
        """Erro específico do provedor (``AIClientError`` quando não declarado)."""
        spec = self._specs.get(name)
        return spec.error_type if spec is not None else AIClientError

    def model(self, name: str) -> str | None:
        spec = self._specs.get(name)
        return spec.model if spec is not None else None

    def create(self, name: str) -> AIClient:
        """Cria (uma vez) e devolve o cliente do provedor."""
        instance = self._instances.get(name)
        if instance is None:
            instance = self.spec(name).factory()
            self._instances[name] = instance
        return instance

    def __contains__(self, name: object) -> bool:
        return name in self._specs

    def __len__(self) -> int:
        return len(self._specs)


def build_default_registry(settings: object) -> ProviderRegistry:
    """Registra os provedores conhecidos a partir das configurações do processo."""
    registry = ProviderRegistry()
    registry.register(
        "gemini",
        lambda: GeminiClient(
            api_key=settings.gemini_api_key, model=settings.gemini_model
        ),
        error_type=GeminiError,
        model=settings.gemini_model,
    )
    registry.register(
        "nvidia",
        lambda: NvidiaClient(
            api_key=settings.nvidia_api_key,
            base_url=settings.nvidia_base_url,
            model=settings.nvidia_model,
        ),
        error_type=NvidiaError,
        model=settings.nvidia_model,
    )
    registry.register(
        "omniroute",
        lambda: OmnirouteClient(
            base_url=settings.omniroute_base_url,
            api_key=settings.omniroute_api_key,
            model=settings.omniroute_model,
        ),
        error_type=OmnirouteError,
        model=settings.omniroute_model,
    )
    registry.register(
        "ollama",
        lambda: OllamaClient(
            base_url=settings.ollama_base_url, model=settings.ollama_model
        ),
        error_type=OllamaError,
        model=settings.ollama_model,
    )
    return registry
