"""Fixtures compartilhadas dos testes de API (A-013).

O app real tem dois middlewares de segurança que dependem de metadados da
conexão:

- ``LoopbackClientMiddleware`` recusa com 403 tudo que não vem de loopback;
- ``TrustedHostMiddleware`` aceita ``127.0.0.1``/``localhost``/``::1``.

O ``TestClient`` padrão se apresenta como ``("testclient", 50000)``, o que é
recusado pelo primeiro. Por isso os clientes abaixo declaram o peer e o host
explicitamente.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

LOOPBACK_CLIENT = ("127.0.0.1", 50000)
EXTERNAL_CLIENT = ("10.0.0.7", 50000)


@pytest.fixture
def make_client():
    """Fábrica de ``TestClient`` se passando por conexão local."""

    def _make(app) -> TestClient:
        return TestClient(
            app, base_url="http://127.0.0.1", client=LOOPBACK_CLIENT
        )

    return _make


@pytest.fixture
def make_external_client():
    """Fábrica de ``TestClient`` simulando um cliente fora do loopback."""

    def _make(app) -> TestClient:
        return TestClient(
            app, base_url="http://127.0.0.1", client=EXTERNAL_CLIENT
        )

    return _make
