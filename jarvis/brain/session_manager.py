from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from jarvis.core.config import PROJECT_ROOT
from jarvis.database.connection import open_connection

MAX_SESSIONS = 50
#: Sessões mantidas na RAM. É um cache de leitura, não um limite de histórico:
#: sessões fora do cache continuam no SQLite e são carregadas sob demanda (A-05).
MAX_RESIDENT_SESSIONS = 50
# [legacy] O contexto enviado ao modelo já é limitado por ``MAX_CONTEXT_MESSAGES``
# no ConversationManager. O banco é append-only: este limite NÃO trunca mais nada.
MAX_MESSAGES_PER_SESSION = 20


class SessionLimitError(RuntimeError):
    """Indica que o limite de sessões em memória foi atingido."""


@dataclass(slots=True)
class ChatMessage:
    role: str
    content: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class ChatSession:
    id: str
    title: str
    messages: list[ChatMessage] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class SessionManager:
    """Armazena sessões de conversa em memória com persistência SQLite."""

    def __init__(self, database_path: Path | None = None) -> None:
        self.database_path = database_path or PROJECT_ROOT / "data" / "jarvis.db"
        self._sessions: dict[str, ChatSession] = {}
        self._sessions_lock = Lock()
        #: Sessões novas criadas nesta execução. O limite de ``MAX_SESSIONS``
        #: conta isto, não o histórico persistido (A-05): um banco com mais
        #: sessões que o cache não impede criar novas conversas.
        self._created_this_run = 0
        self._init_database()

    def _init_database(self) -> None:
        """Garante que as tabelas de sessão e mensagem existam."""
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with open_connection(self.database_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id          TEXT PRIMARY KEY,
                    title       TEXT NOT NULL DEFAULT 'Nova conversa',
                    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sessions_updated_at
                ON sessions (updated_at)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id  TEXT NOT NULL,
                    role        TEXT NOT NULL,
                    content     TEXT NOT NULL,
                    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_messages_session_id
                ON messages (session_id)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_messages_created_at
                ON messages (created_at)
                """
            )
            conn.commit()

    def _load_sessions_from_db(self, limit: int = MAX_RESIDENT_SESSIONS) -> None:
        """Carrega as sessões mais recentes para o cache de RAM (A-05).

        Carregar o banco inteiro na inicialização custava memória e travava a
        criação de sessões. O excedente fica no SQLite e é lido sob demanda
        por ``get_session``.
        """
        with open_connection(self.database_path) as conn:
            rows = conn.execute(
                "SELECT id, title, created_at, updated_at FROM sessions "
                "ORDER BY updated_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
            for row in rows:
                session_id = row[0]
                session = ChatSession(
                    id=session_id,
                    title=row[1],
                    created_at=datetime.fromisoformat(row[2]),
                    updated_at=datetime.fromisoformat(row[3]),
                )
                msg_rows = conn.execute(
                    "SELECT role, content, created_at FROM messages WHERE session_id = ? ORDER BY created_at ASC",
                    (session_id,),
                ).fetchall()
                session.messages = [
                    ChatMessage(role=m[0], content=m[1], created_at=datetime.fromisoformat(m[2]))
                    for m in msg_rows
                ]
                self._sessions[session_id] = session

    def _save_session(self, session: ChatSession) -> None:
        """Grava apenas os dados da sessão (nunca as mensagens).

        As mensagens são append-only (A-005): quem escreve é ``_insert_message``.
        """
        with open_connection(self.database_path) as conn:
            self._upsert_session(conn, session)
            conn.commit()

    @staticmethod
    def _upsert_session(conn: sqlite3.Connection, session: ChatSession) -> None:
        conn.execute(
            """
            INSERT INTO sessions (id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                updated_at = excluded.updated_at
            """,
            (
                session.id,
                session.title,
                session.created_at.isoformat(),
                session.updated_at.isoformat(),
            ),
        )

    @staticmethod
    def _insert_message(conn: sqlite3.Connection, message: ChatMessage, session_id: str) -> None:
        conn.execute(
            """
            INSERT INTO messages (session_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (session_id, message.role, message.content, message.created_at.isoformat()),
        )

    def create_session(self, title: str = "Nova conversa") -> ChatSession:
        with self._sessions_lock:
            # MAX_SESSIONS limita quantas sessões novas esta execução cria, não o
            # histórico persistido: o banco guarda conversas antigas de propósito
            # e um banco cheio não pode bloquear novas conversas (A-05).
            if self._created_this_run >= MAX_SESSIONS:
                raise SessionLimitError("Limite de conversas atingido. Reinicie o serviço local.")
            session = ChatSession(id=str(uuid4()), title=title)
            self._sessions[session.id] = session
            self._created_this_run += 1
            self._trim_cache()
            self._save_session(session)
            return session

    def _trim_cache(self) -> None:
        """Descarta do cache as sessões menos recentes, sem tocar no SQLite."""
        if len(self._sessions) <= MAX_RESIDENT_SESSIONS:
            return
        ordered = sorted(
            self._sessions.values(), key=lambda item: item.updated_at, reverse=True
        )
        for stale in ordered[MAX_RESIDENT_SESSIONS:]:
            self._sessions.pop(stale.id, None)

    def count_persisted_sessions(self) -> int:
        """Número de sessões no banco (A-05)."""
        with open_connection(self.database_path) as conn:
            row = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()
            return int(row[0]) if row else 0

    def get_session(self, session_id: str) -> ChatSession:
        session = self._sessions.get(session_id)
        if session is not None:
            return session
        # Tenta carregar do banco
        with open_connection(self.database_path) as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Sessão '{session_id}' não encontrada")
            session = ChatSession(
                id=row[0],
                title=row[1],
                created_at=datetime.fromisoformat(row[2]),
                updated_at=datetime.fromisoformat(row[3]),
            )
            msg_rows = conn.execute(
                "SELECT role, content, created_at FROM messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
            session.messages = [
                ChatMessage(role=m[0], content=m[1], created_at=datetime.fromisoformat(m[2]))
                for m in msg_rows
            ]
            self._sessions[session_id] = session
            return session

    def list_sessions(self) -> list[ChatSession]:
        with self._sessions_lock:
            if not self._sessions:
                self._load_sessions_from_db()
            return sorted(
                self._sessions.values(),
                key=lambda session: session.updated_at,
                reverse=True,
            )

    def add_message(self, session_id: str, role: str, content: str) -> ChatMessage:
        """Acrescenta uma mensagem sem reescrever nem apagar o histórico (A-005)."""
        session = self.get_session(session_id)
        message = ChatMessage(role=role, content=content)
        session.messages.append(message)
        session.updated_at = datetime.now(timezone.utc)
        with open_connection(self.database_path) as conn:
            self._upsert_session(conn, session)
            self._insert_message(conn, message, session.id)
            conn.commit()
        return message

    def get_messages(self, session_id: str) -> list[ChatMessage]:
        return list(self.get_session(session_id).messages)

    def clear_all_sessions(self) -> None:
        """Remove todas as sessões (útil para testes).

        Também zera o contador de sessões criadas nesta execução: sem isso, uma
        suíte longa que limpa entre os testes chega a ``MAX_SESSIONS`` e passa a
        receber 429 em todas as conversas novas.
        """
        with self._sessions_lock:
            self._sessions.clear()
            self._created_this_run = 0
            with open_connection(self.database_path) as conn:
                conn.execute("DELETE FROM messages")
                conn.execute("DELETE FROM sessions")
                conn.commit()

    def delete_session(self, session_id: str) -> None:
        """Deleta uma sessão específica."""
        with self._sessions_lock:
            if session_id in self._sessions:
                del self._sessions[session_id]
            with open_connection(self.database_path) as conn:
                conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
                conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
                conn.commit()