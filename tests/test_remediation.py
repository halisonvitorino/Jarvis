"""Testes das correções da auditoria corretiva (lotes 1 a 7).

Cobrem: indisponibilidade de provedores (B-05), resiliência da memória (A-04),
memória entre sessões e perfil no prompt (B-01), limiar de relevância (B-02),
limite de sessões com banco cheio (A-05), contrato do Omniroute (B-04),
classificação de erros HTTP (B-03) e a rota de teste fora de dev (N7).

Nenhum teste usa rede, chave real ou ``data/`` do projeto.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.conversation_manager import ConversationManager
from jarvis.brain.session_manager import MAX_SESSIONS, SessionManager
from jarvis.core.config import load_settings
from jarvis.database.connection import open_connection
from jarvis.integrations.ai_client import AllProvidersUnavailableError, NonRetryableError
from jarvis.integrations.gemini_client import GeminiClient, GeminiError
from jarvis.integrations.nvidia_client import NvidiaClient
from jarvis.integrations.ollama_client import OmnirouteClient
from jarvis.integrations.provider_registry import ProviderRegistry
from jarvis.memory.memory_manager import MemoryManager
from jarvis.memory.vector_store import VectorStore, MemoryStoreError
from jarvis.ui.api import create_app


# ----------------------------------------------------------------------
# Dublês
# ----------------------------------------------------------------------
class FakeVectorStore:
    """Índice em memória com filtro real por ``user_id`` e ``session_id``."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add_items(self, ids, embeddings, metadatas, documents=None) -> None:
        for index, item_id in enumerate(ids):
            self.items.append(
                {
                    "id": item_id,
                    "metadata": metadatas[index],
                    "document": (documents or [""])[index],
                }
            )

    def search(
        self,
        query_embedding,
        n_results: int = 5,
        session_id=None,
        user_id=None,
        min_relevance=None,
        timeout=None,
    ) -> dict:
        matches = [
            item
            for item in self.items
            if (not session_id or item["metadata"].get("session_id") == session_id)
            and (not user_id or item["metadata"].get("user_id") == user_id)
        ][:n_results]
        return {"documents": [[item["document"] for item in matches]]}

    def delete_items(self, ids=None, where=None) -> None:
        user_id = (where or {}).get("user_id")
        self.items = [
            item
            for item in self.items
            if user_id and item["metadata"].get("user_id") != user_id
        ]

    def get_all_items(self) -> dict:
        return {"ids": [item["id"] for item in self.items]}


def _memory(
    tmp_path: Path,
    session_manager: SessionManager | None = None,
    user_id: str = "default",
) -> MemoryManager:
    manager = MemoryManager(
        storage_dir=str(tmp_path / "memory"),
        session_manager=session_manager,
        vector_store=FakeVectorStore(),
        user_id=user_id,
    )
    manager._create_embedding = lambda text: [0.1, 0.2, 0.3]  # type: ignore[assignment]
    return manager


def _settings(**overrides: Any) -> Any:
    base = {
        "_env_file": None,
        "default_provider": "gemini",
        "gemini_api_key": "test-key",
        "nvidia_api_key": "test-key",
        "omniroute_api_key": "test-key",
    }
    base.update(overrides)
    return load_settings(**base)


# ----------------------------------------------------------------------
# B-05: todos os provedores indisponíveis
# ----------------------------------------------------------------------
def test_sem_provedor_configurado_levanta_indisponibilidade(tmp_path: Path) -> None:
    registry = ProviderRegistry()
    registry.register(
        "gemini",
        GeminiClient(api_key="", model="gemini-pro"),
        error_type=GeminiError,
        model="gemini-pro",
    )
    manager = ConversationManager(
        settings=_settings(),
        session_manager=SessionManager(database_path=tmp_path / "a.db"),
        memory_manager=_memory(tmp_path),
        registry=registry,
    )
    sessao = manager.create_session("Sem provedor")

    with pytest.raises(AllProvidersUnavailableError):
        manager.chat(sessao.id, "oi")

    assert AllProvidersUnavailableError.__mro__[1].__name__ == "AIClientError"


# ----------------------------------------------------------------------
# A-04: memória vetorial fora do ar não derruba o chat
# ----------------------------------------------------------------------
def test_falha_da_memoria_nao_derruba_o_chat(tmp_path: Path, monkeypatch) -> None:
    memory = _memory(tmp_path)

    def _semantica_quebrada(*args, **kwargs):
        raise MemoryStoreError("chroma fora do ar")

    monkeypatch.setattr(memory, "semantic_search", _semantica_quebrada)
    manager = ConversationManager(
        settings=_settings(),
        session_manager=SessionManager(database_path=tmp_path / "b.db"),
        memory_manager=memory,
    )
    monkeypatch.setattr(
        ConversationManager, "_generate_with_provider", lambda *a, **k: "resposta ok"
    )
    sessao = manager.create_session("Sem vetor")

    resultado = manager.chat(sessao.id, "Estou sem memória?")

    assert resultado["response"] == "resposta ok"


# ----------------------------------------------------------------------
# B-01: memória entre sessões, perfil no prompt e isolamento
# ----------------------------------------------------------------------
def test_memoria_de_outra_sessao_entra_no_prompt(tmp_path: Path, monkeypatch) -> None:
    session_manager = SessionManager(database_path=tmp_path / "c.db")
    memory = _memory(tmp_path, session_manager)
    manager = ConversationManager(
        settings=_settings(), session_manager=session_manager, memory_manager=memory
    )

    capturado: dict[str, str] = {}

    def _fake(self, provider, model, prompt, system_prompt):  # noqa: ANN001
        capturado["prompt"] = prompt
        capturado["system"] = system_prompt
        return "ok"

    monkeypatch.setattr(ConversationManager, "_generate_with_provider", _fake)

    primeira = manager.create_session("A")
    manager.chat(primeira.id, "Meu nome é Carlos")

    segunda = manager.create_session("B")
    manager.chat(segunda.id, "Qual é meu nome?")

    assert "Carlos" in capturado["prompt"]
    assert "Perfil do usuário" in capturado["system"]
    assert "Carlos" in capturado["system"]


def test_memoria_de_outro_usuario_nao_vaza(tmp_path: Path) -> None:
    session_manager = SessionManager(database_path=tmp_path / "d.db")
    vs = FakeVectorStore()
    alice = MemoryManager(
        storage_dir=str(tmp_path / "ma"),
        session_manager=session_manager,
        vector_store=vs,
        user_id="alice",
    )
    bob = MemoryManager(
        storage_dir=str(tmp_path / "mb"),
        session_manager=session_manager,
        vector_store=vs,
        user_id="bob",
    )
    alice._create_embedding = lambda text: [0.1]  # type: ignore[assignment]
    bob._create_embedding = lambda text: [0.1]  # type: ignore[assignment]

    alice.index_message("s1", "user", "segredo da alice")

    assert alice.semantic_search("segredo") == ["segredo da alice"]
    assert bob.semantic_search("segredo") == []


def test_perfil_pode_ser_esquecido(tmp_path: Path) -> None:
    memory = _memory(tmp_path)
    memory.save_user_profile("default", {"nome": ["Carlos"], "preferencias": ["Rust"]})

    memory.forget_profile_field("nome")

    perfil = memory.get_user_profile("default")
    assert "nome" not in perfil
    assert perfil["preferencias"] == ["Rust"]


# ----------------------------------------------------------------------
# B-02: limiar de relevância e embedding injetável
# ----------------------------------------------------------------------
def test_limiar_descarta_resultados_distantes() -> None:
    resultados = {
        "ids": [["a", "b"]],
        "documents": [["perto", "longe"]],
        "distances": [[0.2, 0.9]],
    }

    filtrado = VectorStore._filter_by_relevance(resultados, 0.5)

    assert filtrado["ids"] == [["a"]]
    assert filtrado["documents"] == [["perto"]]


def test_memory_manager_nao_cria_chroma_no_construtor(tmp_path: Path) -> None:
    chroma = tmp_path / "chroma_nao_criado"
    MemoryManager(
        storage_dir=str(tmp_path / "mem"),
        chroma_db_path=str(chroma),
        vector_store=None,
    )

    assert not chroma.exists()


# ----------------------------------------------------------------------
# A-05: banco com mais sessões que o cache
# ----------------------------------------------------------------------
def test_banco_cheio_nao_bloqueia_nova_sessao(tmp_path: Path) -> None:
    db = tmp_path / "cheio.db"
    manager = SessionManager(database_path=db)
    manager.create_session("seed")

    with open_connection(db) as conn:
        for index in range(MAX_SESSIONS + 10):
            conn.execute(
                "INSERT INTO sessions (id, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (
                    f"sessao-{index}",
                    f"Sessão {index}",
                    f"2026-01-01T00:00:{index % 60:02d}.000Z",
                    f"2026-01-01T00:00:{index % 60:02d}.000Z",
                ),
            )
        conn.commit()

    recarregado = SessionManager(database_path=db)
    residentes = recarregado.list_sessions()

    assert len(residentes) <= 50
    assert recarregado.count_persisted_sessions() > MAX_SESSIONS

    nova = recarregado.create_session("Nova conversa")
    assert nova.id

    antiga = recarregado.get_session("sessao-0")
    assert antiga.title == "Sessão 0"


# ----------------------------------------------------------------------
# B-04: contrato do Omniroute (/chat/completions usa messages)
# ----------------------------------------------------------------------
class _Resposta:
    def __init__(self, corpo: bytes) -> None:
        self._corpo = corpo

    def read(self, *args, **kwargs) -> bytes:
        return self._corpo

    def __enter__(self) -> "_Resposta":
        return self

    def __exit__(self, *args) -> bool:
        return False


def test_omniroute_envia_messages(monkeypatch) -> None:
    corpo = {"choices": [{"message": {"content": "ok"}}]}
    capturado: dict[str, Any] = {}

    def _urlopen(req, *args, **kwargs):
        capturado["payload"] = json.loads(req.data)
        capturado["url"] = req.full_url
        return _Resposta(json.dumps(corpo).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    cliente = OmnirouteClient(api_key="chave", base_url="http://127.0.0.1:1/v1")

    assert cliente.generate("oi", system_prompt="seja breve") == "ok"

    payload = capturado["payload"]
    assert "messages" in payload
    assert "prompt" not in payload
    assert payload["messages"][0] == {"role": "system", "content": "seja breve"}
    assert payload["messages"][-1] == {"role": "user", "content": "oi"}
    assert capturado["url"].endswith("/chat/completions")


# ----------------------------------------------------------------------
# B-03: 4xx definitivo não sofre retry
# ----------------------------------------------------------------------
def _http_error(codigo: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://exemplo.invalid/v1/chat/completions",
        codigo,
        "erro",
        None,
        io.BytesIO(b'{"error": "nao autorizado"}'),
    )


@pytest.mark.parametrize("codigo", [400, 401, 403, 422])
def test_4xx_nao_dispara_retry(monkeypatch, codigo: int) -> None:
    chamadas: list[int] = []

    def _urlopen(*args, **kwargs):
        chamadas.append(1)
        raise _http_error(codigo)

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    cliente = NvidiaClient(api_key="chave", model="modelo")

    with pytest.raises(NonRetryableError):
        cliente.generate("oi")

    assert len(chamadas) == 1


# ----------------------------------------------------------------------
# N7: rota de limpeza de testes não existe em produção
# ----------------------------------------------------------------------
def test_rota_de_teste_nao_existe_em_producao(tmp_path: Path, make_client) -> None:
    settings = load_settings(
        _env_file=None,
        environment="prod",
        default_provider="gemini",
        gemini_api_key="chave",
    )
    manager = ConversationManager(
        settings=settings,
        session_manager=SessionManager(database_path=tmp_path / "prod.db"),
        memory_manager=_memory(tmp_path),
    )
    client = make_client(
        create_app(manager=manager, settings=settings, load_tts=False)
    )

    resposta = client.delete("/api/test/sessions")

    assert resposta.status_code == 404
