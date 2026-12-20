"""Gera o arquivo .env a partir de .env.example, com backup e validação.

O .env.example é a única fonte de verdade da configuração. Este script:

1. Faz backup do .env atual (se existir) na pasta temporária do sistema.
2. Copia o .env.example para .env, sem valores reais.
3. Valida o resultado carregando ``Settings`` (pydantic-settings).

Uso:
    python scripts/setup_env.py            # cria .env se não existir
    python scripts/setup_env.py --force    # recria .env do zero (com backup)
    python scripts/setup_env.py --check    # só valida o .env atual
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = PROJECT_ROOT / ".env.example"
TARGET = PROJECT_ROOT / ".env"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def backup_existing() -> Path | None:
    """Copia o .env atual para a pasta temporária do sistema."""
    if not TARGET.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = Path(tempfile.gettempdir()) / f"jarvis_env_backup_{stamp}.env"
    shutil.copy2(TARGET, backup)
    return backup


def validate_env() -> None:
    """Carrega Settings a partir do .env e falha se a configuração for inválida."""
    from jarvis.core.config import load_settings

    settings = load_settings(_env_file=TARGET)
    print(f"OK: default_provider={settings.default_provider}")
    print(f"OK: provider_order={','.join(settings.provider_order)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera e valida o arquivo .env.")
    parser.add_argument("--force", action="store_true", help="Recria .env do zero.")
    parser.add_argument("--check", action="store_true", help="Só valida o .env atual.")
    args = parser.parse_args()

    if args.check:
        if not TARGET.exists():
            print("ERRO: .env não existe. Rode sem --check para criar.")
            return 1
        validate_env()
        return 0

    if not TEMPLATE.exists():
        print(f"ERRO: template não encontrado: {TEMPLATE}")
        return 1

    if TARGET.exists() and not args.force:
        print("ERRO: .env já existe. Use --force para recriar do zero (com backup).")
        return 1

    backup = backup_existing()
    if backup is not None:
        print(f"Backup do .env anterior: {backup}")

    shutil.copyfile(TEMPLATE, TARGET)
    print(f".env criado a partir de {TEMPLATE.name}")

    validate_env()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
