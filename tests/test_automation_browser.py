"""Abertura de sites e download de arquivos (Fase 5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.automation import browser
from jarvis.automation.safety import SafetyPolicy
from jarvis.core.config import load_settings


class _FakeResponse:
    def __init__(self, chunks: list[bytes], length: int | None = None) -> None:
        self._chunks = list(chunks)
        self.headers = {} if length is None else {"Content-Length": str(length)}

    def read(self, size: int = -1) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""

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
    opener = lambda url, timeout=30: _FakeResponse([b"abc", b"def"], length=6)

    result = browser.download_file(
        "https://example.com/a.txt", "a.txt", policy, opener=opener
    )

    assert result["bytes"] == 6
    assert Path(result["path"]).read_bytes() == b"abcdef"


def test_recusa_download_acima_do_limite(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    opener = lambda url, timeout=30: _FakeResponse([b"x" * 11], length=11)

    with pytest.raises(ValueError):
        browser.download_file("https://example.com/a.bin", "a.bin", policy, opener=opener)

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_recusa_nome_com_diretorio(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        browser.download_file(
            "https://example.com/a.txt",
            "sub/a.txt",
            _policy(tmp_path),
            opener=lambda url, timeout=30: _FakeResponse([b"a"]),
        )


def test_recusa_url_com_credenciais(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        browser.open_site(
            "https://user:pass@example.com", _policy(tmp_path), opener=lambda url: True
        )
    with pytest.raises(ValueError):
        browser.download_file(
            "https://user:pass@example.com/a.txt",
            "a.txt",
            _policy(tmp_path),
            opener=lambda url, timeout=30: _FakeResponse([b"a"]),
        )


def test_recusa_esquemas_javascript_e_file(tmp_path: Path) -> None:
    for url in ("javascript:alert(1)", "file:///C:/Windows/win.ini"):
        with pytest.raises(ValueError):
            browser.open_site(url, _policy(tmp_path), opener=lambda target: True)
        with pytest.raises(ValueError):
            browser.download_file(
                url,
                "a.txt",
                _policy(tmp_path),
                opener=lambda target, timeout=30: _FakeResponse([b"a"]),
            )


def test_falha_no_meio_do_download_remove_arquivo_parcial(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    # Sem Content-Length: o limite só é visto depois de escrever a 1a parte.
    opener = lambda url, timeout=30: _FakeResponse([b"abc", b"x" * 20])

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

    with pytest.raises(OSError):
        browser.download_file(
            "https://example.com/a.bin",
            "a.bin",
            policy,
            opener=lambda url, timeout=30: _BrokenResponse(),
        )

    assert not (tmp_path / "auto" / "a.bin").exists()


def test_recusa_host_local(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(browser, "_host_addresses", lambda host: {"127.0.0.1"})

    with pytest.raises(ValueError):
        browser.download_file(
            "http://example.com/a.txt",
            "a.txt",
            _policy(tmp_path),
            opener=lambda url, timeout=30: _FakeResponse([b"a"]),
        )


def test_recusa_host_privado(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(browser, "_host_addresses", lambda host: {"192.168.0.10"})

    with pytest.raises(ValueError):
        browser.download_file(
            "http://example.com/a.txt",
            "a.txt",
            _policy(tmp_path),
            opener=lambda url, timeout=30: _FakeResponse([b"a"]),
        )


def test_recusa_download_que_sobrescreve(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    (tmp_path / "auto").mkdir()
    (tmp_path / "auto" / "a.txt").write_text("antigo", encoding="utf-8")

    with pytest.raises(FileExistsError):
        browser.download_file(
            "https://example.com/a.txt",
            "a.txt",
            policy,
            opener=lambda url, timeout=30: _FakeResponse([b"novo"]),
        )

    assert (tmp_path / "auto" / "a.txt").read_text(encoding="utf-8") == "antigo"
