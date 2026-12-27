"""Leitura de páginas e extração de texto (Fase 6)."""

from __future__ import annotations

import pytest

from jarvis.integrations.page_reader import (
    PageReadError,
    PageReader,
    extract_relevant,
    extract_text_from_html,
)

PUBLIC_IP = {"93.184.216.34"}


def _resolve(host: str) -> set[str]:
    """DNS simulado: hosts locais devolvem loopback; os demais, IP público."""
    if host in {"localhost", "127.0.0.1"} or host.startswith("10."):
        return {"127.0.0.1"}
    return set(PUBLIC_IP)


class FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        content_type: str = "text/html; charset=utf-8",
        headers: dict[str, str] | None = None,
    ) -> None:
        self._body = body
        self.status = status
        self.headers = {"Content-Type": content_type}
        if headers:
            self.headers.update(headers)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args) -> None:
        return None

    def read(self, limit: int = -1) -> bytes:
        return self._body[:limit] if limit >= 0 else self._body


def _reader(handler, **kwargs) -> PageReader:
    return PageReader(
        opener=handler,
        resolver=_resolve,
        **kwargs,
    )


def test_extract_text_remove_script_style_e_navegacao() -> None:
    html = (
        "<html><head><title>Artigo de teste</title>"
        "<style>.x{color:red}</style></head>"
        "<body><nav>menu do site</nav>"
        "<script>alert('perigo')</script>"
        "<p>Primeiro parágrafo real.</p>"
        "<footer>rodapé do site</footer></body></html>"
    )

    title, text = extract_text_from_html(html)

    assert title == "Artigo de teste"
    assert "Primeiro parágrafo real." in text
    assert "alert" not in text
    assert "menu do site" not in text
    assert "rodapé do site" not in text
    assert "color:red" not in text


def test_le_pagina_publica_e_respeita_max_chars() -> None:
    long_text = " ".join(f"Frase número {index} do artigo." for index in range(80))
    html = f"<html><head><title>Longa</title></head><body><p>{long_text}</p></body></html>"

    page = _reader(
        lambda request, timeout=8: FakeResponse(html.encode("utf-8")),
        max_chars=120,
    ).read("https://example.com/artigo")

    assert page.url == "https://example.com/artigo"
    assert page.title == "Longa"
    assert len(page.text) <= 120
    assert "Frase número 0" in page.text


def test_respeita_charset_do_cabecalho() -> None:
    html = "<html><body><p>café com pão</p></body></html>"

    page = _reader(
        lambda request, timeout=8: FakeResponse(
            html.encode("latin-1"), content_type="text/html; charset=latin-1"
        )
    ).read("https://example.com/")

    assert "café com pão" in page.text


def test_respeita_charset_com_aspas_no_cabecalho() -> None:
    html = "<html><body><p>ação e coração</p></body></html>"

    page = _reader(
        lambda request, timeout=8: FakeResponse(
            html.encode("latin-1"), content_type='text/html; charset="ISO-8859-1"'
        )
    ).read("https://example.com/")

    assert "ação e coração" in page.text


def test_sem_charset_usa_o_meta() -> None:
    html = (
        '<html><head><meta charset="iso-8859-1"><title>Ação</title></head>'
        "<body><p>Presidência da República</p></body></html>"
    )

    page = _reader(
        lambda request, timeout=8: FakeResponse(
            html.encode("latin-1"), content_type="text/html"
        )
    ).read("https://example.com/")

    assert page.title == "Ação"
    assert "Presidência da República" in page.text


def test_sem_charset_declarado_cai_para_windows_1252() -> None:
    html = (
        "<html><head><title>Constituição</title></head>"
        "<body><p>Presidência da República</p></body></html>"
    )

    page = _reader(
        lambda request, timeout=8: FakeResponse(
            html.encode("latin-1"), content_type="text/html"
        )
    ).read("https://example.com/")

    assert page.title == "Constituição"
    assert "Presidência da República" in page.text


def test_pagina_maior_que_max_bytes_e_cortada() -> None:
    html = "<html><body><p>" + ("a" * 500) + "</p></body></html>"

    page = _reader(
        lambda request, timeout=8: FakeResponse(html.encode("utf-8")),
        max_bytes=40,
        max_chars=400,
    ).read("https://example.com/")

    assert page.text
    assert len(page.text) < 400


def test_tipo_de_conteudo_recusado() -> None:
    reader = _reader(
        lambda request, timeout=8: FakeResponse(
            b"%PDF-1.4", content_type="application/pdf"
        )
    )

    with pytest.raises(PageReadError):
        reader.read("https://example.com/doc.pdf")


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com/a", "https://user:senha@example.com/a", "nao-e-url"],
)
def test_url_invalida_recusada(url: str) -> None:
    reader = _reader(lambda request, timeout=8: FakeResponse(b""))
    with pytest.raises(ValueError):
        reader.read(url)


def test_host_privado_recusado() -> None:
    reader = PageReader(
        opener=lambda request, timeout=8: FakeResponse(b""),
        resolver=lambda host: {"127.0.0.1"},
    )
    with pytest.raises(ValueError):
        reader.read("https://intranet.example.com/")


def test_redirecionamento_para_host_privado_recusado() -> None:
    def handler(request, timeout=8):
        return FakeResponse(
            b"", status=302, headers={"Location": "http://127.0.0.1/admin"}
        )

    with pytest.raises(ValueError):
        _reader(handler).read("https://example.com/")


def test_redirecionamento_valido_e_seguido() -> None:
    calls: list[str] = []

    def handler(request, timeout=8):
        calls.append(request.full_url)
        if len(calls) == 1:
            return FakeResponse(
                b"", status=302, headers={"Location": "https://example.org/final"}
            )
        return FakeResponse(
            b"<html><head><title>Final</title></head><body><p>Conteudo final.</p></body></html>"
        )

    page = _reader(handler).read("https://example.com/inicio")

    assert calls == ["https://example.com/inicio", "https://example.org/final"]
    assert page.url == "https://example.org/final"
    assert "Conteudo final." in page.text


def test_redirecionamentos_demais() -> None:
    def handler(request, timeout=8):
        return FakeResponse(
            b"", status=302, headers={"Location": "https://example.com/proximo"}
        )

    with pytest.raises(PageReadError):
        _reader(handler, max_redirects=2).read("https://example.com/")


def test_falha_de_rede_vira_page_read_error() -> None:
    def handler(request, timeout=8):
        raise OSError("sem rede")

    with pytest.raises(PageReadError):
        _reader(handler).read("https://example.com/")


def test_pagina_sem_texto_util() -> None:
    html = "<html><head><script>var a = 1;</script></head><body></body></html>"
    reader = _reader(
        lambda request, timeout=8: FakeResponse(html.encode("utf-8"))
    )
    with pytest.raises(PageReadError):
        reader.read("https://example.com/")


def test_extract_relevant_escolhe_frases_da_consulta() -> None:
    text = (
        "Notícias gerais do dia.\n"
        "O preço da energia solar caiu 30% neste ano.\n"
        "Outro assunto sem relação.\n"
        "A energia solar cresce no Brasil."
    )

    result = extract_relevant(text, "preço da energia solar", 80)

    assert "energia solar caiu" in result
    assert "Outro assunto" not in result
    assert len(result) <= 80


def test_extract_relevant_usa_inicio_quando_nada_casa() -> None:
    text = "Primeira frase longa do texto. Segunda frase também longa do texto."

    result = extract_relevant(text, "assunto sem relação", 55)

    assert result.startswith("Primeira frase longa")
    assert len(result) <= 55
