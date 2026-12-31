"""Verificação manual das integrações externas (Fase 7).

Consulta as rotas locais de integração e, com ``--message``, envia uma
mensagem ao chat. Não imprime segredos e não altera dados externos.

Uso:
    python scripts/check_external_integrations.py
    python scripts/check_external_integrations.py --message "minhas issues no github"
"""

from __future__ import annotations

import argparse
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_BASE_URL = "http://127.0.0.1:8001"
ROUTES = (
    "/api/integrations/status",
    "/api/integrations/github/issues",
    "/api/integrations/calendar/events",
)


def _request(base_url: str, method: str, path: str, body: dict | None = None) -> tuple[int, str]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=30) as response:
            return int(response.status), response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", errors="replace")


def _print_result(label: str, status: int, text: str, elapsed: float) -> None:
    print(f"\n=== {label} ===")
    print(f"HTTP {status} em {elapsed:.2f} s")
    try:
        print(json.dumps(json.loads(text), ensure_ascii=False, indent=2))
    except ValueError:
        print(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica as integrações externas locais.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument(
        "--message",
        default="",
        help="Mensagem de chat para testar (ex.: 'minha agenda').",
    )
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")

    for route in ROUTES:
        started = time.perf_counter()
        try:
            status, text = _request(base_url, "GET", route)
        except URLError as exc:
            print(f"\n=== {route} ===")
            print(f"O servidor não respondeu: {type(exc).__name__}")
            return 1
        _print_result(route, status, text, time.perf_counter() - started)

    if args.message:
        started = time.perf_counter()
        status, text = _request(base_url, "POST", "/api/sessions", {"title": "Teste Fase 7"})
        if status != 200:
            _print_result("POST /api/sessions", status, text, time.perf_counter() - started)
            return 1
        session_id = json.loads(text)["session_id"]
        started = time.perf_counter()
        status, text = _request(
            base_url,
            "POST",
            "/api/chat",
            {"session_id": session_id, "message": args.message},
        )
        _print_result(f"chat: {args.message}", status, text, time.perf_counter() - started)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
