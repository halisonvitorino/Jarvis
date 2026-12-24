"""Envelope versionado do protocolo WebSocket (C-005).

A especificação legível fica em ``docs/protocolo-ws.md``. Toda mensagem,
nos dois sentidos, usa ``{"v": 1, "type": "...", ...}``.
"""

from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = 1
#: Versões que este servidor aceita. A negociação futura usa esta lista.
SUPPORTED_VERSIONS = (1,)
#: Maior mensagem aceita no socket (mesmo limite do corpo HTTP).
MAX_WS_MESSAGE_BYTES = 65536

SERVER_MESSAGE_TYPES = frozenset(
    {
        "hello",
        "state",
        "transcript",
        "caption",
        "audio",
        "speech_audio",
        "endpoint",
        "error",
        "pong",
        "wake",
    }
)

#: Tipos que o cliente pode enviar. Cada endpoint aceita um subconjunto.
CLIENT_MESSAGE_TYPES = frozenset(
    {
        "user_text",
        "audio",
        "audio_start",
        "audio_chunk",
        "audio_end",
        "ping",
    }
)

#: Maior fala aceita no canal de áudio (D-001).
MAX_UTTERANCE_BYTES = 2 * 1024 * 1024
#: Maior duração de uma fala, em segundos (D-001).
MAX_UTTERANCE_SECONDS = 60


class ProtocolError(ValueError):
    """Mensagem recebida fora do envelope v1. Não fecha a conexão."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code

    def as_payload(self) -> dict[str, str]:
        return {"code": self.code, "message": str(self)}


def envelope(message_type: str, **payload: Any) -> dict[str, Any]:
    """Monta uma mensagem do servidor no envelope versionado."""
    if message_type not in SERVER_MESSAGE_TYPES:
        raise ValueError(f"Tipo de mensagem do servidor inválido: {message_type}")
    return {"v": PROTOCOL_VERSION, "type": message_type, **payload}


def dumps(message_type: str, **payload: Any) -> str:
    """Serializa uma mensagem do servidor para envio no WebSocket."""
    return json.dumps(envelope(message_type, **payload), ensure_ascii=False)


def check_message_size(raw: str) -> None:
    """Recusa mensagem maior que ``MAX_WS_MESSAGE_BYTES`` (UTF-8).

    O corpo HTTP já tem limite; sem este o socket aceitaria uma mensagem sem
    teto (um ``audio`` gigante derrubaria o processo).

    Raises:
        ProtocolError: ``message_too_large`` com o limite no payload.
    """
    size = len(raw.encode("utf-8"))
    if size > MAX_WS_MESSAGE_BYTES:
        raise ProtocolError(
            "message_too_large",
            f"Mensagem maior que o limite de {MAX_WS_MESSAGE_BYTES} bytes.",
        )


def parse_client_message(raw: str) -> dict[str, Any]:
    """Valida o envelope de uma mensagem do cliente.

    Raises:
        ProtocolError: JSON inválido, envelope não-objeto, versão diferente de
            1, ``type`` ausente/não-string ou mensagem grande demais.
    """
    check_message_size(raw)

    try:
        message = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError("invalid_json", "Mensagem não é JSON válido.") from exc

    if not isinstance(message, dict):
        raise ProtocolError(
            "invalid_envelope", "Mensagem deve ser um objeto JSON."
        )

    if message.get("v") not in SUPPORTED_VERSIONS:
        raise ProtocolError(
            "unsupported_version",
            f"Versão de protocolo não suportada (aceitas: "
            f"{', '.join(f'v={item}' for item in SUPPORTED_VERSIONS)}).",
        )

    message_type = message.get("type")
    if not isinstance(message_type, str) or not message_type:
        raise ProtocolError("invalid_envelope", "Campo 'type' ausente ou inválido.")

    return message
