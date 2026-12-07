"""Schemas de entrada da API HTTP."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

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

    monitor: int = Field(default=1, ge=0, le=8)
    confirm: bool = Field(default=False)
    session_id: str | None = Field(default=None, max_length=64)
