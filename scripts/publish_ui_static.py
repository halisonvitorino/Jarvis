"""Publica o build do painel em ``jarvis/ui/static/``.

O painel é servido pelo FastAPI a partir de ``jarvis/ui/static/``, mas o build
do TanStack Start gera só ``.output/public/assets`` e o servidor de SSR. Por
isso três passos manuais eram fáceis de esquecer (e o painel ficava velho):

1. copiar ``.output/public/assets`` e ``_headers``;
2. gerar o ``index.html`` a partir do SSR, para o cliente receber o estado de
   hidratação (``window.$_TSR``) que ele usa ao montar;
3. tirar os scripts inline do HTML, porque a CSP da API só aceita
   ``script-src 'self'``. O conteúdo vai para ``assets/tsr.js``.

Use depois de ``npm run build``::

    python scripts/publish_ui_static.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = PROJECT_ROOT / "jarvis" / "ui" / "tanstack" / ".output"
PUBLIC_DIR = BUILD_DIR / "public"
SERVER_ENTRY = BUILD_DIR / "server" / "index.mjs"
STATIC_DIR = PROJECT_ROOT / "jarvis" / "ui" / "static"

_SSR_SCRIPT = """
const mod = await import(process.argv[2]);
const request = new Request("http://127.0.0.1:8001/");
const context = { waitUntil() {}, passThroughOnException() {} };
process.stdout.write(await (await mod.default.fetch(request, {}, context)).text());
"""


def _render_index_html() -> str:
    """Renderiza a rota inicial pelo SSR e devolve o HTML."""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".mjs", delete=False, encoding="utf-8"
    ) as handle:
        handle.write(_SSR_SCRIPT)
        script_path = handle.name

    try:
        result = subprocess.run(
            ["node", script_path, SERVER_ENTRY.as_uri()],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    finally:
        Path(script_path).unlink(missing_ok=True)

    return result.stdout


def _externalize_inline_scripts(html: str) -> tuple[str, int]:
    """Move os scripts inline para um arquivo, para a CSP aceitar."""
    inline = [
        match.group(1)
        for match in re.finditer(
            r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.DOTALL
        )
    ]
    if not inline:
        return html, 0

    first = True
    chunks: list[str] = []

    def replace(match: re.Match[str]) -> str:
        nonlocal first
        chunks.append(match.group(1))
        if first:
            first = False
            return '<script src="/static/assets/tsr.js"></script>'
        return ""

    html = re.sub(
        r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>",
        replace,
        html,
        flags=re.DOTALL,
    )

    # ``;`` entre os trechos: o HTML não precisa de ``;`` no fim, e sem ele o
    # início do trecho seguinte (``(self.$R=...``) vira uma chamada.
    tsr_path = STATIC_DIR / "assets" / "tsr.js"
    tsr_path.write_text("\n;\n".join(chunks) + "\n", encoding="utf-8")
    return html, len(chunks)


def main() -> int:
    if not PUBLIC_DIR.is_dir() or not SERVER_ENTRY.is_file():
        print("Build ausente: rode `npm run build` em jarvis/ui/tanstack.")
        return 1

    assets_dir = STATIC_DIR / "assets"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    shutil.copytree(PUBLIC_DIR / "assets", assets_dir)

    # O bundle gerado guarda alguns caminhos fixos ``/assets/...`` (por exemplo,
    # o CSS do manifest da rota raiz). O painel é servido em ``/static``, então
    # esses caminhos precisam do prefixo, senão o navegador recebe 404.
    for js_file in assets_dir.glob("*.js"):
        text = js_file.read_text(encoding="utf-8")
        fixed = (
            text.replace("`/assets/", "`/static/assets/")
            .replace('\"/assets/', '\"/static/assets/')
            .replace("'/assets/", "'/static/assets/")
        )
        if fixed != text:
            js_file.write_text(fixed, encoding="utf-8")

    headers = PUBLIC_DIR / "_headers"
    if headers.is_file():
        shutil.copy2(headers, STATIC_DIR / "_headers")

    html = _render_index_html()
    html = (
        html.replace('"/assets/', '"/static/assets/')
        .replace("'/assets/", "'/static/assets/")
        .replace("(/assets/", "(/static/assets/")
    )
    html, count = _externalize_inline_scripts(html)

    index_path = STATIC_DIR / "index.html"
    index_path.write_text(html, encoding="utf-8")

    print(f"Publicado em {STATIC_DIR} ({count} script(s) inline externalizado(s)).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
