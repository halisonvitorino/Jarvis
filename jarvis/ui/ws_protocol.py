"""Envelope versionado do protocolo WebSocket (C-005).

A especificação legível fica em ``docs/protocolo-ws.md``. Toda mensagem,
nos dois sentidos, usa ``{"v": 1, "type": "...", ...}``.
"""

from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = 1

SERVER_MESSAGE_TYPES = frozenset(
    {"hello", "state", "transcript", "caption", "audio", "error", "pong"}
)
CLIENT_MESSAGE_TYPES = frozenset({"user_text", "audio", "ping"})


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


def parse_client_message(raw: str) -> dict[str, Any]:
    """Valida o envelope de uma mensagem do cliente.

    Raises:
        ProtocolError: JSON inválido, envelope não-objeto, versão diferente de
            1 ou ``type`` ausente/não-string.
    """
    try:
        message = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError("invalid_json", "Mensagem não é JSON válido.") from exc

    if not isinstance(message, dict):
        raise ProtocolError(
            "invalid_envelope", "Mensagem deve ser um objeto JSON."
        )

    if message.get("v") != PROTOCOL_VERSION:
        raise ProtocolError(
            "unsupported_version",
            f"Versão de protocolo não suportada (esperado v={PROTOCOL_VERSION}).",
        )

    message_type = message.get("type")
    if not isinstance(message_type, str) or not message_type:
        raise ProtocolError("invalid_envelope", "Campo 'type' ausente ou inválido.")

    return message
