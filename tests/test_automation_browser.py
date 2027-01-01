"""Abertura de sites e download de arquivos (Fase 5, F71-07)."""

from __future__ import annotations

import io
from pathlib import Path
from urllib.error import HTTPError

import pytest

from jarvis.automation import browser
from jarvis.automation.safety import AutomationDisabled, SafetyPolicy
from jarvis.core.config import load_settings


class _FakeResponse:
    def __init__(
        self,
        chunks: list[bytes],
        length: int | None = None,
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._chunks = list(chunks)
        self.status = status
        self.headers = dict(headers or {})
        if length is not None:
            self.headers["Content-Length"] = str(length)
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    """Evita rede nos testes: todo host resolve para um IP público."""
    monkeypatch.setattr(browser, "_host_addresses", lambda host: {"93.184.216.34"})


def _policy(tmp_path: Path, **overrides) -> SafetyPolicy:
    values = {
        "automation_enabled": True,
        "automation_allowed_dirs": [tmp_path / "auto"],
        "automation_max_download_bytes": 10,
        "database_path": tmp_path / "jarvis.db",
        "log_dir": tmp_path / "logs",
        "data_dir": tmp_path,
    }
    values.update(overrides)
    return SafetyPolicy(load_settings(_env_file=None, **values))


def _opener(response_factory):
    """Opener falso no contrato novo: recebe Request e timeout."""
    calls: list[str] = []

    def opener(request, timeout=30):
        calls.append(request.full_url)
        result = response_factory(request, len(calls))
        if isinstance(result, BaseException):
            raise result
        return result

    return opener, calls


def _http_error(url: str, code: int, headers: dict[str, str]) -> HTTPError:
    return HTTPError(url, code, f"HTTP {code}", headers, io.BytesIO(b""))


def test_abre_site_permitido(tmp_path: Path) -> None:
    opened: list[str] = []

    result = browser.open_site(
        "https://example.com", _policy(tmp_path), opener=lambda url: opened.append(url) or True
    )

    assert result["url"] == "https://example.com"
    assert opened == ["https://example.com"]


def test_recusa_url_sem_http(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        browser.open_site("file:///etc/passwd", _policy(tmp_path), opener=lambda url: True)


def test_baixa_arquivo_para_pasta_permitida(tmp_path: Path) -> None:
    policy = _policy(tmp_path, automation_max_download_bytes=1024)
    opener, calls = _opener(lambda request, n: _FakeResponse([b"abc", b"def"], length=6))

    result = browser.download_file(
        "https://example.com/a.txt", "a.txt", policy, opener=opener
    )

    assert result["bytes"] == 6
    assert result["url"] == "https://example.com/a.txt"
    assert calls == ["https://example.com/a.txt"]
    assert Path(result["path"]).read_bytes() == b"abcdef"


def test_recusa_download_acima_do_limite(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    opener, _ = _opener(lambda request, n: _FakeResponse([b"x" * 11], length=11))

    with pytest.raises(ValueError):
        browser.download_file("https://example.com/a.bin", "a.bin", policy, opener=opener)

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_recusa_nome_com_diretorio(tmp_path: Path) -> None:
    opener, _ = _opener(lambda request, n: _FakeResponse([b"a"]))
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.txt",
            "sub/a.txt",
            _policy(tmp_path),
            opener=opener,
        )


def test_recusa_url_com_credenciais(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        browser.open_site(
            "https://user:pass@example.com", _policy(tmp_path), opener=lambda url: True
        )
    opener, calls = _opener(lambda request, n: _FakeResponse([b"a"]))
    with pytest.raises(ValueError):
        browser.download_file(
            "https://user:pass@example.com/a.txt",
            "a.txt",
            _policy(tmp_path),
            opener=opener,
        )
    assert calls == []


def test_recusa_esquemas_javascript_e_file(tmp_path: Path) -> None:
    for url in ("javascript:alert(1)", "file:///C:/Windows/win.ini"):
        with pytest.raises(ValueError):
            browser.open_site(url, _policy(tmp_path), opener=lambda target: True)
        opener, calls = _opener(lambda request, n: _FakeResponse([b"a"]))
        with pytest.raises(ValueError):
            browser.download_file(
                url,
                "a.txt",
                _policy(tmp_path),
                opener=opener,
            )
        assert calls == []


def test_falha_no_meio_do_download_remove_arquivo_parcial(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    # Sem Content-Length: o limite só é visto depois de escrever a 1a parte.
    opener, _ = _opener(lambda request, n: _FakeResponse([b"abc", b"x" * 20]))

    with pytest.raises(ValueError):
        browser.download_file("https://example.com/a.bin", "a.bin", policy, opener=opener)

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_erro_de_rede_no_download_remove_arquivo_parcial(tmp_path: Path) -> None:
    class _BrokenResponse(_FakeResponse):
        def __init__(self) -> None:
            super().__init__([])
            self._reads = 0

        def read(self, size: int = -1) -> bytes:
            self._reads += 1
            if self._reads == 1:
                return b"abc"
            raise OSError("rede caiu")

    policy = _policy(tmp_path)
    opener, _ = _opener(lambda request, n: _BrokenResponse())

    with pytest.raises(OSError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            policy,
            opener=opener,
        )

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_recusa_host_local(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(browser, "_host_addresses", lambda host: {"127.0.0.1"})
    opener, calls = _opener(lambda request, n: _FakeResponse([b"a"]))

    with pytest.raises(ValueError):
        browser.download_file(
            "http://example.com/a.txt",
            "a.txt",
            _policy(tmp_path),
            opener=opener,
        )
    assert calls == []


def test_recusa_host_privado(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(browser, "_host_addresses", lambda host: {"192.168.0.10"})
    opener, calls = _opener(lambda request, n: _FakeResponse([b"a"]))

    with pytest.raises(ValueError):
        browser.download_file(
            "http://example.com/a.txt",
            "a.txt",
            _policy(tmp_path),
            opener=opener,
        )
    assert calls == []


def test_recusa_download_que_sobrescreve(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    (tmp_path / "auto").mkdir()
    (tmp_path / "auto" / "a.txt").write_text("antigo", encoding="utf-8")
    opener, _ = _opener(lambda request, n: _FakeResponse([b"novo"]))

    with pytest.raises(FileExistsError):
        browser.download_file(
            "https://example.com/a.txt",
            "a.txt",
            policy,
            opener=opener,
        )

    assert (tmp_path / "auto" / "a.txt").read_text(encoding="utf-8") == "antigo"


# ---------------------------------------------------------------------------
# F71-07 - Redirects revalidados
# ---------------------------------------------------------------------------


def test_redirect_publico_absoluto_grava_e_retorna_url_final(tmp_path: Path) -> None:
    policy = _policy(tmp_path, automation_max_download_bytes=1024)

    def factory(request, n):
        if n == 1:
            return _FakeResponse(
                [], status=302, headers={"Location": "https://cdn.example.org/b.bin"}
            )
        return _FakeResponse([b"dados"], length=5)

    opener, calls = _opener(factory)
    result = browser.download_file(
        "https://example.com/a.bin", "b.bin", policy, opener=opener
    )

    assert calls == ["https://example.com/a.bin", "https://cdn.example.org/b.bin"]
    assert result["url"] == "https://cdn.example.org/b.bin"
    assert Path(result["path"]).read_bytes() == b"dados"


def test_redirect_relativo_resolve_contra_url_atual(tmp_path: Path) -> None:
    policy = _policy(tmp_path, automation_max_download_bytes=1024)

    def factory(request, n):
        if n == 1:
            return _FakeResponse(
                [], status=302, headers={"Location": "/arquivo.bin"}
            )
        return _FakeResponse([b"ok"])

    opener, calls = _opener(factory)
    result = browser.download_file(
        "https://example.com/dir/inicio", "arquivo.bin", policy, opener=opener
    )

    assert calls == [
        "https://example.com/dir/inicio",
        "https://example.com/arquivo.bin",
    ]
    assert result["url"] == "https://example.com/arquivo.bin"
    assert Path(result["path"]).read_bytes() == b"ok"


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1/segredo",
        "http://10.0.0.1/segredo",
        "http://172.16.0.1/segredo",
        "http://192.168.1.1/segredo",
        "http://169.254.169.254/latest/meta-data/",
    ],
)
def test_redirect_para_local_ou_privado_recusado_sem_requisitar(
    tmp_path: Path, location: str
) -> None:
    def factory(request, n):
        return _FakeResponse([], status=302, headers={"Location": location})

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert calls == ["https://example.com/a.bin"]
    assert not (tmp_path / "auto" / "a.bin").exists()


def test_redirect_host_que_resolve_para_privado_recusado(tmp_path: Path) -> None:
    def resolver(host: str) -> set[str]:
        return {"10.1.2.3"} if host == "interno.example.org" else {"93.184.216.34"}

    def factory(request, n):
        return _FakeResponse(
            [], status=302, headers={"Location": "https://interno.example.org/x"}
        )

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
            resolver=resolver,
        )

    assert calls == ["https://example.com/a.bin"]
    assert not (tmp_path / "auto" / "a.bin").exists()


@pytest.mark.parametrize(
    "location",
    ["file:///etc/passwd", "ftp://example.com/a.bin", "javascript:alert(1)"],
)
def test_redirect_com_esquema_proibido_recusado(tmp_path: Path, location: str) -> None:
    def factory(request, n):
        return _FakeResponse([], status=302, headers={"Location": location})

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert calls == ["https://example.com/a.bin"]
    assert not (tmp_path / "auto" / "a.bin").exists()


def test_redirect_com_credencial_recusado(tmp_path: Path) -> None:
    def factory(request, n):
        return _FakeResponse(
            [],
            status=302,
            headers={"Location": "https://user:pass@example.org/a.bin"},
        )

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert calls == ["https://example.com/a.bin"]
    assert not (tmp_path / "auto" / "a.bin").exists()


def test_redirect_https_para_http_recusado(tmp_path: Path) -> None:
    def factory(request, n):
        return _FakeResponse(
            [], status=302, headers={"Location": "http://example.org/a.bin"}
        )

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert calls == ["https://example.com/a.bin"]
    assert not (tmp_path / "auto" / "a.bin").exists()


def test_redirect_http_para_https_publico_aceito(tmp_path: Path) -> None:
    policy = _policy(tmp_path, automation_max_download_bytes=1024)

    def factory(request, n):
        if n == 1:
            return _FakeResponse(
                [], status=302, headers={"Location": "https://example.org/a.bin"}
            )
        return _FakeResponse([b"ok"])

    opener, calls = _opener(factory)
    result = browser.download_file(
        "http://example.com/a.bin", "a.bin", policy, opener=opener
    )

    assert calls == ["http://example.com/a.bin", "https://example.org/a.bin"]
    assert result["url"] == "https://example.org/a.bin"


def test_redirect_sem_location_e_erro_sem_arquivo(tmp_path: Path) -> None:
    def factory(request, n):
        return _FakeResponse([], status=302, headers={})

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert calls == ["https://example.com/a.bin"]
    assert not (tmp_path / "auto" / "a.bin").exists()


def test_redirects_demais_e_erro_sem_seguir_o_sexto_salto(tmp_path: Path) -> None:
    def factory(request, n):
        return _FakeResponse(
            [], status=302, headers={"Location": "https://example.com/proximo"}
        )

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    # 1 inicial + 5 saltos permitidos; o sexto redirect não é seguido.
    assert len(calls) == browser.MAX_DOWNLOAD_REDIRECTS + 1
    assert not (tmp_path / "auto" / "a.bin").exists()


def test_redirect_como_httperror_publico_e_seguido(tmp_path: Path) -> None:
    policy = _policy(tmp_path, automation_max_download_bytes=1024)

    def factory(request, n):
        if n == 1:
            return _http_error(
                request.full_url,
                302,
                {"Location": "https://example.org/final.bin"},
            )
        return _FakeResponse([b"ok"])

    opener, calls = _opener(factory)
    result = browser.download_file(
        "https://example.com/a.bin", "a.bin", policy, opener=opener
    )

    assert calls == ["https://example.com/a.bin", "https://example.org/final.bin"]
    assert result["url"] == "https://example.org/final.bin"
    assert Path(result["path"]).read_bytes() == b"ok"


def test_httperror_302_para_local_recusado_sem_requisitar(tmp_path: Path) -> None:
    def factory(request, n):
        return _http_error(
            request.full_url, 302, {"Location": "http://127.0.0.1/segredo"}
        )

    opener, calls = _opener(factory)
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert calls == ["https://example.com/a.bin"]
    assert not (tmp_path / "auto" / "a.bin").exists()


@pytest.mark.parametrize("status", [404, 500])
def test_status_final_nao_2xx_nao_grava(tmp_path: Path, status: int) -> None:
    opener, _ = _opener(lambda request, n: _FakeResponse([b"erro"], status=status))

    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_httperror_final_nao_2xx_nao_grava(tmp_path: Path) -> None:
    opener, _ = _opener(
        lambda request, n: _http_error(request.full_url, 404, {})
    )

    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_content_length_acima_do_limite_recusa_sem_gravar(tmp_path: Path) -> None:
    opener, _ = _opener(lambda request, n: _FakeResponse([b"x"], length=11))

    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert not (tmp_path / "auto" / "a.bin").exists()


@pytest.mark.parametrize("length", ["abc", "-5", ""])
def test_content_length_invalido_recusa_com_erro_estavel(
    tmp_path: Path, length: str
) -> None:
    opener, _ = _opener(
        lambda request, n: _FakeResponse([], headers={"Content-Length": length})
    )

    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_corpo_acima_do_limite_sem_content_length_apaga_parcial(
    tmp_path: Path,
) -> None:
    opener, _ = _opener(lambda request, n: _FakeResponse([b"abc", b"x" * 20]))

    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
        )

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_url_inicial_local_recusada_antes_de_requisitar(tmp_path: Path) -> None:
    def resolver(host: str) -> set[str]:
        return {"127.0.0.1"}

    opener, calls = _opener(lambda request, n: _FakeResponse([b"a"]))
    with pytest.raises(ValueError):
        browser.download_file(
            "https://localhost/a.bin",
            "a.bin",
            _policy(tmp_path),
            opener=opener,
            resolver=resolver,
        )
    assert calls == []


def test_automacao_desligada_recusa_antes_de_resolver_ou_abrir(
    tmp_path: Path,
) -> None:
    def resolver(host: str) -> set[str]:
        raise AssertionError("não deveria resolver")

    opener, calls = _opener(lambda request, n: _FakeResponse([b"a"]))
    with pytest.raises(AutomationDisabled):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            _policy(tmp_path, automation_enabled=False),
            opener=opener,
            resolver=resolver,
        )
    assert calls == []
