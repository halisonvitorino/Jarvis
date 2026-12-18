"""Container de dependências do JARVIS (C-01).

Uma configuração, um container. ``create_app(settings=...)`` usa esta fábrica
para que banco, memória, provedores e cérebro compartilhem exatamente o mesmo
``Settings`` — nenhum componente cai em ``get_settings()`` global no meio do
caminho.
"""

from __future__ import annotations

from dataclasses import dataclass

from jarvis.automation.chat import AutomationCommands
from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import SessionManager
from jarvis.core.config import Settings
from jarvis.integrations.provider_registry import ProviderRegistry, build_default_registry
from jarvis.memory.memory_manager import MemoryManager


@dataclass(slots=True)
class AppContainer:
    """Dependências de uma instância da aplicação."""

    settings: Settings
    session_manager: SessionManager
    memory_manager: MemoryManager
    registry: ProviderRegistry
    conversation_manager: ConversationManager


def build_container(settings: Settings) -> AppContainer:
    """Monta as dependências a partir de uma única configuração.

    Args:
        settings: Configuração já validada da instância.

    Returns:
        Container com sessões, memória, registro de provedores e cérebro
        apontando para os caminhos e timeouts de ``settings``.
    """
    session_manager = SessionManager(database_path=settings.database_path)
    memory_manager = MemoryManager(
        storage_dir=str(settings.memory_dir),
        chroma_db_path=str(settings.chroma_path),
        session_manager=session_manager,
        min_relevance=settings.memory_min_relevance,
        timeout=settings.memory_search_timeout_seconds,
        embedding_model=settings.embedding_model,
    )
    registry = build_default_registry(settings)
    conversation_manager = ConversationManager(
        session_manager=session_manager,
        settings=settings,
        memory_manager=memory_manager,
        registry=registry,
        command_handler=AutomationCommands(settings),
    )
    return AppContainer(
        settings=settings,
        session_manager=session_manager,
        memory_manager=memory_manager,
        registry=registry,
        conversation_manager=conversation_manager,
    )
