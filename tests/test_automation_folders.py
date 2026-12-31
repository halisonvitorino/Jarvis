"""Abertura de pastas pelo chat e pela política de automação."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.automation import chat, files
from jarvis.automation.chat import AutomationCommands
from jarvis.automation.safety import PathNotAllowed, SafetyPolicy
from jarvis.core.config import load_settings


def _settings(tmp_path: Path, **overrides):
    base = dict(
        _env_file=None,
        automation_enabled=True,
        automation_require_confirmation=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        automation_allowed_programs=["notepad", "calc", "explorer"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    base.update(overrides)
    return load_settings(**base)


def _commands(tmp_path: Path) -> AutomationCommands:
    return AutomationCommands(_settings(tmp_path))


def test_abre_bloco_de_notas_pelo_apelido(tmp_path: Path, monkeypatch) -> None:
    chamadas: list[str] = []

    def fake_open(program: str, policy) -> dict:
        resolved = policy.ensure_program(program)
        chamadas.append(resolved)
        return {"program": resolved, "pid": 10}

    monkeypatch.setattr(chat.processes, "open_program", fake_open)

    resposta = _commands(tmp_path).handle("s1", "abra o bloco de notas")

    assert resposta == "Abri o notepad."
    assert chamadas == ["notepad"]


def test_abre_calculadora_pelo_apelido(tmp_path: Path, monkeypatch) -> None:
    chamadas: list[str] = []

    def fake_open(program: str, policy) -> dict:
        resolved = policy.ensure_program(program)
        chamadas.append(resolved)
        return {"program": resolved, "pid": 11}

    monkeypatch.setattr(chat.processes, "open_program", fake_open)

    resposta = _commands(tmp_path).handle("s1", "abra a calculadora")

    assert resposta == "Abri o calc."
    assert chamadas == ["calc"]


def test_chat_abre_pasta_permitida(tmp_path: Path, monkeypatch) -> None:
    pasta = tmp_path / "auto"
    pasta.mkdir()
    chamadas: list[str] = []
    monkeypatch.setattr(
        chat.files,
        "open_folder",
        lambda path, policy: chamadas.append(path) or {"path": str(pasta)},
    )

    resposta = _commands(tmp_path).handle("s1", "abra a pasta auto")

    assert resposta == f"Abri a pasta {pasta}."
    assert chamadas == ["auto"]


def test_open_folder_usa_abridor_injetado(tmp_path: Path) -> None:
    pasta = tmp_path / "auto" / "sub"
    pasta.mkdir(parents=True)
    policy = SafetyPolicy(_settings(tmp_path))
    abertas: list[str] = []

    result = files.open_folder("auto/sub", policy, opener=abertas.append)

    assert result["action"] == "open_folder"
    assert result["path"] == str(pasta.resolve())
    assert abertas == [str(pasta.resolve())]


def test_open_folder_recusa_pasta_fora_do_permitido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    casa = tmp_path / "home"
    casa.mkdir()
    fora = tmp_path / "fora_do_jarvis"
    fora.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    policy = SafetyPolicy(_settings(tmp_path))

    with pytest.raises(PathNotAllowed):
        files.open_folder(str(fora), policy, opener=lambda _: None)


def test_open_folder_recusa_subpasta_arbitraria_da_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    casa = tmp_path / "home"
    (casa / ".ssh").mkdir(parents=True)
    (casa / "AppData").mkdir()
    (casa / "projeto-pessoal").mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    policy = SafetyPolicy(_settings(tmp_path))

    for pedido in (
        str(casa / ".ssh"),
        str(casa / "AppData"),
        str(casa / "projeto-pessoal"),
        ".ssh",
        "AppData",
        "projeto-pessoal",
    ):
        with pytest.raises(PathNotAllowed):
            files.open_folder(pedido, policy, opener=lambda _: None)


def test_open_folder_aceita_apelido_e_subpasta_do_apelido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    casa = tmp_path / "home"
    projeto = casa / "Downloads" / "projeto"
    projeto.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    policy = SafetyPolicy(_settings(tmp_path))
    abertas: list[str] = []

    result = files.open_folder("downloads/projeto", policy, opener=abertas.append)

    assert result["path"] == str(projeto.resolve())
    assert abertas == [str(projeto.resolve())]
    assert policy.resolve_folder(str(projeto)) == projeto.resolve()
    assert policy.resolve_folder("pasta pessoal") == casa.resolve()


def test_open_folder_apelido_downloads_usa_pasta_do_usuario(tmp_path: Path) -> None:
    policy = SafetyPolicy(_settings(tmp_path))
    downloads = Path.home() / "Downloads"

    if not downloads.is_dir():
        pytest.skip("pasta Downloads não existe nesta máquina")
    assert policy.resolve_folder("downloads") == downloads.resolve()


def test_programas_permitidos_incluem_explorer_por_padrao(tmp_path: Path) -> None:
    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    policy = SafetyPolicy(settings)

    assert policy.ensure_program("explorer") == "explorer"
    assert policy.ensure_program("bloco de notas") == "notepad"
    assert policy.ensure_program("calculadora") == "calc"
