"""Rotas HTTP da automação (Fase 5) e autenticação local (F71-05)."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis.core.config import load_settings
from jarvis.ui import routes_automation
from jarvis.ui.api import create_app

LOOPBACK = ("127.0.0.1", 50000)
#: Token falso de teste (não é credencial real), longo o bastante para o schema.
TOKEN = "local-test-token-" + "x" * 32
TOKEN_HEADER = "X-JARVIS-Automation-Token"


def _settings(tmp_path: Path, **overrides):
    values = {
        "automation_enabled": False,
        "automation_token": TOKEN,
        "automation_allowed_dirs": [tmp_path / "auto"],
        "automation_allowed_programs": ["notepad"],
        "database_path": tmp_path / "jarvis.db",
        "log_dir": tmp_path / "logs",
        "data_dir": tmp_path,
    }
    values.update(overrides)
    return load_settings(_env_file=None, **values)


def _client(tmp_path: Path, **overrides):
    settings = _settings(tmp_path, **overrides)
    app = create_app(manager=object(), settings=settings, load_tts=False)
    return TestClient(app, base_url="http://127.0.0.1", client=LOOPBACK)


def _headers(token: str | None = TOKEN, **extra: str) -> dict[str, str]:
    headers = dict(extra)
    if token is not None:
        headers[TOKEN_HEADER] = token
    return headers


def _router_client(tmp_path: Path, clock, **overrides):
    settings = _settings(tmp_path, **overrides)
    app = FastAPI()
    app.include_router(build_router(settings, clock=clock))
    return TestClient(app, base_url="http://127.0.0.1", client=LOOPBACK)


build_router = routes_automation.build_automation_router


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
        headers=_headers(),
    )

    assert resposta.status_code == 503
    assert resposta.json()["error"] == "capability_unavailable"
    # O resto da automação continua funcionando.
    arquivo = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "a.txt", "content": "oi"},
        headers=_headers(),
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
            headers=_headers(),
        )
        assert resposta.status_code == 422


def test_status_mostra_automacao_desligada(tmp_path: Path) -> None:
    resposta = _client(tmp_path).get(
        "/api/automation/status", headers=_headers()
    )

    assert resposta.status_code == 200
    assert resposta.json()["enabled"] is False
    assert resposta.json()["allowed_programs"] == ["notepad"]


def test_acao_recusada_quando_desligada(tmp_path: Path) -> None:
    resposta = _client(tmp_path).post(
        "/api/automation/files",
        json={"action": "create", "path": "a.txt"},
        headers=_headers(),
    )

    assert resposta.status_code == 403
    assert resposta.json()["error"] == "automation_disabled"


def test_cria_arquivo_pela_rota(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "a.txt", "content": "olá"},
        headers=_headers(),
    )

    assert resposta.status_code == 200
    assert (tmp_path / "auto" / "a.txt").read_text(encoding="utf-8") == "olá"


def test_caminho_fora_da_pasta_da_422(tmp_path: Path) -> None:
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/files",
        json={"action": "create", "path": str(tmp_path / "fora.txt"), "content": "x"},
        headers=_headers(),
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

    resposta = client.get("/api/automation/processes", headers=_headers())

    assert resposta.status_code == 200
    assert resposta.json() == {"processes": [{"name": "notepad.exe", "pid": 1}]}


def test_controle_de_entrada_desligado_da_403(tmp_path: Path) -> None:
    client = _client(tmp_path, automation_enabled=True)
    resposta = client.post(
        "/api/automation/input",
        json={"action": "move", "x": 1, "y": 2},
        headers=_headers(),
    )

    assert resposta.status_code == 403
    assert resposta.json()["error"] == "input_disabled"


def test_clique_sem_coordenadas_da_422(tmp_path: Path) -> None:
    client = _client(
        tmp_path, automation_enabled=True, automation_input_enabled=True
    )

    resposta = client.post(
        "/api/automation/input", json={"action": "click"}, headers=_headers()
    )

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

    resposta = client.get("/api/automation/windows", headers=_headers())

    assert resposta.status_code == 200
    assert resposta.json() == {"windows": [{"id": 1, "title": "Teste"}]}


def test_exclusao_sem_confirmacao_da_409_com_token(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    (tmp_path / "auto" / "a.txt").write_text("x", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/files",
        json={"action": "delete", "path": "a.txt"},
        headers=_headers(),
    )

    assert resposta.status_code == 409
    body = resposta.json()
    assert body["error"] == "confirmation_required"
    assert body["expires_in_seconds"] == 60
    assert body["confirmation_token"]
    assert (tmp_path / "auto" / "a.txt").exists()


# ---------------------------------------------------------------------------
# Autenticação local (F71-05)
# ---------------------------------------------------------------------------


def test_sem_token_configurado_da_503_e_nao_executa(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    (tmp_path / "auto" / "a.txt").write_text("x", encoding="utf-8")
    client = _client(
        tmp_path, automation_enabled=True, automation_token=""
    )

    status = client.get("/api/automation/status", headers=_headers())
    assert status.status_code == 503
    assert status.json()["error"] == "automation_token_not_configured"
    assert "allowed_programs" not in status.json()

    # Mesmo com automação desligada, falha fechado e não expõe status.
    desligado = _client(tmp_path, automation_token="")
    assert desligado.get("/api/automation/status").status_code == 503

    criar = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "novo.txt", "content": "x"},
        headers=_headers(),
    )
    assert criar.status_code == 503
    assert not (tmp_path / "auto" / "novo.txt").exists()

    apagar = client.post(
        "/api/automation/files",
        json={"action": "delete", "path": "a.txt"},
        headers=_headers(),
    )
    assert apagar.status_code == 503
    assert (tmp_path / "auto" / "a.txt").exists()


def test_token_ausente_ou_errado_da_401_sem_vazar_status(
    tmp_path: Path,
) -> None:
    (tmp_path / "auto").mkdir()
    (tmp_path / "auto" / "a.txt").write_text("x", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    for headers in (_headers(token=None), _headers(token="errado")):
        status = client.get("/api/automation/status", headers=headers)
        assert status.status_code == 401
        assert status.json()["error"] == "automation_unauthorized"
        assert "allowed_programs" not in status.json()
        assert TOKEN not in status.text

    criar = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "novo.txt", "content": "x"},
        headers=_headers(token=None),
    )
    assert criar.status_code == 401
    assert not (tmp_path / "auto" / "novo.txt").exists()

    apagar = client.post(
        "/api/automation/files",
        json={"action": "delete", "path": "a.txt"},
        headers=_headers(token="errado"),
    )
    assert apagar.status_code == 401
    assert (tmp_path / "auto" / "a.txt").exists()

    # Token não é aceito por query string.
    query = client.get(f"/api/automation/status?token={TOKEN}")
    assert query.status_code == 401


def test_token_correto_funciona_e_acao_desligada_mantem_403(
    tmp_path: Path,
) -> None:
    (tmp_path / "auto").mkdir()
    client = _client(tmp_path, automation_enabled=True)

    assert client.get("/api/automation/status", headers=_headers()).status_code == 200
    criar = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "ok.txt", "content": "x"},
        headers=_headers(),
    )
    assert criar.status_code == 200

    desligado = _client(tmp_path, automation_enabled=False)
    status = desligado.get("/api/automation/status", headers=_headers())
    assert status.status_code == 200
    assert status.json()["enabled"] is False
    acao = desligado.post(
        "/api/automation/files",
        json={"action": "create", "path": "outro.txt", "content": "x"},
        headers=_headers(),
    )
    assert acao.status_code == 403
    assert acao.json()["error"] == "automation_disabled"


def test_origem_externa_recusada_mesmo_com_token(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    client = _client(tmp_path, automation_enabled=True)

    externa = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "evil.txt", "content": "x"},
        headers=_headers(Origin="https://evil.example"),
    )
    assert externa.status_code == 403
    assert externa.json()["error"] == "automation_origin_forbidden"
    assert not (tmp_path / "auto" / "evil.txt").exists()

    parecida = client.get(
        "/api/automation/status",
        headers=_headers(Origin="http://localhost.evil.com"),
    )
    assert parecida.status_code == 403
    assert parecida.json()["error"] == "automation_origin_forbidden"

    referer_externo = client.get(
        "/api/automation/status",
        headers=_headers(Referer="https://evil.example/pagina"),
    )
    assert referer_externo.status_code == 403
    assert referer_externo.json()["error"] == "automation_origin_forbidden"


def test_origem_local_e_sem_origem_funcionam(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    client = _client(tmp_path, automation_enabled=True)

    for origem in (
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "https://[::1]:8443",
    ):
        resposta = client.get(
            "/api/automation/status", headers=_headers(Origin=origem)
        )
        assert resposta.status_code == 200, origem

    sem_origem = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "sem.txt", "content": "x"},
        headers=_headers(),
    )
    assert sem_origem.status_code == 200

    com_referer = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "ref.txt", "content": "x"},
        headers=_headers(Referer="http://localhost:5173/painel"),
    )
    assert com_referer.status_code == 200


def test_sec_fetch_site_cross_site_recusado(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "x.txt", "content": "x"},
        headers=_headers(
            Origin="http://localhost:5173", **{"Sec-Fetch-Site": "cross-site"}
        ),
    )
    assert resposta.status_code == 403
    assert resposta.json()["error"] == "automation_origin_forbidden"
    assert not (tmp_path / "auto" / "x.txt").exists()


def test_confirm_true_antigo_rejeitado(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    (tmp_path / "auto" / "a.txt").write_text("x", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    arquivo = client.post(
        "/api/automation/files",
        json={"action": "delete", "path": "a.txt", "confirm": True},
        headers=_headers(),
    )
    assert arquivo.status_code == 422
    assert (tmp_path / "auto" / "a.txt").exists()

    processo = client.post(
        "/api/automation/processes/close",
        json={"pid": 1234, "confirm": True},
        headers=_headers(),
    )
    assert processo.status_code == 422


def test_delete_em_dois_passos(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    alvo = tmp_path / "auto" / "a.txt"
    alvo.write_text("x", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    payload = {"action": "delete", "path": "a.txt"}
    primeiro = client.post("/api/automation/files", json=payload, headers=_headers())
    assert primeiro.status_code == 409
    token = primeiro.json()["confirmation_token"]
    assert alvo.exists()

    segundo = client.post(
        "/api/automation/files",
        json={**payload, "confirmation_token": token},
        headers=_headers(),
    )
    assert segundo.status_code == 200
    assert not alvo.exists()
    assert token not in segundo.text


def test_close_process_em_dois_passos(tmp_path: Path, monkeypatch) -> None:
    chamadas: list[tuple[int, bool]] = []
    validados: list[int] = []

    def fake_validate(pid: int, policy, **kwargs) -> dict:
        validados.append(pid)
        return {"pid": pid, "program": "notepad"}

    def fake_close(pid: int, policy, confirm: bool = False) -> dict:
        chamadas.append((pid, confirm))
        return {"action": "close", "pid": pid, "program": "notepad"}

    monkeypatch.setattr(
        routes_automation.processes, "validate_close_target", fake_validate
    )
    monkeypatch.setattr(routes_automation.processes, "close_program", fake_close)
    client = _client(tmp_path, automation_enabled=True)

    payload = {"pid": 4321}
    primeiro = client.post(
        "/api/automation/processes/close", json=payload, headers=_headers()
    )
    assert primeiro.status_code == 409
    token = primeiro.json()["confirmation_token"]
    assert chamadas == []
    assert validados == [4321]

    segundo = client.post(
        "/api/automation/processes/close",
        json={**payload, "confirmation_token": token},
        headers=_headers(),
    )
    assert segundo.status_code == 200
    assert chamadas == [(4321, True)]
    assert validados == [4321, 4321]


def test_close_process_fora_da_allowlist_nao_recebe_token(
    tmp_path: Path, monkeypatch
) -> None:
    chamadas: list[int] = []

    def fake_validate(pid: int, policy, **kwargs) -> dict:
        raise routes_automation.ProgramNotAllowed(
            "Programa 'powershell.exe' não permitido."
        )

    def fake_close(pid: int, policy, confirm: bool = False) -> dict:
        chamadas.append(pid)
        return {"action": "close", "pid": pid, "program": "notepad"}

    monkeypatch.setattr(
        routes_automation.processes, "validate_close_target", fake_validate
    )
    monkeypatch.setattr(routes_automation.processes, "close_program", fake_close)
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/processes/close",
        json={"pid": 4321},
        headers=_headers(),
    )

    assert resposta.status_code == 422
    assert resposta.json()["error"] == "program_not_allowed"
    assert "confirmation_token" not in resposta.json()
    assert chamadas == []


def test_close_process_nome_mudou_entre_passos_recusa_sem_kill(
    tmp_path: Path, monkeypatch
) -> None:
    nomes = iter(["notepad.exe", "notepad.exe", "notepad.exe", "calc.exe"])

    def fake_resolve(pid, run=None):
        name = next(nomes)
        return {"name": name, "pid": pid}

    monkeypatch.setattr(routes_automation.processes, "_resolve_process", fake_resolve)
    monkeypatch.setattr(routes_automation.processes, "_is_windows", lambda: True)
    client = _client(
        tmp_path,
        automation_enabled=True,
        automation_allowed_programs=["notepad", "calc"],
    )

    payload = {"pid": 4321}
    primeiro = client.post(
        "/api/automation/processes/close", json=payload, headers=_headers()
    )
    assert primeiro.status_code == 409
    token = primeiro.json()["confirmation_token"]

    segundo = client.post(
        "/api/automation/processes/close",
        json={**payload, "confirmation_token": token},
        headers=_headers(),
    )

    assert segundo.status_code == 422
    assert segundo.json()["error"] == "invalid_request"


def test_close_process_pid_inexistente_nao_recebe_token(
    tmp_path: Path, monkeypatch
) -> None:
    chamadas: list[int] = []

    def fake_validate(pid: int, policy, **kwargs) -> dict:
        raise ValueError(f"O processo de PID {pid} não existe.")

    def fake_close(pid: int, policy, confirm: bool = False) -> dict:
        chamadas.append(pid)
        return {"pid": pid}

    monkeypatch.setattr(
        routes_automation.processes, "validate_close_target", fake_validate
    )
    monkeypatch.setattr(routes_automation.processes, "close_program", fake_close)
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/processes/close",
        json={"pid": 4321},
        headers=_headers(),
    )

    assert resposta.status_code == 422
    assert resposta.json()["error"] == "invalid_request"
    assert "confirmation_token" not in resposta.json()
    assert chamadas == []


def test_overwrite_em_dois_passos(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    existente = tmp_path / "auto" / "a.txt"
    existente.write_text("antigo", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    payload = {
        "action": "create",
        "path": "a.txt",
        "content": "novo",
        "overwrite": True,
    }
    primeiro = client.post("/api/automation/files", json=payload, headers=_headers())
    assert primeiro.status_code == 409
    assert existente.read_text(encoding="utf-8") == "antigo"
    token = primeiro.json()["confirmation_token"]

    segundo = client.post(
        "/api/automation/files",
        json={**payload, "confirmation_token": token},
        headers=_headers(),
    )
    assert segundo.status_code == 200
    assert existente.read_text(encoding="utf-8") == "novo"

    # Destino inexistente com overwrite não pede confirmação.
    inexistente = client.post(
        "/api/automation/files",
        json={
            "action": "create",
            "path": "novo.txt",
            "content": "x",
            "overwrite": True,
        },
        headers=_headers(),
    )
    assert inexistente.status_code == 200

    # Sem overwrite, destino existente mantém erro de arquivo existente.
    sem_overwrite = client.post(
        "/api/automation/files",
        json={"action": "create", "path": "a.txt", "content": "x"},
        headers=_headers(),
    )
    assert sem_overwrite.status_code == 422
    assert sem_overwrite.json()["error"] == "file_error"
    assert "confirmation_token" not in sem_overwrite.json()


def test_token_vinculado_ao_payload(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    a = tmp_path / "auto" / "a.txt"
    b = tmp_path / "auto" / "b.txt"
    a.write_text("a", encoding="utf-8")
    b.write_text("b", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    primeiro = client.post(
        "/api/automation/files",
        json={"action": "delete", "path": "a.txt"},
        headers=_headers(),
    )
    token = primeiro.json()["confirmation_token"]

    errado = client.post(
        "/api/automation/files",
        json={
            "action": "delete",
            "path": "b.txt",
            "confirmation_token": token,
        },
        headers=_headers(),
    )
    assert errado.status_code == 409
    assert b.exists()
    assert a.exists()


def test_token_reutilizado_nao_executa_de_novo(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    alvo = tmp_path / "auto" / "a.txt"
    alvo.write_text("x", encoding="utf-8")
    client = _client(tmp_path, automation_enabled=True)

    payload = {"action": "delete", "path": "a.txt"}
    token = client.post(
        "/api/automation/files", json=payload, headers=_headers()
    ).json()["confirmation_token"]
    assert (
        client.post(
            "/api/automation/files",
            json={**payload, "confirmation_token": token},
            headers=_headers(),
        ).status_code
        == 200
    )
    alvo.write_text("recriado", encoding="utf-8")

    replay = client.post(
        "/api/automation/files",
        json={**payload, "confirmation_token": token},
        headers=_headers(),
    )
    assert replay.status_code == 409
    assert alvo.exists()


def test_token_expirado_nao_executa(tmp_path: Path) -> None:
    (tmp_path / "auto").mkdir()
    alvo = tmp_path / "auto" / "a.txt"
    alvo.write_text("x", encoding="utf-8")
    agora = [1000.0]
    client = _router_client(tmp_path, lambda: agora[0], automation_enabled=True)

    payload = {"action": "delete", "path": "a.txt"}
    primeiro = client.post("/api/automation/files", json=payload, headers=_headers())
    assert primeiro.status_code == 409
    token = primeiro.json()["confirmation_token"]

    agora[0] += 61.0
    segundo = client.post(
        "/api/automation/files",
        json={**payload, "confirmation_token": token},
        headers=_headers(),
    )
    assert segundo.status_code == 409
    assert alvo.exists()


def test_confirmacao_desligada_executa_sem_token_de_confirmacao(
    tmp_path: Path,
) -> None:
    (tmp_path / "auto").mkdir()
    alvo = tmp_path / "auto" / "a.txt"
    alvo.write_text("x", encoding="utf-8")
    client = _client(
        tmp_path,
        automation_enabled=True,
        automation_require_confirmation=False,
    )

    resposta = client.post(
        "/api/automation/files",
        json={"action": "delete", "path": "a.txt"},
        headers=_headers(),
    )
    assert resposta.status_code == 200
    assert not alvo.exists()

    # Sem token local continua recusado.
    sem_token = _client(
        tmp_path,
        automation_enabled=True,
        automation_require_confirmation=False,
        automation_token="",
    )
    recusado = sem_token.post(
        "/api/automation/files",
        json={"action": "delete", "path": "a.txt"},
        headers=_headers(),
    )
    assert recusado.status_code == 503


def test_segredos_nao_vazam_em_status_erro_log_ou_evento(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from jarvis.database.migrator import run_migrations

    (tmp_path / "auto").mkdir()
    alvo = tmp_path / "auto" / "a.txt"
    alvo.write_text("x", encoding="utf-8")
    run_migrations(tmp_path / "jarvis.db")
    client = _client(tmp_path, automation_enabled=True)

    with caplog.at_level(logging.DEBUG):
        status = client.get("/api/automation/status", headers=_headers())
        assert TOKEN not in status.text

        nao_autorizado = client.get(
            "/api/automation/status", headers=_headers(token="errado")
        )
        assert TOKEN not in nao_autorizado.text

        primeiro = client.post(
            "/api/automation/files",
            json={"action": "delete", "path": "a.txt"},
            headers=_headers(),
        )
        token_confirmacao = primeiro.json()["confirmation_token"]
        assert token_confirmacao != TOKEN
        assert TOKEN not in primeiro.text

        segundo = client.post(
            "/api/automation/files",
            json={"action": "delete", "path": "a.txt", "confirmation_token": token_confirmacao},
            headers=_headers(),
        )
        assert segundo.status_code == 200
        assert token_confirmacao not in segundo.text
        assert TOKEN not in segundo.text

    texto_log = "\n".join(record.getMessage() for record in caplog.records)
    assert TOKEN not in texto_log
    assert token_confirmacao not in texto_log

    conexao = sqlite3.connect(tmp_path / "jarvis.db")
    try:
        linhas = conexao.execute("SELECT message FROM system_events").fetchall()
    finally:
        conexao.close()
    detalhes = " ".join(str(linha[0]) for linha in linhas)
    assert TOKEN not in detalhes
    assert token_confirmacao not in detalhes


def test_abrir_programa_com_args_da_422_sem_executar(
    tmp_path: Path, monkeypatch
) -> None:
    chamadas: list[str] = []

    def fake_open(program: str, policy) -> dict:
        chamadas.append(program)
        return {"action": "open", "program": program, "pid": 1}

    monkeypatch.setattr(routes_automation.processes, "open_program", fake_open)
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/processes/open",
        json={"program": "notepad", "args": ["--evil"]},
        headers=_headers(),
    )

    assert resposta.status_code == 422
    assert chamadas == []


def test_abrir_programa_sem_args(tmp_path: Path, monkeypatch) -> None:
    chamadas: list[str] = []

    def fake_open(program: str, policy) -> dict:
        chamadas.append(program)
        return {"action": "open", "program": program, "pid": 1}

    monkeypatch.setattr(routes_automation.processes, "open_program", fake_open)
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/processes/open",
        json={"program": "notepad"},
        headers=_headers(),
    )

    assert resposta.status_code == 200
    assert resposta.json() == {"action": "open", "program": "notepad", "pid": 1}
    assert chamadas == ["notepad"]


def test_abrir_programa_fora_da_lista_da_422(tmp_path: Path, monkeypatch) -> None:
    def proibido(*args, **kwargs):
        raise AssertionError("não deveria procurar executável")

    monkeypatch.setattr(routes_automation.processes, "_find_executable", proibido)
    client = _client(tmp_path, automation_enabled=True)

    resposta = client.post(
        "/api/automation/processes/open",
        json={"program": "powershell"},
        headers=_headers(),
    )

    assert resposta.status_code == 422
    assert resposta.json()["error"] == "program_not_allowed"
