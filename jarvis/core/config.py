"""Configuração do JARVIS carregada de variáveis de ambiente e do arquivo .env."""
from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from jarvis.core.errors import ConfigurationError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Environment(StrEnum):
    DEV = "dev"
    PROD = "prod"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


# Provedores suportados e o campo que guarda a chave de API de cada um.
_PROVIDER_API_KEY_FIELDS = {
    "gemini": "gemini_api_key",
    "nvidia": "nvidia_api_key",
    "omniroute": "omniroute_api_key",
}


class Settings(BaseSettings):
    """Configurações tipadas. Caminhos relativos são resolvidos a partir da raiz do projeto."""

    model_config = SettingsConfigDict(
        env_prefix="JARVIS_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_default=True,
    )

    app_name: str = "JARVIS"
    environment: Environment = Environment.DEV

    log_level: LogLevel = LogLevel.INFO
    log_dir: Path = Path("logs")
    log_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    log_backup_count: int = Field(default=5, ge=0)

    data_dir: Path = Path("data")
    database_path: Path = Path("data/jarvis.db")

    # Omniroute Configuration
    omniroute_base_url: str = Field(default="http://127.0.0.1:20128/v1")
    omniroute_api_key: str = Field(default="")

    # Gemini Configuration
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-pro-latest")

    # NVIDIA NIM Configuration
    nvidia_base_url: str = Field(default="https://integrate.api.nvidia.com/v1")
    nvidia_api_key: str = Field(default="")
    nvidia_model: str = Field(default="nvidia/nemotron-3-ultra-550b-a55b")

    default_provider: str = Field(default="gemini")

    # Omniroute model (alternativo)
    omniroute_model: str = Field(default="omniroute/default")

    # Ollama Configuration (modelo local)
    ollama_base_url: str = Field(default="http://127.0.0.1:11434")
    ollama_model: str = Field(default="llama3.2")

    # Voz (STT) e visão: usados pelas rotas de áudio e captura.
    stt_model_size: str = Field(default="base")
    stt_language: str = Field(default="pt")
    stt_timeout_seconds: float = Field(default=30.0, gt=0)
    tts_max_characters: int = Field(default=2000, gt=0)
    capture_enabled: bool = Field(default=True)

    @model_validator(mode="after")
    def _validate_provider_credentials(self) -> "Settings":
        """Normaliza ``default_provider`` e exige a chave do provedor escolhido.

        Precisa ser um validador de modelo: só depois de todos os campos
        preenchidos é possível correlacionar ``default_provider`` com a chave.
        """
        provider = self.default_provider.strip().lower()
        field_name = _PROVIDER_API_KEY_FIELDS.get(provider)
        if field_name is None:
            raise ValueError(
                f"default_provider='{self.default_provider}' inválido. "
                f"Use: {', '.join(sorted(_PROVIDER_API_KEY_FIELDS))}."
            )
        if not getattr(self, field_name).strip():
            raise ValueError(
                f"JARVIS_{field_name.upper()} é obrigatória quando "
                f"default_provider='{provider}'. Configure no arquivo .env."
            )
        self.default_provider = provider
        return self

    def ensure_directories(self) -> None:
        """Cria os diretórios necessários para o funcionamento do JARVIS."""
        for directory in (self.log_dir, self.data_dir, self.database_path.parent):
            directory.mkdir(parents=True, exist_ok=True)


def load_settings(**overrides: object) -> Settings:
    """Cria um Settings novo, convertendo erros de validação em ConfigurationError."""
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        raise ConfigurationError(f"Configuração inválida:\n{exc}") from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Settings compartilhado do processo. Use get_settings.cache_clear() para recarregar."""
    return load_settings()