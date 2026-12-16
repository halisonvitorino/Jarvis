"""Fixtures de API: app real com provedores de IA simulados.

Usado pelos testes de `pytest` (``tests/voice-tests``) e pelo servidor dos testes
Playwright (``playwright.config.ts``), que precisam de respostas determinísticas
sem chave de API e sem rede.

O app é o de produção (``jarvis.ui.api.create_app``); só os clientes de IA são
substituídos. Por isso o ``TestClient`` precisa se apresentar como loopback
(``127.0.0.1``), senão o ``LoopbackClientMiddleware`` responde 403.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.core.config import PROJECT_ROOT, load_settings
from jarvis.ui.api import create_app

# Requisições simuladas como vindas de 127.0.0.1 (passa no TrustedHost e no loopback).
_LOOPBACK_CLIENT = ("127.0.0.1", 50000)

E2E_DATA_DIR = Path(os.environ.get("JARVIS_E2E_DATA", PROJECT_ROOT / "data" / "e2e"))

#: Banco exclusivo dos testes. Os testes apagam sessões a cada caso
#: (``DELETE /api/test/sessions``) e criam conversas de teste: com o caminho
#: padrão isso apagaria as conversas reais e deixaria resíduo em
#: ``data/jarvis.db``. Sobrescreva com ``JARVIS_E2E_DB`` se precisar.
E2E_DATABASE_PATH = Path(
    os.environ.get("JARVIS_E2E_DB", E2E_DATA_DIR / "jarvis-e2e.db")
)

#: Memória de longo prazo e índice vetorial exclusivos dos testes. Os testes
#: gravam nomes e preferências de teste no perfil ``default``: com os caminhos
#: padrão isso contaminava ``data/memory/long_term.json`` e ``data/chroma``.
#: Sobrescreva com ``JARVIS_E2E_MEMORY`` / ``JARVIS_E2E_CHROMA`` se precisar.
E2E_MEMORY_DIR = Path(os.environ.get("JARVIS_E2E_MEMORY", E2E_DATA_DIR / "memory"))
E2E_CHROMA_PATH = Path(os.environ.get("JARVIS_E2E_CHROMA", E2E_DATA_DIR / "chroma"))


class MockProviderClient:
    """Cliente de IA determinístico, no contrato usado por ``ConversationManager``."""

    def __init__(self, default_response: str) -> None:
        self.default_response = default_response
        self.calls: list[dict[str, Any]] = []

    def is_available(self) -> bool:
        return True

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = 2048,
    ) -> str:
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model": model,
                "temperature": temperature,
                "top_p": top_p,
                "max_tokens": max_tokens,
            }
        )
        return _simulate_response(prompt, self.default_response, system_prompt)

    def generate_stream(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = 2048,
    ) -> Iterator[str]:
        """Espelha o padrão de ``AIClient``: um único delta com a resposta inteira."""
        yield self.generate(
            prompt,
            system_prompt=system_prompt,
            model=model,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
        )


def _simulate_response(
    prompt: str, default_response: str, system_prompt: str | None = None
) -> str:
    """Resposta contextual a partir do prompt (que inclui o histórico).

    O ``system_prompt`` é consultado só para o perfil: é por ele que o nome do
    usuário chega ao provedor (``ConversationManager._build_prompt``). Ignorá-lo
    fazia o dublê "esquecer" o nome que o app realmente envia ao modelo.
    """
    prompt_lower = prompt.lower()
    profile_name = None
    if system_prompt:
        profile_match = re.search(r"nome:\s*([^;,\n]+)", system_prompt)
        if profile_match:
            profile_name = profile_match.group(1).strip()

    name_query_patterns = [
        "qual é meu nome",
        "qual e meu nome",
        "como me chamo",
        "meu nome é",
        "what is my name",
        "who am i",
    ]
    is_name_query = any(pattern in prompt_lower for pattern in name_query_patterns)
    name_match = re.search(
        r"user:\s*(?:meu nome é|me chamo|sou o|sou a)\s+([A-Za-zÀ-ÿ]+)",
        prompt,
        re.IGNORECASE,
    )
    user_name = name_match.group(1) if name_match else None

    if is_name_query and user_name:
        return f"Seu nome é {user_name}."
    if is_name_query and profile_name:
        return f"Olá {profile_name}! Como posso ajudar você hoje?"
    if is_name_query:
        return "Não tenho acesso a essa informação. Não sei seu nome."
    # A mensagem que informa o nome recebe uma saudação com esse nome. Isto
    # vale só para a mensagem atual: o perfil lembrado não pode trocar a
    # resposta de uma pergunta comum.
    if user_name:
        return f"Olá {user_name}! Como posso ajudar você hoje?"
    if profile_name and any(
        termo in prompt_lower
        for termo in (
            "preferência",
            "preferencia",
            "perfil",
            "profile",
            "sobre mim",
            "quem sou",
            "meus dados",
        )
    ):
        return f"Olá {profile_name}! Como posso ajudar você hoje?"

    if "Python" in prompt:
        return "Python é uma linguagem de programação versátil e popular."
    if "café" in prompt_lower or "cafe" in prompt_lower:
        return "Você mencionou que gosta de café."
    if "não tenho acesso" in prompt_lower or "nao tenho acesso" in prompt_lower:
        return "Não tenho acesso a informações de outras sessões."
    if "perfil" in prompt_lower or "profile" in prompt_lower:
        return "Seu perfil indica que você gosta de café e programação em Python."
    if "aninhado" in prompt_lower or "nested" in prompt_lower or "complexo" in prompt_lower:
        return "Entendi, dados aninhados complexos podem ser desafiadores."
    if "semanticamente" in prompt_lower or "similar" in prompt_lower:
        return "Encontrei itens semanticamente similares na sua memória."
    if "desenvolvedor" in prompt_lower:
        return "Entendi, você é desenvolvedor."
    if "designer" in prompt_lower:
        return "Entendi, você é designer."
    if "IA" in prompt or "inteligência artificial" in prompt_lower:
        return "Entendi, você trabalha com IA."
    if "curtas" in prompt_lower or "respostas curtas" in prompt_lower:
        return "Entendido, respostas curtas."
    if "código" in prompt_lower or "programação" in prompt_lower:
        return "Entendido, você gosta de programação."

    return default_response


def create_test_manager(provider: str = "gemini") -> ConversationManager:
    """``ConversationManager`` com settings de teste e todos os provedores simulados."""
    settings = load_settings(
        _env_file=None,
        database_path=E2E_DATABASE_PATH,
        memory_dir=E2E_MEMORY_DIR,
        chroma_path=E2E_CHROMA_PATH,
        default_provider=provider,
        gemini_api_key="test-key",
        nvidia_api_key="test-key",
        omniroute_api_key="test-key",
    )
    manager = ConversationManager(settings=settings)
    respostas = {
        "gemini": "Resposta simulada do Gemini",
        "nvidia": "Resposta simulada da NVIDIA",
        "omniroute": "Resposta simulada do Omniroute",
    }
    for provider, resposta in respostas.items():
        anterior = manager.registry.spec(provider)
        manager.registry.register(
            provider,
            MockProviderClient(resposta),
            error_type=anterior.error_type,
            model=anterior.model,
        )
    return manager


def create_test_app(tts: Any = None) -> Any:
    """App de produção apontando para os provedores simulados.

    `load_tts=False` evita carregar o modelo ONNX de voz na inicialização (leva
    mais que o timeout do servidor de testes do Playwright).
    """
    return create_app(manager=create_test_manager(), tts=tts, load_tts=False)


def api_client(tts: Any = None) -> TestClient:
    """``TestClient`` do app de teste, já apresentado como cliente loopback."""
    return TestClient(
        create_test_app(tts=tts),
        base_url="http://127.0.0.1",
        client=_LOOPBACK_CLIENT,
    )
