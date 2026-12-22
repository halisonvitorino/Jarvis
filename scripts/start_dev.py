"""Sobe o JARVIS em desenvolvimento: backend (8001) e frontend (8080).

Um comando só, sem ajustar porta nem URL:

    python scripts/start_dev.py

O frontend de desenvolvimento lê `jarvis/ui/tanstack/.env.development`, que já
aponta para o backend em 127.0.0.1:8001. Pare com Ctrl+C.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "jarvis" / "ui" / "tanstack"
HOST = "127.0.0.1"
BACKEND_PORT = 8001
FRONTEND_PORT = 8080


def _stream(prefix: str, process: subprocess.Popen[str]) -> None:
    """Repassa a saída de um processo com prefixo, até ele terminar."""
    assert process.stdout is not None
    for line in process.stdout:
        print(f"[{prefix}] {line.rstrip()}", flush=True)


def main() -> int:
    npm = shutil.which("npm")
    if npm is None:
        print("npm não encontrado no PATH. Instale o Node.js.", file=sys.stderr)
        return 1

    backend = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "jarvis.ui.api:app",
            "--host",
            HOST,
            "--port",
            str(BACKEND_PORT),
        ],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    frontend = subprocess.Popen(
        [npm, "run", "dev"],
        cwd=FRONTEND,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    threading.Thread(target=_stream, args=("back", backend), daemon=True).start()
    threading.Thread(target=_stream, args=("front", frontend), daemon=True).start()

    print(f"JARVIS: painel http://{HOST}:{FRONTEND_PORT} | API http://{HOST}:{BACKEND_PORT}")
    print("Pare com Ctrl+C.")

    try:
        while True:
            for name, process in (("backend", backend), ("frontend", frontend)):
                code = process.poll()
                if code is not None:
                    print(f"{name} terminou com código {code}.")
                    return code
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nEncerrando…")
        return 0
    finally:
        for process in (backend, frontend):
            if process.poll() is None:
                process.terminate()
        for process in (backend, frontend):
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    sys.exit(main())
