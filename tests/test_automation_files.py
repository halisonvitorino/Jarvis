"""Operações de arquivo da Fase 5 dentro das pastas permitidas."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.automation import files
from jarvis.automation.safety import ConfirmationRequired, PathNotAllowed, SafetyPolicy
from jarvis.core.config import load_settings


def _policy(tmp_path: Path) -> SafetyPolicy:
    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    (tmp_path / "auto").mkdir()
    return SafetyPolicy(settings)


def test_cria_e_lista_arquivo(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    result = files.create_file("nota.txt", "olá", policy)
    assert Path(result["path"]).read_text(encoding="utf-8") == "olá"

    listing = files.list_directory(".", policy)
    assert listing["entries"][0]["name"] == "nota.txt"


def test_cria_arquivo_sem_sobrescrever(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("nota.txt", "um", policy)

    with pytest.raises(FileExistsError):
        files.create_file("nota.txt", "dois", policy)

    with pytest.raises(ConfirmationRequired):
        files.create_file("nota.txt", "dois", policy, overwrite=True)
    assert (tmp_path / "auto" / "nota.txt").read_text(encoding="utf-8") == "um"

    files.create_file("nota.txt", "dois", policy, overwrite=True, confirm=True)
    assert (tmp_path / "auto" / "nota.txt").read_text(encoding="utf-8") == "dois"


def test_recusa_arquivo_fora_da_pasta(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(PathNotAllowed):
        files.create_file(str(tmp_path / "fora.txt"), "x", policy)


def test_move_e_renomeia(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("nota.txt", "x", policy)

    moved = files.move_path("nota.txt", "sub/nota.txt", policy)
    assert Path(moved["path"]).exists()

    renamed = files.rename_path("sub/nota.txt", "final.txt", policy)
    assert Path(renamed["path"]).name == "final.txt"


def test_exclusao_exige_confirmacao(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("nota.txt", "x", policy)

    with pytest.raises(ConfirmationRequired):
        files.delete_path("nota.txt", policy)

    files.delete_path("nota.txt", policy, confirm=True)
    assert not (tmp_path / "auto" / "nota.txt").exists()


def test_exclusao_recusa_pasta_com_conteudo(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("sub/nota.txt", "x", policy)

    with pytest.raises(OSError):
        files.delete_path("sub", policy, confirm=True)


def test_mover_para_destino_existente_preserva_origem(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("origem.txt", "origem", policy)
    files.create_file("destino.txt", "destino", policy)

    with pytest.raises(FileExistsError):
        files.move_path("origem.txt", "destino.txt", policy)

    assert (tmp_path / "auto" / "origem.txt").read_text(encoding="utf-8") == "origem"
    assert (tmp_path / "auto" / "destino.txt").read_text(encoding="utf-8") == "destino"


def test_renomear_para_destino_existente_preserva_origem(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("origem.txt", "origem", policy)
    files.create_file("destino.txt", "destino", policy)

    with pytest.raises(FileExistsError):
        files.rename_path("origem.txt", "destino.txt", policy)

    assert (tmp_path / "auto" / "origem.txt").read_text(encoding="utf-8") == "origem"
    assert (tmp_path / "auto" / "destino.txt").read_text(encoding="utf-8") == "destino"


def test_exclui_pasta_vazia(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    (tmp_path / "auto" / "vazia").mkdir()

    files.delete_path("vazia", policy, confirm=True)

    assert not (tmp_path / "auto" / "vazia").exists()


def test_listar_arquivo_como_pasta_da_erro(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("nota.txt", "x", policy)

    with pytest.raises(NotADirectoryError):
        files.list_directory("nota.txt", policy)


def test_rename_recusa_nome_com_separador(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    files.create_file("nota.txt", "x", policy)

    with pytest.raises(ValueError):
        files.rename_path("nota.txt", "../outro.txt", policy)
