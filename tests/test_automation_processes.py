"""Listagem, abertura e fechamento de programas (Fase 5)."""

from __future__ import annotations

import inspect
import os
import signal
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.automation import processes
from jarvis.automation.safety import (
    AutomationDisabled,
    CapabilityUnavailable,
    ConfirmationRequired,
    ProgramNotAllowed,
    SafetyPolicy,
)
from jarvis.core.config import load_settings


def _policy(tmp_path: Path, programs: list[str] | None = None) -> SafetyPolicy:
    settings = load_settings(
        _env_file=None,
        automation_enabled=True,
        automation_allowed_dirs=[tmp_path / "auto"],
        automation_allowed_programs=programs or ["notepad"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    return SafetyPolicy(settings)


def _run(stdout: str, returncode: int = 0):
    def runner(*args, **kwargs):
        return SimpleNamespace(stdout=stdout, returncode=returncode)

    return runner


def test_lista_processos_do_tasklist() -> None:
    runner = _run('"notepad.exe","1234","Console","1","10.000 K"\n')

    assert processes._tasklist(runner) == [{"name": "notepad.exe", "pid": 1234}]


def test_lista_processos_do_ps() -> None:
    runner = _run("  1234 notepad\n  5678 bash\n")

    assert processes._ps(runner) == [
        {"name": "notepad", "pid": 1234},
        {"name": "bash", "pid": 5678},
    ]


def test_lista_recusa_limite_invalido() -> None:
    with pytest.raises(ValueError):
        processes.list_processes(limit=0)


def test_abre_programa_permitido(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path)
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    monkeypatch.setattr(processes.shutil, "which", lambda name: f"/bin/{name}")
    chamadas: list[list[str]] = []

    def launcher(command: list[str]):
        chamadas.append(command)
        return SimpleNamespace(pid=42)

    result = processes.open_program("notepad", policy, launcher=launcher)

    assert result == {"action": "open", "program": "notepad", "pid": 42}
    assert chamadas == [["/bin/notepad"]]


def test_nao_abre_programa_fora_da_lista(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ProgramNotAllowed):
        processes.open_program("powershell", policy)


def test_no_windows_ignora_binario_sem_extensao(monkeypatch) -> None:
    """O ``notepad`` do Git Bash não é um executável Win32 válido."""

    def fake_which(name: str) -> str | None:
        if name == "notepad":
            return "C:/Git/usr/bin/notepad"
        if name == "notepad.exe":
            return "C:/Windows/System32/notepad.exe"
        return None

    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    monkeypatch.setattr(processes.shutil, "which", fake_which)

    assert processes._find_executable("notepad") == "C:/Windows/System32/notepad.exe"


def test_abre_programa_inexistente(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path)
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    monkeypatch.setattr(processes.shutil, "which", lambda name: None)

    with pytest.raises(CapabilityUnavailable):
        processes.open_program("notepad", policy)


def test_nao_abre_programa_com_caminho(tmp_path: Path) -> None:
    policy = _policy(tmp_path)

    with pytest.raises(ProgramNotAllowed):
        processes.open_program("sub/notepad", policy)
    with pytest.raises(ProgramNotAllowed):
        processes.open_program("C:\\tmp\\notepad", policy)


def _close_runner(
    names: list[str | None],
    *,
    pid: int = 1234,
    kill_returncode: int = 0,
):
    """Runner falso para consulta exata por PID e fechamento.

    ``names`` é a sequência de nomes respondida por cada consulta de PID;
    ``None`` simula PID ausente. Respostas além do fim repetem o último item.
    """
    state: dict[str, object] = {"index": 0, "calls": []}

    def runner(command, **kwargs):
        calls = state["calls"]
        assert isinstance(calls, list)
        calls.append(list(command))
        if command[0] == "tasklist":
            index = int(state["index"])
            state["index"] = index + 1
            name = names[min(index, len(names) - 1)]
            if name is None:
                return SimpleNamespace(
                    stdout=(
                        "INFO: No tasks are running which match the "
                        "specified criteria.\n"
                    ),
                    returncode=0,
                )
            return SimpleNamespace(
                stdout=f'"{name}","{pid}","Console","1","10.000 K"\n',
                returncode=0,
            )
        if command[0] == "ps":
            index = int(state["index"])
            state["index"] = index + 1
            name = names[min(index, len(names) - 1)]
            if name is None:
                return SimpleNamespace(stdout="", returncode=1)
            return SimpleNamespace(stdout=f"{name}\n", returncode=0)
        if command[0] == "taskkill":
            return SimpleNamespace(stdout="", returncode=kill_returncode)
        raise AssertionError(f"comando inesperado: {command}")

    return runner, state


def _kill_calls(state: dict[str, object]) -> list[list[str]]:
    calls = state["calls"]
    assert isinstance(calls, list)
    return [c for c in calls if c and c[0] == "taskkill"]


def test_fecha_processo_permitido_retorna_programa_e_pid(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["notepad.exe", "notepad.exe"])

    result = processes.close_program(1234, policy, confirm=True, run=runner)

    assert result == {"action": "close", "pid": 1234, "program": "notepad"}
    assert len(_kill_calls(state)) == 1


def test_nao_fecha_processo_fora_da_allowlist(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["powershell.exe", "powershell.exe"])

    with pytest.raises(ProgramNotAllowed):
        processes.close_program(1234, policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_nao_fecha_pid_inexistente(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner([None])

    with pytest.raises(ValueError):
        processes.close_program(1234, policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_nao_fecha_o_proprio_jarvis(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["notepad.exe"])

    with pytest.raises(ValueError):
        processes.close_program(os.getpid(), policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_nao_fecha_o_processo_pai(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    parent = os.getppid()
    if parent in (0, os.getpid()):
        pytest.skip("Sem processo pai válido neste ambiente")
    runner, state = _close_runner(["notepad.exe"])

    with pytest.raises(ValueError):
        processes.close_program(parent, policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_nao_fecha_pid_do_nucleo_do_windows(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["notepad.exe"])

    with pytest.raises(ValueError):
        processes.close_program(4, policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_fecha_processo_sem_confirmacao(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["notepad.exe"])

    with pytest.raises(ConfirmationRequired):
        processes.close_program(1234, policy, run=runner)
    assert _kill_calls(state) == []


def test_automacao_desligada_recusa_fechar_sem_consultar(
    tmp_path: Path, monkeypatch
) -> None:
    from jarvis.automation.safety import AutomationDisabled

    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    settings = load_settings(
        _env_file=None,
        automation_enabled=False,
        automation_allowed_dirs=[tmp_path / "auto"],
        automation_allowed_programs=["notepad"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    policy = SafetyPolicy(settings)
    runner, state = _close_runner(["notepad.exe"])

    with pytest.raises(AutomationDisabled):
        processes.close_program(1234, policy, confirm=True, run=runner)
    assert state["calls"] == []


@pytest.mark.parametrize("nome", ["evil.bat", "evil.cmd"])
def test_nao_fecha_processo_com_nome_de_script(
    tmp_path: Path, monkeypatch, nome: str
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path, ["notepad", "evil"])
    runner, state = _close_runner([nome, nome])

    with pytest.raises(ProgramNotAllowed):
        processes.close_program(1234, policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_allowlist_com_extensao_aceita_processo_com_extensao(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path, ["notepad.exe"])
    runner, _ = _close_runner(["notepad.exe", "notepad.exe"])

    result = processes.close_program(1234, policy, confirm=True, run=runner)

    assert result["program"] == "notepad"


def test_allowlist_sem_extensao_aceita_processo_com_caixa_e_extensao(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path, ["notepad"])
    runner, _ = _close_runner(["Notepad.EXE", "Notepad.EXE"])

    result = processes.close_program(1234, policy, confirm=True, run=runner)

    assert result["program"] == "notepad"


def test_pid_reutilizado_com_outro_nome_e_recusado(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path, ["notepad", "calc"])
    runner, state = _close_runner(["notepad.exe", "calc.exe"])

    with pytest.raises(ValueError):
        processes.close_program(1234, policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_processo_some_na_revalidacao_e_recusado(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["notepad.exe", None])

    with pytest.raises(ValueError):
        processes.close_program(1234, policy, confirm=True, run=runner)
    assert _kill_calls(state) == []


def test_windows_fecha_sem_arvore(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["notepad.exe", "notepad.exe"])

    processes.close_program(1234, policy, confirm=True, run=runner)

    assert _kill_calls(state) == [["taskkill", "/PID", "1234", "/F"]]
    assert "/T" not in _kill_calls(state)[0]


def test_unix_envia_sinal_so_para_o_pid_validado(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    policy = _policy(tmp_path)
    runner, state = _close_runner(["notepad", "notepad"])
    enviados: list[tuple[int, int]] = []
    monkeypatch.setattr(
        processes.os, "kill", lambda pid, sig: enviados.append((pid, sig))
    )

    result = processes.close_program(1234, policy, confirm=True, run=runner)

    assert result == {"action": "close", "pid": 1234, "program": "notepad"}
    assert enviados == [(1234, signal.SIGTERM)]
    assert not _kill_calls(state)


def test_falha_de_consulta_nao_vira_pid_inexistente(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    chamadas: list[list[str]] = []

    def failing(command, **kwargs):
        chamadas.append(list(command))
        if command[0] == "tasklist":
            return SimpleNamespace(stdout="", returncode=1)
        return SimpleNamespace(stdout="", returncode=0)

    with pytest.raises(CapabilityUnavailable):
        processes.close_program(1234, policy, confirm=True, run=failing)
    assert not [c for c in chamadas if c[0] == "taskkill"]


def test_falha_de_comando_de_consulta_vira_capability_unavailable(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)

    def failing(command, **kwargs):
        raise OSError("tasklist sumiu")

    with pytest.raises(CapabilityUnavailable):
        processes.close_program(1234, policy, confirm=True, run=failing)


def test_taskkill_falha_com_processo_vivo_da_erro_estavel(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, state = _close_runner(
        ["notepad.exe", "notepad.exe", "notepad.exe"], kill_returncode=1
    )

    with pytest.raises(CapabilityUnavailable):
        processes.close_program(1234, policy, confirm=True, run=runner)
    assert len(_kill_calls(state)) == 1


def test_taskkill_falha_com_processo_ausente_e_tratado_como_fechado(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    policy = _policy(tmp_path)
    runner, _ = _close_runner(
        ["notepad.exe", "notepad.exe", None], kill_returncode=1
    )

    result = processes.close_program(1234, policy, confirm=True, run=runner)

    assert result == {"action": "close", "pid": 1234, "program": "notepad"}


def test_open_program_nao_aceita_args(tmp_path: Path) -> None:
    """A assinatura interna não tem mais o parâmetro ``args`` (F71-06)."""
    policy = _policy(tmp_path)

    assert "args" not in inspect.signature(processes.open_program).parameters
    with pytest.raises(TypeError):
        processes.open_program("notepad", policy, args=["--evil"])  # type: ignore[call-arg]


def test_launcher_recebe_apenas_o_executavel(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path)
    monkeypatch.setattr(processes, "_is_windows", lambda: True)

    def fake_which(name: str) -> str | None:
        if name == "notepad.exe":
            return "C:/Windows/System32/notepad.exe"
        return None

    monkeypatch.setattr(processes.shutil, "which", fake_which)
    chamadas: list[list[str]] = []

    def launcher(command: list[str]):
        chamadas.append(command)
        return SimpleNamespace(pid=7)

    result = processes.open_program("notepad", policy, launcher=launcher)

    assert result == {"action": "open", "program": "notepad", "pid": 7}
    assert chamadas == [["C:/Windows/System32/notepad.exe"]]


def test_windows_encontra_com_quando_nao_ha_exe(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path, ["programa"])
    monkeypatch.setattr(processes, "_is_windows", lambda: True)

    def fake_which(name: str) -> str | None:
        if name == "programa.com":
            return "C:/bin/programa.com"
        return None

    monkeypatch.setattr(processes.shutil, "which", fake_which)
    chamadas: list[list[str]] = []

    def launcher(command: list[str]):
        chamadas.append(command)
        return SimpleNamespace(pid=9)

    result = processes.open_program("programa", policy, launcher=launcher)

    assert result["pid"] == 9
    assert chamadas == [["C:/bin/programa.com"]]


@pytest.mark.parametrize("ext", [".bat", ".cmd"])
def test_windows_nao_encontra_script_no_path(
    tmp_path: Path, monkeypatch, ext: str
) -> None:
    policy = _policy(tmp_path, ["tool"])
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    procurados: list[str] = []
    chamadas: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        procurados.append(name)
        if name.lower().startswith("tool"):
            return f"C:/bin/tool{ext}"
        return None

    monkeypatch.setattr(processes.shutil, "which", fake_which)

    with pytest.raises(CapabilityUnavailable):
        processes.open_program("tool", policy, launcher=lambda c: chamadas.append(c))

    assert chamadas == []
    assert all(not name.lower().endswith((".bat", ".cmd")) for name in procurados)


@pytest.mark.parametrize("ext", [".bat", ".cmd", ".ps1"])
def test_resultado_com_extensao_errada_e_recusado(
    tmp_path: Path, monkeypatch, ext: str
) -> None:
    policy = _policy(tmp_path, ["tool"])
    monkeypatch.setattr(processes, "_is_windows", lambda: True)
    monkeypatch.setattr(processes.shutil, "which", lambda name: f"C:/bin/tool{ext}")
    chamadas: list[list[str]] = []

    def launcher(command: list[str]):
        chamadas.append(command)
        return SimpleNamespace(pid=1)

    with pytest.raises(CapabilityUnavailable):
        processes.open_program("tool", policy, launcher=launcher)
    assert chamadas == []


@pytest.mark.parametrize("ext", [".bat", ".cmd", ".ps1", ".vbs", ".js", ".sh"])
def test_fora_do_windows_recusa_resultado_script(monkeypatch, ext: str) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    monkeypatch.setattr(processes.shutil, "which", lambda name: f"/bin/{name}{ext}")

    assert processes._find_executable("tool") is None


def test_fora_do_windows_aceita_executavel_sem_extensao(monkeypatch) -> None:
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    monkeypatch.setattr(processes.shutil, "which", lambda name: f"/bin/{name}")

    assert processes._find_executable("tool") == "/bin/tool"


def test_automacao_desligada_recusa_antes_de_procurar(
    tmp_path: Path, monkeypatch
) -> None:
    from jarvis.automation.safety import AutomationDisabled

    settings = load_settings(
        _env_file=None,
        automation_enabled=False,
        automation_allowed_dirs=[tmp_path / "auto"],
        automation_allowed_programs=["notepad"],
        database_path=tmp_path / "jarvis.db",
        log_dir=tmp_path / "logs",
        data_dir=tmp_path,
    )
    policy = SafetyPolicy(settings)

    def proibido(*args, **kwargs):
        raise AssertionError("não deveria procurar nem lançar")

    monkeypatch.setattr(processes, "_find_executable", proibido)

    with pytest.raises(AutomationDisabled):
        processes.open_program("notepad", policy, launcher=proibido)


def test_launcher_oserror_mantem_erro_estavel(tmp_path: Path, monkeypatch) -> None:
    policy = _policy(tmp_path)
    monkeypatch.setattr(processes, "_is_windows", lambda: False)
    monkeypatch.setattr(processes.shutil, "which", lambda name: f"/bin/{name}")

    def launcher(command: list[str]):
        raise OSError("falhou")

    with pytest.raises(
        CapabilityUnavailable, match="Não foi possível abrir o programa: notepad"
    ):
        processes.open_program("notepad", policy, launcher=launcher)
