"""Configuração do JARVIS carregada de variáveis de ambiente e do arquivo .env."""
from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, ValidationError, field_validator, model_validator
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


#: Provedores que a aplicação sabe registrar.
KNOWN_PROVIDERS: tuple[str, ...] = ("gemini", "nvidia", "omniroute", "openai", "ollama")

#: Ordem de fallback aplicada quando ``JARVIS_PROVIDER_ORDER`` não é definida.
#: A posição da NVIDIA continua aqui até uma decisão explícita do usuário
#: (pendência registrada no relatório da auditoria corretiva).
DEFAULT_PROVIDER_ORDER: list[str] = ["gemini", "nvidia", "omniroute", "openai", "ollama"]

def parse_model_chain(value: object) -> list[str]:
    """Converte ``"modelo1, modelo2"`` em lista ordenada, sem vazios nem repetidos."""
    if isinstance(value, (list, tuple)):
        items = [str(item).strip() for item in value]
    else:
        items = str(value or "").split(",")
        items = [item.strip() for item in items]
    return list(dict.fromkeys(item for item in items if item))


# Provedores que exigem chave de API e o campo que guarda essa chave.
# ``ollama`` é local e não exige chave.
_PROVIDER_API_KEY_FIELDS = {
    "gemini": "gemini_api_key",
    "nvidia": "nvidia_api_key",
    "omniroute": "omniroute_api_key",
    "openai": "openai_api_key",
}


class Settings(BaseSettings):
    """Configurações tipadas. Caminhos relativos são resolvidos a partir da raiz do projeto."""

    model_config = SettingsConfigDict(
        env_prefix="JARVIS_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_default=True,
        # As listas chegam como texto separado por vírgula. Sem isto, o
        # pydantic-settings tenta JSON antes do validador e a inicialização
        # falha com "Expecting value".
        enable_decoding=False,
    )

    app_name: str = "JARVIS"
    environment: Environment = Environment.DEV

    log_level: LogLevel = LogLevel.INFO
    log_dir: Path = Path("logs")
    log_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    log_backup_count: int = Field(default=5, ge=0)

    data_dir: Path = Path("data")
    database_path: Path = Path("data/jarvis.db")
    #: Diretório persistente do ChromaDB (B-02). Não é versionado.
    chroma_path: Path = Path("data/chroma")
    #: Diretório do perfil de longo prazo e do legado JSON (A-006).
    memory_dir: Path = Path("data/memory")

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
    #: Modelo multimodal da NVIDIA. Vazio desliga a visão nesse provedor.
    nvidia_vision_model: str = Field(default="")

    default_provider: str = Field(default="gemini")

    #: Ordem de fallback configurável (B-03). Provedores omitidos entram no fim.
    provider_order: list[str] = Field(default_factory=lambda: list(DEFAULT_PROVIDER_ORDER))

    # Omniroute model (alternativo)
    omniroute_model: str = Field(default="omniroute/default")

    # OpenAI Configuration
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_api_key: str = Field(default="")
    openai_model: str = Field(default="gpt-4o-mini")

    # Ollama Configuration (modelo local)
    ollama_base_url: str = Field(default="http://127.0.0.1:11434")
    ollama_model: str = Field(default="llama3.2")

    # Rede dos provedores. Vale para cloud e local (B-03).
    request_timeout_seconds: float = Field(default=60.0, gt=0)

    # Memória vetorial (A-04 / B-02).
    memory_search_timeout_seconds: float = Field(default=10.0, gt=0)
    memory_min_relevance: float = Field(default=1.5, ge=0)
    memory_max_results: int = Field(default=5, ge=1, le=20)
    #: Base de conhecimento: comandos no chat para guardar projetos,
    #: documentos, rotinas e conhecimentos. Ligada por padrao.
    knowledge_enabled: bool = Field(default=True)
    #: Modelo de embeddings. O padrão é multilíngue (funciona em português).
    embedding_model: str = Field(
        default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    )

    # Voz (STT) e visão: usados pelas rotas de áudio e captura.
    stt_model_size: str = Field(default="base")
    stt_language: str = Field(default="pt")
    stt_timeout_seconds: float = Field(default=30.0, gt=0)
    #: Pré-carrega o Whisper em segundo plano na subida do servidor.
    stt_warmup: bool = Field(default=True)
    #: Largura de busca do Whisper (maior = mais lento e um pouco mais preciso).
    stt_beam_size: int = Field(default=5, ge=1, le=10)
    #: Threads de CPU do Whisper. 0 usa o padrão da biblioteca.
    stt_cpu_threads: int = Field(default=0, ge=0)
    tts_max_characters: int = Field(default=2000, gt=0)
    capture_enabled: bool = Field(default=True)
    #: Log de latência por turno de voz (Fase 0 do plano de latência).
    voice_latency_log: bool = Field(default=False)
    #: TTS por frases em streaming no WebSocket (Fase 2).
    tts_streaming: bool = Field(default=True)
    #: Modo voz no LLM (Fase 4): teto de tokens e provedor preferido.
    voice_max_tokens: int = Field(default=512, gt=0)
    voice_provider: str = Field(default="")
    #: Frases de espera e cache de frases do sistema (Fase 5).
    voice_filler_enabled: bool = Field(default=True)
    voice_filler_delay_ms: int = Field(default=900, ge=0, le=5000)
    tts_cache: bool = Field(default=True)
    #: Fase 3: endpoint por Silero VAD no servidor. Desligado até validar no
    #: microfone real; sem a flag o navegador encerra por RMS + 800 ms.
    voice_vad: bool = Field(default=False)
    voice_vad_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    voice_vad_silence_ms: int = Field(default=600, ge=600, le=800)
    voice_vad_min_speech_ms: int = Field(default=200, ge=0, le=2000)
    #: Log de diagnóstico do VAD: probabilidade e silêncio acumulado.
    voice_vad_debug: bool = Field(default=False)

    # Busca na web (Fase 6): sem chave de API, usa o HTML do DuckDuckGo.
    web_search_enabled: bool = Field(default=True)
    web_search_base_url: str = Field(default="https://lite.duckduckgo.com/lite/")
    web_search_timeout_seconds: float = Field(default=10.0, gt=0)
    web_search_max_results: int = Field(default=5, ge=1, le=10)
    # Leitura do conteúdo das páginas (Fase 6). Ligada por padrão.
    web_read_enabled: bool = Field(default=True)
    web_read_timeout_seconds: float = Field(default=8.0, gt=0)
    web_read_max_bytes: int = Field(default=1_048_576, ge=1)
    web_read_max_chars: int = Field(default=6000, ge=100)
    # Pesquisa aprofundada, comparação e descobertas (Fase 6). Ligadas por padrão.
    web_research_enabled: bool = Field(default=True)
    web_research_max_queries: int = Field(default=3, ge=1, le=10)
    web_research_max_pages: int = Field(default=3, ge=1, le=10)
    web_max_total_chars: int = Field(default=12000, ge=500)
    web_compare_enabled: bool = Field(default=True)
    web_save_enabled: bool = Field(default=True)

    # Wake Word (D-021). O detector existe sempre; a escuta começa desligada.
    wake_word_enabled: bool = Field(default=False)
    wake_word_phrase: str = Field(default="jarvis")
    #: RMS mínimo da janela para chamar o STT (abaixo disso é silêncio).
    wake_word_rms: float = Field(default=0.01, ge=0.0, le=1.0)
    #: Log de diagnóstico da Wake Word: RMS e transcrição de cada janela.
    wake_word_debug: bool = Field(default=False)
    #: Janelas com a palavra necessárias para ativar (1 = fala única ativa).
    wake_word_hits: int = Field(default=1, ge=1, le=5)

    # Automação (Fase 5). Desligada por padrão.
    automation_enabled: bool = Field(default=False)
    automation_input_enabled: bool = Field(default=False)
    automation_require_confirmation: bool = Field(default=True)
    #: Token local das rotas /api/automation. Vazio = não configurado.
    automation_token: str = Field(default="")
    automation_allowed_dirs: list[Path] = Field(
        default_factory=lambda: [Path("data/automation")]
    )
    automation_allowed_programs: list[str] = Field(
        default_factory=lambda: ["notepad", "calc", "mspaint", "explorer"]
    )
    automation_max_download_bytes: int = Field(default=10 * 1024 * 1024, gt=0)

    # Integrações externas (Fase 7). Somente leitura e desligadas por padrão.
    github_enabled: bool = Field(default=False)
    github_token: str = Field(default="")
    github_api_url: str = Field(default="https://api.github.com")
    google_calendar_enabled: bool = Field(default=False)
    google_client_id: str = Field(default="")
    google_client_secret: str = Field(default="")
    google_refresh_token: str = Field(default="")
    google_calendar_id: str = Field(default="primary")
    external_timeout_seconds: float = Field(default=10.0, gt=0)
    external_max_items: int = Field(default=5, ge=1, le=50)
    external_max_response_bytes: int = Field(default=262144, ge=1)
    external_max_output_chars: int = Field(default=4000, ge=100)

    @field_validator("automation_allowed_dirs", "automation_allowed_programs", mode="before")
    @classmethod
    def _split_automation_list(cls, value: object) -> object:
        """Aceita listas separadas por vírgula em variáveis de ambiente."""
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text.startswith("["):
                return value
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @field_validator("automation_token")
    @classmethod
    def _validate_automation_token(cls, value: str) -> str:
        """Aceita vazio (não configurado) ou token com pelo menos 32 caracteres."""
        token = value.strip()
        if token and len(token) < 32:
            raise ValueError(
                "JARVIS_AUTOMATION_TOKEN precisa ter pelo menos 32 caracteres."
            )
        return token

    @field_validator("provider_order", mode="before")
    @classmethod
    def _split_provider_order(cls, value: object) -> object:
        """Aceita ``JARVIS_PROVIDER_ORDER=gemini,omniroute`` além de JSON."""
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text.startswith("["):
                return value
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _validate_providers(self) -> "Settings":
        """Normaliza provedor padrão e ordem de fallback.

        A exigência de chave vale apenas em ``prod``: em ``dev`` e no CI a
        aplicação inicia sem chaves e cada provedor sem chave é apenas
        ignorado com motivo observável (B-03). Em produção, falta de chave do
        provedor padrão continua sendo erro de configuração (A-001).
        """
        provider = self.default_provider.strip().lower()
        if provider not in KNOWN_PROVIDERS:
            raise ValueError(
                f"default_provider='{self.default_provider}' inválido. "
                f"Use: {', '.join(sorted(KNOWN_PROVIDERS))}."
            )

        field_name = _PROVIDER_API_KEY_FIELDS.get(provider)
        if (
            self.environment is Environment.PROD
            and field_name is not None
            and not getattr(self, field_name).strip()
        ):
            raise ValueError(
                f"JARVIS_{field_name.upper()} é obrigatória quando "
                f"default_provider='{provider}' e environment='prod'. "
                f"Configure no arquivo .env."
            )

        self.default_provider = provider
        self.provider_order = self._normalize_order(provider)
        voice_provider = (self.voice_provider or "").strip().lower()
        if voice_provider and voice_provider not in KNOWN_PROVIDERS:
            raise ValueError(
                f"voice_provider='{self.voice_provider}' inválido. "
                f"Use: {', '.join(sorted(KNOWN_PROVIDERS))}."
            )
        self.voice_provider = voice_provider
        return self

    def _normalize_order(self, provider: str) -> list[str]:
        """Ordem efetiva: pedida pelo usuário, conhecidos omitidos no fim."""
        requested = [item.strip().lower() for item in self.provider_order if item and item.strip()]
        unknown = [item for item in requested if item not in KNOWN_PROVIDERS]
        if unknown:
            raise ValueError(
                f"provider_order contém provedor desconhecido: {', '.join(unknown)}. "
                f"Use: {', '.join(sorted(KNOWN_PROVIDERS))}."
            )

        order = list(dict.fromkeys(requested))
        for known in KNOWN_PROVIDERS:
            if known not in order:
                order.append(known)

        if provider in order:
            order.remove(provider)
            order.insert(0, provider)
        return order

    def model_chain(self, provider: str) -> list[str]:
        """Modelos do provedor na ordem configurada em ``JARVIS_<PROVEDOR>_MODEL``.

        Aceita um modelo só (``modelo1``) ou uma lista separada por vírgulas
        (``modelo1,modelo2``). Lista vazia significa "use o padrão do cliente".
        """
        return parse_model_chain(getattr(self, f"{provider}_model", ""))

    def ensure_directories(self) -> None:
        """Cria os diretórios necessários para o funcionamento do JARVIS."""
        for directory in (
            self.log_dir,
            self.data_dir,
            self.database_path.parent,
            self.chroma_path,
            self.memory_dir,
            *self.automation_allowed_dirs,
        ):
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
