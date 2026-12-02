"""Testes da reconciliação SQLite x JSON (A-006). Usam somente tmp_path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jarvis.database.connection import open_connection
from scripts.reconcile_memory import (
    ReconcileError,
    run_backup,
    run_reconcile,
    run_verify,
)


def _seed(tmp_path: Path) -> tuple[Path, Path]:
    """Cria um data/ mínimo com short_term.json divergente e perfis órfãos."""
    db = tmp_path / "data" / "jarvis.db"
    memory = tmp_path / "data" / "memory"
    memory.mkdir(parents=True)

    (memory / "short_term.json").write_text(
        json.dumps(
            {
                "only_json": [
                    {"role": "user", "content": "oi do json"},
                    {"role": "assistant", "content": "olá"},
                ],
                "sessao_repetida": [
                    {"role": "user", "content": "primeira"},
                    {"role": "user", "content": "primeira"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (memory / "long_term.json").write_text(
        json.dumps(
            {
                "uuid-1": {"nome": ["João"]},
                "uuid-2": {"preferencias": ["Python"]},
                "uuid-3": {"nome": ["Maria"], "preferencias": ["Python"]},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return db, memory


def _counts(db: Path) -> tuple[int, int]:
    with open_connection(db) as conn:
        messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    return int(messages), int(sessions)


def test_dry_run_relata_e_nao_altera_arquivos(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)
    before_short = (memory / "short_term.json").read_bytes()
    before_long = (memory / "long_term.json").read_bytes()

    report = run_reconcile(db_path=db, memory_dir=memory, apply=False)

    assert report["mode"] == "dry-run"
    assert report["messages_to_insert"] == 4
    assert sorted(report["sessions_missing_from_db"]) == ["only_json", "sessao_repetida"]
    assert report["profiles_to_consolidate"] == ["uuid-1", "uuid-2", "uuid-3"]
    assert report["backup_dir"] is None
    assert (memory / "short_term.json").read_bytes() == before_short
    assert (memory / "long_term.json").read_bytes() == before_long
    assert not db.exists()


def test_apply_migra_mensagens_e_e_idempotente(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)

    first = run_reconcile(
        db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup"
    )
    assert first["sessions_created"] == 2
    assert first["messages_inserted"] == 4
    messages_after_first, sessions_after_first = _counts(db)
    assert (messages_after_first, sessions_after_first) == (4, 2)

    second = run_reconcile(
        db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup"
    )
    assert second["sessions_created"] == 0
    assert second["messages_inserted"] == 0
    assert _counts(db) == (messages_after_first, sessions_after_first)

    with open_connection(db) as conn:
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = 'sessao_repetida' "
            "ORDER BY created_at"
        ).fetchall()
    assert [tuple(row) for row in rows] == [("user", "primeira"), ("user", "primeira")]


def test_apply_nao_duplica_mensagens_que_ja_existem_no_sqlite(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)
    run_reconcile(db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup")
    messages_before, _ = _counts(db)

    # Simula reenvio: recria o short_term.json com as mesmas mensagens.
    (memory / "short_term.json").write_text(
        json.dumps(
            {
                "only_json": [
                    {"role": "user", "content": "oi do json"},
                    {"role": "assistant", "content": "olá"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    report = run_reconcile(
        db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup"
    )

    assert report["messages_inserted"] == 0
    assert report["messages_already_present"] == 2
    assert _counts(db)[0] == messages_before


def test_apply_consolida_perfis_e_preserva_legado(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)
    run_reconcile(db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup")

    profiles = json.loads((memory / "long_term.json").read_text(encoding="utf-8"))
    assert set(profiles) == {"default", "_legacy_profiles"}
    assert profiles["default"]["nome"] == ["João", "Maria"]
    assert profiles["default"]["preferencias"] == ["Python"]
    assert set(profiles["_legacy_profiles"]) == {"uuid-1", "uuid-2", "uuid-3"}

    # Rodar de novo não altera o arquivo (idempotência).
    before = (memory / "long_term.json").read_text(encoding="utf-8")
    run_reconcile(db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup")
    assert (memory / "long_term.json").read_text(encoding="utf-8") == before


def test_apply_arquiva_short_term(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)
    report = run_reconcile(
        db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup"
    )

    archived = Path(report["short_term_archived"])
    assert archived.exists()
    assert not (memory / "short_term.json").exists()
    assert report["backup_dir"] is not None
    assert archived.parent == Path(report["backup_dir"])


def test_backup_tem_manifest_com_sha256(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)
    target = run_backup(db_path=db, memory_dir=memory, backup_root=tmp_path / "backup")

    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    assert set(files) == {"short_term.json", "long_term.json"}
    assert all(len(digest) == 64 for digest in files.values())
    assert (target / "short_term.json").exists()


def test_backup_aborta_se_a_copia_divergir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, memory = _seed(tmp_path)

    import scripts.reconcile_memory as module

    real_sha256 = module._sha256
    calls = {"n": 0}

    def tampered(path: Path) -> str:
        calls["n"] += 1
        # Segunda chamada = leitura da cópia: devolve hash diferente.
        if calls["n"] == 2:
            return "0" * 64
        return real_sha256(path)

    monkeypatch.setattr(module, "_sha256", tampered)

    with pytest.raises(ReconcileError, match="Backup inconsistente"):
        run_backup(db_path=db, memory_dir=memory, backup_root=tmp_path / "backup")


def test_verify_ficca_ok_apos_apply(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)

    pending = run_verify(db_path=db, memory_dir=memory)
    assert pending["ok"] is False
    assert pending["messages_pending"] > 0

    run_reconcile(db_path=db, memory_dir=memory, apply=True, backup_root=tmp_path / "backup")
    result = run_verify(db_path=db, memory_dir=memory)
    assert result["ok"] is True
    assert result["messages_pending"] == 0
    assert result["profiles_pending"] == []


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def test_dry_run_nao_escreve_nem_aplica_wal(tmp_path: Path) -> None:
    """--dry-run não pode criar -wal/-shm nem alterar bytes de data/."""
    from jarvis.brain.session_manager import SessionManager

    db, memory = _seed(tmp_path)
    session_manager = SessionManager(database_path=db)
    session = session_manager.create_session("existente")
    session_manager.add_message(session.id, "user", "já no sqlite")

    before = _snapshot(db.parent)
    report = run_reconcile(db_path=db, memory_dir=memory, apply=False)
    after = _snapshot(db.parent)

    assert after == before
    assert report["messages_already_present"] == 0
    assert report["sessions_missing_from_db"] == ["only_json", "sessao_repetida"]


def test_dry_run_nao_toca_no_banco_quando_nao_existe(tmp_path: Path) -> None:
    db, memory = _seed(tmp_path)

    run_reconcile(db_path=db, memory_dir=memory, apply=False)

    assert not db.exists()
    assert not list(db.parent.glob("jarvis.db*"))


def test_verify_e_somente_leitura(tmp_path: Path) -> None:
    from jarvis.brain.session_manager import SessionManager

    db, memory = _seed(tmp_path)
    session_manager = SessionManager(database_path=db)
    session_manager.create_session("existente")

    before = _snapshot(db.parent)
    run_verify(db_path=db, memory_dir=memory)
    assert _snapshot(db.parent) == before
