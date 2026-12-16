"""Limites e operações do ``SessionManager`` (A-005 / limites).

O banco é append-only: nenhuma operação normal pode apagar mensagens antigas.
``MAX_SESSIONS`` limita as sessões abertas na execução (RAM), não o histórico
persistido — o banco guarda conversas antigas de propósito.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.session_manager import (
    MAX_SESSIONS,
    SessionLimitError,
    SessionManager,
)
from jarvis.database.connection import open_connection
from jarvis.ui.api import create_app


@pytest.fixture
def session_manager(tmp_path: Path) -> SessionManager:
    return SessionManager(database_path=tmp_path / "limits.db")


def _contar_mensagens(database_path: Path, session_id: str) -> int:
    with open_connection(database_path) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)
        ).fetchone()[0]


def test_limite_de_sessoes_levanta_erro(session_manager: SessionManager) -> None:
    for indice in range(MAX_SESSIONS):
        session_manager.create_session(f"Sessão {indice}")

    with pytest.raises(SessionLimitError):
        session_manager.create_session("Excedente")

    assert len(session_manager.list_sessions()) == MAX_SESSIONS


def test_api_traduz_limite_em_429(make_client) -> None:
    class _ManagerNoLimite:
        def create_session(self, title: str = "Nova conversa") -> Any:
            raise SessionLimitError("Limite de conversas atingido.")

    client = make_client(create_app(manager=_ManagerNoLimite(), load_tts=False))
    resposta = client.post("/api/sessions", json={"title": "Nova"})

    assert resposta.status_code == 429
    assert "Limite" in resposta.json()["detail"]


def test_historico_append_only_acima_de_20(session_manager: SessionManager) -> None:
    """A-005: a 21ª mensagem não pode apagar as anteriores do banco."""
    sessao = session_manager.create_session("Longa")

    for indice in range(25):
        session_manager.add_message(sessao.id, "user", f"Mensagem {indice}")

    assert _contar_mensagens(session_manager.database_path, sessao.id) == 25

    recarregado = SessionManager(database_path=session_manager.database_path)
    mensagens = recarregado.get_session(sessao.id).messages

    assert len(mensagens) == 25
    assert mensagens[0].content == "Mensagem 0"
    assert mensagens[-1].content == "Mensagem 24"


def test_delete_session_remove_sessao_e_mensagens(
    session_manager: SessionManager,
) -> None:
    sessao = session_manager.create_session("Para deletar")
    session_manager.add_message(sessao.id, "user", "oi")
    session_manager.add_message(sessao.id, "assistant", "olá")

    session_manager.delete_session(sessao.id)

    assert _contar_mensagens(session_manager.database_path, sessao.id) == 0
    with pytest.raises(KeyError):
        session_manager.get_session(sessao.id)
    assert sessao.id not in [s.id for s in session_manager.list_sessions()]


def test_delete_session_inexistente_nao_levanta(
    session_manager: SessionManager,
) -> None:
    """Deletar id desconhecido é idempotente (o endpoint responde 200)."""
    session_manager.delete_session("nao-existe")


def test_get_messages_preserva_ordem_e_isola_sessoes(
    session_manager: SessionManager,
) -> None:
    primeira = session_manager.create_session("A")
    segunda = session_manager.create_session("B")
    session_manager.add_message(primeira.id, "user", "primeira da A")
    session_manager.add_message(segunda.id, "user", "primeira da B")
    session_manager.add_message(primeira.id, "assistant", "segunda da A")

    conteudos_a = [m.content for m in session_manager.get_messages(primeira.id)]
    conteudos_b = [m.content for m in session_manager.get_messages(segunda.id)]

    assert conteudos_a == ["primeira da A", "segunda da A"]
    assert conteudos_b == ["primeira da B"]
