"""Política de segurança da automação (Fase 5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.automation.safety import (
    PROJECT_ROOT,
    AutomationDisabled,
    ConfirmationRequired,
    PathNotAllowed,
    ProgramNotAllowed,
    SafetyPolicy,
)
from jarvis.core.config import load_settings
from jarvis.core.errors import DatabaseError
from jarvis.database.connection import connect
from jarvis.database.migrator import run_migrations


def _settings(tmp_path: Path, **overrides):
    values = {
        "automation_enabled": True,
        "automation_allowed_dirs": [tmp_path / "auto"],
        "automation_allowed_programs": ["notepad"],
        "database_path": tmp_path / "jarvis.db",
        "log_dir": tmp_path / "logs",
        "data_dir": tmp_path,
    }
    values.update(overrides)
    return load_settings(_env_file=None, **values)


def test_acao_recusada_quando_automacao_desligada(tmp_path: Path) -> None:
    policy = SafetyPolicy(_settings(tmp_path, automation_enabled=False))

    with pytest.raises(AutomationDisabled):
        policy.ensure_enabled()


def test_confirmacao_obrigatoria_por_padrao(tmp_path: Path) -> None:
    policy = SafetyPolicy(_settings(tmp_path))

    with pytest.raises(ConfirmationRequired):
        policy.ensure_confirmation(False)
    policy.ensure_confirmation(True)


def test_caminho_dentro_da_pasta_permitida(tmp_path: Path) -> None:
    policy = SafetyPolicy(_settings(tmp_path))

    resolved = policy.resolve_path("nota.txt")

    assert resolved == (tmp_path / "auto" / "nota.txt").resolve()


def test_caminho_relativo_com_a_pasta_nao_duplica(tmp_path: Path) -> None:
    policy = SafetyPolicy(
        _settings(tmp_path, automation_allowed_dirs=[Path("data/automation")])
    )

    resolved = policy.resolve_path("data/automation/nota.txt")

    assert resolved == (PROJECT_ROOT / "data" / "automation" / "nota.txt").resolve()


def test_caminho_relativo_com_dotdot_e_prefixo_e_recusado(tmp_path: Path) -> None:
    policy = SafetyPolicy(
        _settings(tmp_path, automation_allowed_dirs=[Path("data/automation")])
    )

    with pytest.raises(PathNotAllowed):
        policy.resolve_path("data/automation/../../fora.txt")
    with pytest.raises(PathNotAllowed):
        policy.resolve_path("sub/../nota.txt")


def test_caminho_fora_da_pasta_permitida(tmp_path: Path) -> None:
    policy = SafetyPolicy(_settings(tmp_path))

    with pytest.raises(PathNotAllowed):
        policy.resolve_path(tmp_path / "fora.txt")
    with pytest.raises(PathNotAllowed):
        policy.resolve_path("../fora.txt")


def test_programa_precisa_estar_na_lista(tmp_path: Path) -> None:
    policy = SafetyPolicy(_settings(tmp_path))

    assert policy.ensure_program("NOTEPAD.EXE") == "notepad"
    with pytest.raises(ProgramNotAllowed):
        policy.ensure_program("powershell")


def test_log_grava_evento_no_banco(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    run_migrations(settings.database_path)
    policy = SafetyPolicy(settings)

    policy.log("files.create", "arquivo de teste")

    with connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT source, message, level FROM system_events ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert row is not None
    assert row["source"] == "automation.files.create"
    assert row["message"] == "arquivo de teste"
    assert row["level"] == "INFO"


def test_log_nao_quebra_quando_o_banco_falha(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    policy = SafetyPolicy(settings)
    # Sem migrações a tabela não existe: o log usa melhor esforço.
    policy.log("files.create", "sem tabela")

    with pytest.raises(DatabaseError):
        with connect(settings.database_path) as connection:
            connection.execute("SELECT * FROM system_events")


@pytest.mark.parametrize(
    "nome",
    [
        "evil.bat",
        "evil.cmd",
        "evil.ps1",
        "evil.lnk",
        "evil.vbs",
        "evil.js",
        "evil.msi",
        "evil.sh",
        "evil.exe.bat",
    ],
)
def test_extensao_de_script_recusada_mesmo_na_allowlist(
    tmp_path: Path, nome: str
) -> None:
    policy = SafetyPolicy(
        _settings(tmp_path, automation_allowed_programs=["notepad", nome])
    )

    with pytest.raises(ProgramNotAllowed):
        policy.ensure_program(nome)
    with pytest.raises(ProgramNotAllowed):
        policy.ensure_program(nome.split(".")[0])


def test_allowlist_com_script_nao_autoriza_base(tmp_path: Path) -> None:
    policy = SafetyPolicy(
        _settings(tmp_path, automation_allowed_programs=["evil.bat"])
    )

    with pytest.raises(ProgramNotAllowed) as erro:
        policy.ensure_program("evil")
    assert "evil.bat" not in str(erro.value).split("Permitidos:")[-1]


def test_allowlist_com_exe_aceita_pedido_com_e_sem_extensao(tmp_path: Path) -> None:
    policy = SafetyPolicy(
        _settings(tmp_path, automation_allowed_programs=["notepad.exe"])
    )

    assert policy.ensure_program("notepad") == "notepad"
    assert policy.ensure_program("notepad.exe") == "notepad"


@pytest.mark.parametrize(
    "nome",
    [
        "-something",
        "/something",
        "C:\\Windows\\notepad.exe",
        "../notepad",
        "https://exemplo",
        "notepad;calc",
        "notepad&calc",
        "notepad|calc",
        "notepad<x",
        "notepad>x",
        "notepad^x",
        "%PATH%",
        "$HOME",
        'notepad"x',
        "notepad'x",
        "notepad`x",
        "notepad\ncalc",
        "notepad\rcalc",
        "notepad\tcalc",
        "notepad\x00",
        "notepad:calc",
    ],
)
def test_nome_com_flag_caminho_url_ou_metacaractere_e_recusado(
    tmp_path: Path, nome: str
) -> None:
    policy = SafetyPolicy(_settings(tmp_path))

    with pytest.raises(ProgramNotAllowed):
        policy.ensure_program(nome)


def test_allowlist_com_entrada_invalida_nao_aparece_na_mensagem(
    tmp_path: Path,
) -> None:
    policy = SafetyPolicy(
        _settings(
            tmp_path,
            automation_allowed_programs=["notepad", "evil.bat", "-flag"],
        )
    )

    with pytest.raises(ProgramNotAllowed) as erro:
        policy.ensure_program("powershell")
    mensagem = str(erro.value)
    assert "Permitidos: notepad." in mensagem
    assert "evil" not in mensagem
    assert "-flag" not in mensagem
