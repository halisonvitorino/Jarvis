from __future__ import annotations

from dataclasses import dataclass, field

from jarvis.core.config import parse_model_chain


@dataclass(slots=True)
class ModelRouter:
    provider: str
    primary_model: str
    nvidia_model: str
    omniroute_model: str
    # Modelos por provedor, em ordem de preferência: o cérebro registra os
    # modelos do registro (B-004), então um provedor novo não exige alterar o
    # roteador.
    _models: dict[str, list[str]] = field(default_factory=dict, init=False, repr=False)
    _provider_order: list[str] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        self.register_model("gemini", self.primary_model)
        self.register_model("nvidia", self.nvidia_model)
        self.register_model("omniroute", self.omniroute_model)

    @property
    def providers(self) -> list[str]:
        """Ordem atual de fallback (cópia; use ``set_providers`` para alterar)."""
        return list(self._provider_order)

    def set_providers(self, providers: list[str]) -> None:
        """Define a ordem de prioridade dos provedores para fallback."""
        self._provider_order = list(providers)

    def register_model(self, provider: str, model: str | list[str] | None) -> None:
        """Associa um provedor à sua lista de modelos, em ordem de fallback.

        ``model`` aceita texto separado por vírgulas (``"modelo1,modelo2"``),
        como no ``.env``, ou uma lista já pronta.
        """
        models = parse_model_chain(model) if model else []
        if provider and models:
            self._models[provider] = models

    def resolve_models(self, provider: str | None = None) -> list[str]:
        """Lista ordenada de modelos do provedor (cópia)."""
        key = provider or self.provider
        models = self._models.get(key) or parse_model_chain(self.primary_model)
        return list(models)

    def resolve_model(self, provider: str | None = None) -> str:
        """Primeiro modelo do provedor especificado ou o primário."""
        models = self.resolve_models(provider)
        return models[0] if models else self.primary_model

    def resolve_fallback(self, failed_provider: str) -> str | None:
        """Resolve o próximo provedor disponível na ordem de fallback."""
        try:
            return self._provider_order[
                self._provider_order.index(failed_provider) + 1
            ]
        except (ValueError, IndexError):
            return None
