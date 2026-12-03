"""Reconciliação de dados: SQLite (`data/jarvis.db`) x JSON (`data/memory/*.json`).

Regras (ver CORRECOES_CRITICAS_02.md, item A-006):

- SQLite é a fonte de verdade de sessões e mensagens.
- `data/memory/long_term.json` é a fonte dos perfis, consolidados sob a chave
  ``default`` (A-004). Perfis antigos indexados por UUID de sessão são movidos
  para ``_legacy_profiles`` — nunca apagados.
- `data/memory/short_term.json` é descontinuado: as mensagens são migradas para
  o SQLite e o arquivo é **arquivado** dentro do diretório de backup.

Modos:

    --backup   apenas copia (com manifesto sha256 e verificação)
    --dry-run  apenas relata o que seria feito (padrão)
    --apply    backup automático, depois migra / consolida / arquiva
    --verify   relê o estado e confere a reconciliação

O modo ``--apply`` é idempotente: rodar duas vezes não insere nada na segunda.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import PROJECT_ROOT
from jarvis.database.connection import open_connection

PROFILE_KEY = "default"
LEGACY_PROFILES_KEY = "_legacy_profiles"
DEFAULT_TITLE = "Nova conversa"
MAX_TITLE_LENGTH = 60
SHORT_TERM_FILE = "short_term.json"
LONG_TERM_FILE = "long_term.json"

DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "jarvis.db"
DEFAULT_MEMORY_DIR = PROJECT_ROOT / "data" / "memory"


class ReconcileError(RuntimeError):
    """Falha de backup, integridade ou conciliação."""


# --------------------------------------------------------------------------- #
# Utilidades de arquivo
# --------------------------------------------------------------------------- #


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (json.JSONDecodeError, OSError):
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
    temp.replace(path)


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


# --------------------------------------------------------------------------- #
# Backup
# --------------------------------------------------------------------------- #


def _db_sidecar_paths(db_path: Path) -> list[Path]:
    return [db_path] + [
        db_path.with_name(db_path.name + suffix) for suffix in ("-wal", "-shm")
    ]


def run_backup(
    db_path: Path | str = DEFAULT_DB_PATH,
    memory_dir: Path | str = DEFAULT_MEMORY_DIR,
    backup_root: Path | str | None = None,
) -> Path:
    """Copia banco (com -wal/-shm) e JSONs de memória; grava manifesto sha256.

    Aborta com :class:`ReconcileError` se alguma cópia divergir do original ou
    se o banco copiado falhar no ``PRAGMA integrity_check``.
    """
    db = Path(db_path)
    memory = Path(memory_dir)
    root = Path(backup_root) if backup_root is not None else memory.parent / "backup"

    target = root / _utc_timestamp()
    suffix = 1
    while target.exists():
        target = root / f"{_utc_timestamp()}_{suffix}"
        suffix += 1
    target.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, str] = {}
    originals: list[Path] = []

    for candidate in [*_db_sidecar_paths(db), memory / SHORT_TERM_FILE, memory / LONG_TERM_FILE]:
        if candidate.exists() and candidate.is_file():
            originals.append(candidate)

    for original in originals:
        destination = target / original.name
        shutil.copy2(original, destination)
        original_hash = _sha256(original)
        copied_hash = _sha256(destination)
        if original_hash != copied_hash:
            raise ReconcileError(
                f"Backup inconsistente para {original.name}: "
                f"sha256 original={original_hash} copia={copied_hash}"
            )
        manifest[original.name] = copied_hash

    copied_db = target / db.name
    if copied_db.exists():
        try:
            connection = sqlite3.connect(copied_db)
            try:
                result = connection.execute("PRAGMA integrity_check").fetchone()
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise ReconcileError(f"Banco copiado ilegível: {exc}") from exc
        if not result or result[0] != "ok":
            raise ReconcileError(f"Backup do banco falhou no integrity_check: {result}")

    _write_json(
        target / "manifest.json",
        {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "database": str(db),
            "memory_dir": str(memory),
            "files": manifest,
        },
    )
    return target


# --------------------------------------------------------------------------- #
# Leitura do estado
# --------------------------------------------------------------------------- #


def _db_exists(db_path: Path) -> bool:
    return db_path.exists()


@contextmanager
def _readonly_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Lê o banco a partir de um snapshot temporário.

    Nada no diretório original é tocado: não aplica ``PRAGMA journal_mode = WAL``
    e não abre o arquivo real (uma conexão WAL, mesmo somente-leitura,
    modificaria o ``-shm``). O snapshot inclui ``-wal``/``-shm`` quando existem.
    """
    with tempfile.TemporaryDirectory(prefix="jarvis-reconcile-") as temp_dir:
        snapshot = Path(temp_dir) / db_path.name
        shutil.copy2(db_path, snapshot)
        for suffix in ("-wal", "-shm"):
            side = db_path.with_name(db_path.name + suffix)
            if side.exists():
                shutil.copy2(side, snapshot.with_name(snapshot.name + suffix))
        connection = sqlite3.connect(snapshot)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        try:
            yield connection
        finally:
            connection.close()


def _db_sessions(db_path: Path) -> set[str]:
    if not _db_exists(db_path):
        return set()
    with _readonly_connection(db_path) as connection:
        rows = connection.execute("SELECT id FROM sessions").fetchall()
    return {str(row[0]) for row in rows}


def _message_counts(connection: sqlite3.Connection, session_id: str) -> dict[tuple[str, str], int]:
    rows = connection.execute(
        "SELECT role, content FROM messages WHERE session_id = ?", (session_id,)
    ).fetchall()
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        key = (str(row[0]), str(row[1]))
        counts[key] = counts.get(key, 0) + 1
    return counts


def _dedupe_entries(
    entries: Any, existing: dict[tuple[str, str], int]
) -> tuple[list[dict[str, str]], int]:
    """Separa entradas novas das já presentes, respeitando multiplicidade."""
    remaining = dict(existing)
    new_entries: list[dict[str, str]] = []
    already_present = 0
    if not isinstance(entries, list):
        return new_entries, already_present

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        content = entry.get("content")
        if not isinstance(content, str) or content == "":
            continue
        role = entry.get("role")
        role = str(role) if role else "user"
        key = (role, content)
        if remaining.get(key, 0) > 0:
            remaining[key] -= 1
            already_present += 1
        else:
            new_entries.append({"role": role, "content": content})
    return new_entries, already_present


def _title_from_entries(entries: Any) -> str:
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            content = entry.get("content")
            if isinstance(content, str) and content.strip():
                title = " ".join(content.split())
                return title[:MAX_TITLE_LENGTH]
    return DEFAULT_TITLE


# --------------------------------------------------------------------------- #
# Perfis
# --------------------------------------------------------------------------- #


def _dedupe_list(values: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result: list[Any] = []
    for value in values:
        marker = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
        if marker in seen:
            continue
        seen.add(marker)
        result.append(value)
    return result


def _merge_profile(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in incoming.items():
        current = merged.get(key)
        if isinstance(current, list) and isinstance(value, list):
            merged[key] = _dedupe_list([*current, *value])
        elif isinstance(current, dict) and isinstance(value, dict):
            merged[key] = {**current, **value}
        elif current in (None, "", [], {}):
            merged[key] = value
        # caso contrário: mantém o valor já consolidado (determinístico)
    return merged


def _consolidate_profiles(
    profiles: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    legacy = profiles.get(LEGACY_PROFILES_KEY)
    legacy = dict(legacy) if isinstance(legacy, dict) else {}
    consolidated = profiles.get(PROFILE_KEY)
    consolidated = dict(consolidated) if isinstance(consolidated, dict) else {}

    moved: list[str] = []
    for key, payload in profiles.items():
        if key in (PROFILE_KEY, LEGACY_PROFILES_KEY):
            continue
        moved.append(key)
        legacy[key] = payload
        if isinstance(payload, dict):
            consolidated = _merge_profile(consolidated, payload)

    result: dict[str, Any] = {PROFILE_KEY: consolidated}
    if legacy:
        result[LEGACY_PROFILES_KEY] = legacy
    return result, moved


# --------------------------------------------------------------------------- #
# Plano
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class ReconcilePlan:
    sessions_in_json: list[str]
    sessions_in_db: list[str]
    sessions_missing: list[str]
    messages_to_insert: int
    messages_already_present: int
    profiles_to_consolidate: list[str]
    short_term_present: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "sessions_in_json": len(self.sessions_in_json),
            "sessions_in_db": len(self.sessions_in_db),
            "sessions_missing_from_db": self.sessions_missing,
            "messages_to_insert": self.messages_to_insert,
            "messages_already_present": self.messages_already_present,
            "profiles_to_consolidate": self.profiles_to_consolidate,
            "short_term_present": self.short_term_present,
        }


def build_plan(
    db_path: Path | str = DEFAULT_DB_PATH,
    memory_dir: Path | str = DEFAULT_MEMORY_DIR,
) -> ReconcilePlan:
    db = Path(db_path)
    memory = Path(memory_dir)
    short = _load_json(memory / SHORT_TERM_FILE, {})
    short = short if isinstance(short, dict) else {}
    profiles = _load_json(memory / LONG_TERM_FILE, {})
    profiles = profiles if isinstance(profiles, dict) else {}

    db_sessions = _db_sessions(db)
    json_sessions = [str(key) for key in short]

    messages_to_insert = 0
    already_present = 0
    if _db_exists(db):
        with _readonly_connection(db) as connection:
            for session_id in json_sessions:
                new_entries, present = _dedupe_entries(
                    short.get(session_id), _message_counts(connection, session_id)
                )
                messages_to_insert += len(new_entries)
                already_present += present
    else:
        for session_id in json_sessions:
            new_entries, present = _dedupe_entries(short.get(session_id), {})
            messages_to_insert += len(new_entries)
            already_present += present

    _, moved = _consolidate_profiles(profiles)

    return ReconcilePlan(
        sessions_in_json=json_sessions,
        sessions_in_db=sorted(db_sessions),
        sessions_missing=[s for s in json_sessions if s not in db_sessions],
        messages_to_insert=messages_to_insert,
        messages_already_present=already_present,
        profiles_to_consolidate=moved,
        short_term_present=(memory / SHORT_TERM_FILE).exists(),
    )


# --------------------------------------------------------------------------- #
# Aplicação
# --------------------------------------------------------------------------- #


def _ensure_schema(db_path: Path) -> None:
    # Reutiliza o DDL do SessionManager para não duplicar o schema.
    SessionManager(database_path=db_path)


def _apply_messages(db_path: Path, short: dict[str, Any]) -> dict[str, int]:
    created_sessions = 0
    inserted = 0
    already_present = 0

    connection = open_connection(db_path)
    try:
        base_time = datetime.now(timezone.utc)
        existing_sessions = {
            str(row[0]) for row in connection.execute("SELECT id FROM sessions").fetchall()
        }

        for session_id, entries in short.items():
            session_id = str(session_id)
            if session_id not in existing_sessions:
                connection.execute(
                    "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (
                        session_id,
                        _title_from_entries(entries),
                        base_time.isoformat(),
                        base_time.isoformat(),
                    ),
                )
                existing_sessions.add(session_id)
                created_sessions += 1

            new_entries, present = _dedupe_entries(
                entries, _message_counts(connection, session_id)
            )
            already_present += present

            for index, entry in enumerate(new_entries):
                created_at = (base_time + timedelta(milliseconds=index)).isoformat()
                connection.execute(
                    "INSERT INTO messages (session_id, role, content, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (session_id, entry["role"], entry["content"], created_at),
                )
                inserted += 1

            if new_entries:
                connection.execute(
                    "UPDATE sessions SET updated_at = ? WHERE id = ?",
                    (
                        (base_time + timedelta(milliseconds=len(new_entries))).isoformat(),
                        session_id,
                    ),
                )
        connection.commit()
    finally:
        connection.close()

    return {
        "sessions_created": created_sessions,
        "messages_inserted": inserted,
        "messages_already_present": already_present,
    }


def run_reconcile(
    db_path: Path | str = DEFAULT_DB_PATH,
    memory_dir: Path | str = DEFAULT_MEMORY_DIR,
    *,
    apply: bool = False,
    backup_root: Path | str | None = None,
) -> dict[str, Any]:
    """Executa (ou apenas simula) a reconciliação e devolve um relatório."""
    db = Path(db_path)
    memory = Path(memory_dir)

    plan = build_plan(db, memory)
    report: dict[str, Any] = {"mode": "apply" if apply else "dry-run", **plan.as_dict()}
    report["backup_dir"] = None
    report["short_term_archived"] = None

    if not apply:
        return report

    # Backup verificável antes de qualquer escrita.
    backup_dir = run_backup(db, memory, backup_root)
    report["backup_dir"] = str(backup_dir)

    _ensure_schema(db)

    short = _load_json(memory / SHORT_TERM_FILE, {})
    short = short if isinstance(short, dict) else {}
    report.update(_apply_messages(db, short))

    profiles = _load_json(memory / LONG_TERM_FILE, {})
    profiles = profiles if isinstance(profiles, dict) else {}
    consolidated, moved = _consolidate_profiles(profiles)
    report["profiles_consolidated"] = moved
    if moved or consolidated != profiles:
        _write_json(memory / LONG_TERM_FILE, consolidated)

    short_path = memory / SHORT_TERM_FILE
    if short_path.exists():
        archived = backup_dir / "short_term.archived.json"
        shutil.move(str(short_path), str(archived))
        report["short_term_archived"] = str(archived)
        _write_json(
            backup_dir / "archive.json",
            {
                "archived_at": datetime.now(timezone.utc).isoformat(),
                "from": str(short_path),
                "to": str(archived),
            },
        )

    return report


# --------------------------------------------------------------------------- #
# Verificação
# --------------------------------------------------------------------------- #


def run_verify(
    db_path: Path | str = DEFAULT_DB_PATH,
    memory_dir: Path | str = DEFAULT_MEMORY_DIR,
) -> dict[str, Any]:
    """Relê o estado e informa se a reconciliação está consistente."""
    db = Path(db_path)
    memory = Path(memory_dir)

    profiles = _load_json(memory / LONG_TERM_FILE, {})
    profiles = profiles if isinstance(profiles, dict) else {}
    short = _load_json(memory / SHORT_TERM_FILE, {})
    short = short if isinstance(short, dict) else {}

    db_sessions = _db_sessions(db)
    pending_profiles = [
        key for key in profiles if key not in (PROFILE_KEY, LEGACY_PROFILES_KEY)
    ]

    missing_messages = 0
    if _db_exists(db):
        with _readonly_connection(db) as connection:
            for session_id, entries in short.items():
                if str(session_id) not in db_sessions:
                    missing_messages += 1
                    continue
                new_entries, _ = _dedupe_entries(
                    entries, _message_counts(connection, str(session_id))
                )
                missing_messages += len(new_entries)
    else:
        missing_messages = sum(
            1 for entries in short.values() if isinstance(entries, list)
        )

    return {
        "database": str(db),
        "memory_dir": str(memory),
        "short_term_present": (memory / SHORT_TERM_FILE).exists(),
        "sessions_in_db": len(db_sessions),
        "sessions_missing_from_db": [
            str(session_id)
            for session_id in short
            if str(session_id) not in db_sessions
        ],
        "messages_pending": missing_messages,
        "profiles_pending": pending_profiles,
        "ok": not pending_profiles and missing_messages == 0,
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reconcilia SQLite (sessões) com os JSONs de memória."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--backup", action="store_true", help="apenas copia com manifesto sha256")
    mode.add_argument("--dry-run", action="store_true", help="apenas relata (padrão)")
    mode.add_argument("--apply", action="store_true", help="backup + migração idempotente")
    mode.add_argument("--verify", action="store_true", help="confere a consistência")

    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="caminho do jarvis.db")
    parser.add_argument(
        "--memory-dir", default=str(DEFAULT_MEMORY_DIR), help="diretório data/memory"
    )
    parser.add_argument(
        "--backup-root",
        default=None,
        help="raiz dos backups (padrão: <pai do memory-dir>/backup)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    db = Path(args.db)
    memory = Path(args.memory_dir)

    try:
        if args.backup:
            result: dict[str, Any] = {"mode": "backup", "backup_dir": str(run_backup(db, memory, args.backup_root))}
        elif args.verify:
            result = {"mode": "verify", **run_verify(db, memory)}
        else:
            result = run_reconcile(
                db, memory, apply=args.apply, backup_root=args.backup_root
            )
    except ReconcileError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.verify:
        return 0 if result["ok"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
