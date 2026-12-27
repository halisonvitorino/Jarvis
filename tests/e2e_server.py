"""Servidor dos testes E2E (Playwright).

Duas diferenças em relação a ``uvicorn tests.api_fixtures:create_test_app``:

1. **Aquecimento antes da porta.** O import de ``sentence_transformers`` mais a
   carga do modelo leva cerca de 30 s nesta máquina. Se o servidor aceitar
   conexões antes disso, o primeiro turno de chat estoura o timeout do teste.
   Aqui o aquecimento roda antes de abrir a porta.

2. **Reinício real.** Para o MS-20 (a memória sobrevive ao reinício), o teste
   grava um arquivo de controle. Este processo encerra a instância atual e cria
   outra: novas conexões de banco, novo ``ConversationManager``, nova memória.
   O arquivo ``.done`` avisa o teste que a nova instância está pronta.

Uso (é o ``webServer.command`` do ``playwright.config.ts``)::

    python tests/e2e_server.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from jarvis.memory.memory_manager import warm_up_embeddings  # noqa: E402
from tests.api_fixtures import create_test_app  # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("JARVIS_E2E_PORT", "8001"))

#: Arquivo de controle escrito pelo teste MS-20, relativo à raiz do projeto.
RESTART_REQUEST = Path(
    os.environ.get("JARVIS_E2E_RESTART_FILE", "data/e2e/restart.request")
)
RESTART_DONE = RESTART_REQUEST.with_suffix(".done")

#: Tempo máximo para o teste esperar a nova instância (o MS-20 espera 90 s).
STARTUP_TIMEOUT_SECONDS = 120.0


def _watch_restart(server: uvicorn.Server, triggered: threading.Event) -> None:
    """Pede o encerramento do servidor quando o teste cria o arquivo de controle."""
    while not server.should_exit:
        if RESTART_REQUEST.exists():
            RESTART_REQUEST.unlink(missing_ok=True)
            triggered.set()
            server.should_exit = True
            return
        time.sleep(0.1)


def _watch_started(server: uvicorn.Server, done_file: Path | None) -> None:
    """Grava o arquivo ``.done`` depois que a porta está aceitando conexões."""
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while not server.started and not server.should_exit:
        if time.monotonic() > deadline:
            return
        time.sleep(0.1)
    if server.started and done_file is not None:
        done_file.parent.mkdir(parents=True, exist_ok=True)
        done_file.write_text(f"{time.time()}\n", encoding="ascii")


def _serve(app: object, done_file: Path | None = None) -> bool:
    """Serve uma instância do app. Retorna True quando o teste pediu reinício."""
    # O teste MS-20 pede o reinício com a página aberta. O WebSocket da
    # página continua conectado e, sem prazo, o uvicorn espera essa conexão
    # fechar para sempre. O prazo encerra a instância antiga e libera o reinício.
    config = uvicorn.Config(
        app,
        host=HOST,
        port=PORT,
        log_level="warning",
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)
    triggered = threading.Event()

    threading.Thread(
        target=_watch_restart, args=(server, triggered), daemon=True
    ).start()
    threading.Thread(
        target=_watch_started, args=(server, done_file), daemon=True
    ).start()

    # Sem ``Server.run``: os handlers de sinal só funcionam na thread principal,
    # e este processo é encerrado pelo Playwright quando a execução termina.
    attempt = 0
    while True:
        try:
            asyncio.run(server.serve())
            break
        except SystemExit:
            attempt += 1
            if attempt >= 5:
                raise
            time.sleep(0.5)

    return triggered.is_set()


def main() -> None:
    RESTART_REQUEST.unlink(missing_ok=True)
    RESTART_DONE.unlink(missing_ok=True)

    warm_up_embeddings()
    print(f"e2e server: pronto em http://{HOST}:{PORT}", flush=True)

    generation = 0
    while True:
        # A primeira instância não grava ``.done``: o Playwright espera a URL.
        restarted = _serve(
            create_test_app(), None if generation == 0 else RESTART_DONE
        )
        if not restarted:
            break
        generation += 1
        print(f"e2e server: reinício {generation}", flush=True)


if __name__ == "__main__":
    main()
