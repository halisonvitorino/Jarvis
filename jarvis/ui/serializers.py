"""Serialização de sessões e de mensagens."""

from __future__ import annotations

from typing import Any


def serialize_message(message: Any) -> dict[str, str]:
    return {
        "role": message.role,
        "content": message.content,
        "created_at": message.created_at.isoformat(),
    }


def serialize_session(session: Any) -> dict[str, str]:
    return {
        "session_id": session.id,
        "title": session.title,
        "created_at": session.created_at.isoformat(),
        "updated_at": session.updated_at.isoformat(),
    }
