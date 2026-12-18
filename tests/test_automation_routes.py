"""Rotas HTTP da automação (Fase 5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jarvis.core.config import load_settings
from jarvis.ui import routes_automation
from jarvis.ui.api import create_app

LOOPBACK = ("127.0.0.1", 50000)


def _settings(tmp_path: Path, **overrides):
    values = {
        "automation_enabled": False,
        "automation_allowed_dirs": [tmp_path / "auto"],
        "automation_allowed_programs": ["notepad"],
        "database_path": tmp_path / "jarvis.db",
        "log_dir": tmp_path / "logs",
        "data_dir": tmp_path,
    }
    values.update(overrides)
    return load_settings(_env_file=None, **values)


def _client(tmp_path: Path, **overrides):
    from fastapi.testclient import TestClient

    settings = _settings(tmp_path, **overrides)
    app = create_app(manager=object(), settings=settings, load_tts=False)
    return TestClient(app, base_url="http://127.0.0.1", client=LOOPBACK)


def test_input_sem_pyautogui_da_503(tmp_path: Path, monkeypatch) -> None:
    import sys

    (tmp_path / "auto").mkdir()
    monkeypatch.setitem(sys.modules, "pyautogui", None)
    client = _client(
        tmp_path, automation_enabled=True, automation_input_enabled=True
    )

    resposta = client.post(
        "/api/automation/input",
        json={"action": "move", "x": 1, "y": 2},
    )

    assert resposta.status_code == 503
    assert resposta.json()["error"] == "capability_unavailable"
    # O resto da automação continua funcionando.
    arquivo = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "a.txt", "content": "oi"},
    )
    assert arquivo.status_code == 200


def test_clicks_invalido_da_422(tmp_path: Path) -> None:
    client = _client(
        tmp_path, automation_enabled=True, automation_input_enabled=True
    )

    for clicks in (0, 4):
        resposta = client.post(
            "/api/automation/input",
            json={"action": "click", "x": 1, "y": 2, "clicks": clicks},
        )
        assert resposta.status_code == 422


def test_status_mostra_automacao_desligada(tmp_path: Path) -> None:
    resposta = _client(tmp_path).get("/api/automation/status")

    assert resposta.status_code == 200
    assert resposta.json()["enabled"] is False
    assert resposta.json()["allowed_programs"] == ["notepad"]


def test_acao_recusada_quando_desligada(tmp_path: Path) -> None:
    resposta = _client(tmp_path).post(
        "/api/automation/files", json={"action": "create", "path": "a.txt"}
    )

    assert resposta.status_code == 403
    assert resposta.json()["error"] == "automation_disabled"


def test_cria_arquivo_pela_rota(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "a.txt", "content": "olá"},
    )

    assert resposta.status_code == 200
    assert (tmp_path / "auto" / "a.txt").read_text(encoding="utf-8") == "olá"


def test_caminho_fora_da_pasta_da_422(tmp_path: Path) -> None:
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/files",
        json={"action": "create", "path": str(tmp_path / "fora.txt"), "content": "x"},
    )

    assert resposta.status_code == 422
    assert resposta.json()["error"] == "path_not_allowed"


def test_lista_processos_com_fake(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        routes_automation.processes,
        "list_processes",
        lambda: [{"name": "notepad.exe", "pid": 1}],
    )
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.get("/api/automation/processes")

    assert resposta.status_code == 200
    assert resposta.json() == {"processes": [{"name": "notepad.exe", "pid": 1}]}


def test_controle_de_entrada_desligado_da_403(tmp_path: Path) -> None:
    client = _client(tmp_path, automation_enabled=True)
    resposta = client.post(
        "/api/automation/input",
        json={"action": "move", "x": 1, "y": 2},
    )

    assert resposta.status_code == 403
    assert resposta.json()["error"] == "input_disabled"


def test_clique_sem_coordenadas_da_422(tmp_path: Path) -> None:
    client = _client(
        tmp_path, automation_enabled=True, automation_input_enabled=True
    )

    resposta = client.post("/api/automation/input", json={"action": "click"})

    assert resposta.status_code == 422
    assert resposta.json()["error"] == "invalid_request"


def test_janela_com_backend_falso(tmp_path: Path, monkeypatch) -> None:
    from jarvis.automation import windows

    class _Backend:
        def list_windows(self) -> list[dict[str, Any]]:
            return [{"id": 1, "title": "Teste"}]

        def focus(self, window_id: int) -> None:
            pass

        def move(self, *args: Any) -> None:
            pass

    monkeypatch.setattr(windows, "_get_backend", lambda: _Backend())
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.get("/api/automation/windows")

    assert resposta.status_code == 200
    assert resposta.json() == {"windows": [{"id": 1, "title": "Teste"}]}


def test_exclusao_sem_confirmacao_da_400(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    (tmp_path / "auto" / "a.txt").write_text("x", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/files", json={"action": "delete", "path": "a.txt"}
    )

    assert resposta.status_code == 400
    assert resposta.json()["error"] == "confirmation_required"
