"""Schemas de entrada da API HTTP."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: Limite do texto enviado para síntese de voz (D-003).
MAX_TTS_CHARACTERS = 2000


class SessionCreateRequest(BaseModel):
    title: str = Field(default="Nova conversa", min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("O título não pode ficar vazio.")
        return title


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=12000)
    request_id: str | None = Field(default=None, min_length=1, max_length=64)
    speak: bool = Field(default=False)
    # D-007: imagem opcional em base64 e o tipo MIME dela.
    image: str | None = Field(default=None, max_length=16_000_000)
    image_mime: str | None = Field(default=None, max_length=64)
    # Item 9: documento opcional em base64 e o nome com extensão.
    document: str | None = Field(default=None, max_length=8_000_000)
    document_name: str | None = Field(default=None, max_length=255)

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        message = value.strip()
        if not message:
            raise ValueError("A mensagem não pode ficar vazia.")
        return message


class SpeakRequest(BaseModel):
    """Texto para síntese de voz (D-003)."""

    text: str = Field(min_length=1, max_length=MAX_TTS_CHARACTERS)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("O texto não pode ficar vazio.")
        return text


class WakeWordRequest(BaseModel):
    """Ativação/desativação da Wake Word (D-021)."""

    enabled: bool = Field(default=True)


class CaptureRequest(BaseModel):
    """Pedido de captura de tela (D-006)."""

    monitor: int = Field(default=1, ge=0, le=64)
    confirm: bool = Field(default=False)
    session_id: str | None = Field(default=None, max_length=64)


class AutomationProcessOpenRequest(BaseModel):
    """Abrir um programa permitido (Fase 5)."""

    model_config = ConfigDict(extra="forbid")

    program: str = Field(min_length=1, max_length=260)
    args: list[str] = Field(default_factory=list, max_length=20)


class AutomationProcessCloseRequest(BaseModel):
    """Fechar um processo pelo PID."""

    model_config = ConfigDict(extra="forbid")

    pid: int = Field(gt=0)
    confirmation_token: str | None = Field(default=None, max_length=256)


class AutomationFileRequest(BaseModel):
    """Ação de arquivo em pasta permitida."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=16)
    path: str = Field(min_length=1, max_length=1000)
    destination: str | None = Field(default=None, max_length=1000)
    name: str | None = Field(default=None, max_length=255)
    content: str = Field(default="", max_length=100_000)
    confirmation_token: str | None = Field(default=None, max_length=256)
    overwrite: bool = Field(default=False)


class AutomationInputRequest(BaseModel):
    """Ação de mouse, teclado ou atalho."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=16)
    # Sem padrão em x e y: evita clique acidental em (0, 0).
    x: int | None = Field(default=None, ge=0, le=100_000)
    y: int | None = Field(default=None, ge=0, le=100_000)
    clicks: int = Field(default=1, ge=1, le=3)
    text: str = Field(default="", max_length=4000)
    keys: list[str] = Field(default_factory=list, max_length=4)
    amount: int = Field(default=0, ge=-100, le=100)


class AutomationWindowRequest(BaseModel):
    """Ação de janela: foco ou movimentação."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=16)
    id: int = Field(gt=0)
    x: int = Field(default=0, ge=-100_000, le=100_000)
    y: int = Field(default=0, ge=-100_000, le=100_000)
    width: int = Field(default=800, ge=1, le=20_000)
    height: int = Field(default=600, ge=1, le=20_000)


class AutomationBrowserRequest(BaseModel):
    """Abrir site ou baixar arquivo."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=16)
    url: str = Field(min_length=1, max_length=2000)
    filename: str | None = Field(default=None, max_length=255)
