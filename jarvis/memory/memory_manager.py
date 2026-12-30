"""
J.A.R.V.I.S Memory Manager

Gerencia a integração entre o sistema de memória e o ConversationManager.
Coordena memória de curto/longo prazo, perfis de usuário e busca de histórico.

Princípios ASD-STE100:
- Código direto e claro, sem ambiguidade
- Modular: cada responsabilidade tem sua classe/exceção
- Testável: métodos puros com entradas/saídas explícitas
- Logado: todas as operações críticas têm logging
- Substituível: pode ser trocado por implementação mais avançada sem alterar ConversationManager

Contratos importantes:
- O histórico é do SQLite (``SessionManager``); o vetor é índice derivado.
- O armazenamento vetorial é injetável e criado sob demanda (N1/N2).
- Nenhum texto de conversa vai para o log (D-04).
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from threading import Lock
from typing import Any, List, Optional
from uuid import uuid4

from jarvis.core.config import get_settings
from jarvis.memory import MemoryStore
from jarvis.memory.knowledge_base import KnowledgeBase
from jarvis.memory.vector_store import MemorySearchTimeout, MemoryStoreError, VectorStore

logger = logging.getLogger(__name__)

# Chave única do perfil de longo prazo. O perfil é do usuário, não da sessão:
# gravar por ``session_id`` fazia cada sessão nova "esquecer" o nome (A-008) e
# desfazia a consolidação feita por ``scripts/reconcile_memory.py``.
PROFILE_KEY = "default"

#: Campos do perfil que entram no contexto do modelo, em ordem de prioridade.
PROFILE_CONTEXT_FIELDS = ("nome", "preferencias")
#: Limite de caracteres do bloco de perfil enviado ao modelo (B-01).
PROFILE_CONTEXT_MAX_CHARS = 600

#: Origem das descobertas de pesquisa web no índice vetorial (Fase 6).
DISCOVERY_ORIGIN = "web"
#: Sessão lógica das descobertas no armazenamento de memória JSON.
DISCOVERY_SESSION = "web_discoveries"
#: Teto do resumo guardado em uma descoberta.
MAX_DISCOVERY_SUMMARY_CHARS = 2000

#: Origem das entradas da base de conhecimento no indice vetorial.
KNOWLEDGE_ORIGIN = "knowledge"
#: Sessao logica da base de conhecimento no indice vetorial.
KNOWLEDGE_SESSION = "knowledge_base"
#: Teto do bloco da base de conhecimento enviado ao modelo.
KNOWLEDGE_CONTEXT_MAX_CHARS = 600

#: Modelo de embeddings padrão: multilíngue (384 dimensões), bom em português.
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
# Embedding models loaded lazily to avoid heavy import at startup.
# The import of ``sentence_transformers`` takes about 25 s on Windows. The lock
# keeps two threads from loading a model at the same time.
_embedding_models: dict[str, Any] = {}
_embedding_model_lock = Lock()


def _load_embedding_model(model_name: Optional[str] = None) -> Any:
    """Return the embedding model, loading it one time per model name.

    Args:
        model_name: Nome do modelo em ``sentence-transformers``. Sem ele, usa
            o padrão multilíngue de :data:`DEFAULT_EMBEDDING_MODEL`.

    Returns:
        The ``SentenceTransformer`` instance for the chosen model.

    Raises:
        RuntimeError: If ``sentence-transformers`` is not installed.
    """
    name = model_name or DEFAULT_EMBEDDING_MODEL
    cached = _embedding_models.get(name)
    if cached is not None:
        return cached

    with _embedding_model_lock:
        cached = _embedding_models.get(name)
        if cached is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                logger.error("sentence-transformers not installed: %s", exc)
                raise RuntimeError(
                    "sentence-transformers is required for real embeddings. "
                    "Install with: pip install sentence-transformers"
                ) from exc

            cached = SentenceTransformer(name)
            _embedding_models[name] = cached
            logger.info("Embedding model '%s' loaded", name)

    return cached


def warm_up_embeddings(model_name: Optional[str] = None) -> bool:
    """Load the embedding model before the first chat turn.

    The import of ``sentence_transformers`` plus the model load takes about
    30 s on Windows. This cost was paid inside the first ``semantic_search``,
    so the first delta of ``/ws/chat`` waited for it. Call this function in a
    background thread at server startup to move the cost out of the turn.

    Returns:
        True when the model is ready, False when loading failed.
    """
    start = time.perf_counter()
    try:
        _load_embedding_model(model_name)
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning("Embedding warm-up failed: %s", type(exc).__name__)
        return False

    logger.info("Embedding warm-up finished in %.1f s", time.perf_counter() - start)
    return True


_DISCOVERY_DOCUMENT = re.compile(
    r"^Descoberta web \((?P<saved_at>[^)]*)\) — (?P<query>.*?): (?P<body>.*)$"
)


def _parse_discovery_document(document: str) -> tuple[str, str, str] | None:
    """Separa consulta, resumo e fontes do texto gravado por ``save_discovery``."""
    match = _DISCOVERY_DOCUMENT.match(str(document or ""))
    if match is None:
        return None
    query = match.group("query").strip()
    body = match.group("body")
    summary, separator, sources = body.rpartition(" Fontes: ")
    if not separator:
        summary, sources = body, ""
    summary = summary.strip()
    if not query or not summary:
        return None
    return query, summary, sources.strip()


class MemoryManager:
    """Facade for MemoryStore integration with ConversationManager."""

    def __init__(
        self,
        storage_dir: Optional[str] = None,
        chroma_db_path: Optional[str] = None,
        session_manager: Any = None,
        vector_store: Optional[VectorStore] = None,
        *,
        user_id: str = PROFILE_KEY,
        min_relevance: Optional[float] = None,
        timeout: Optional[float] = None,
        embedding_model: Optional[str] = None,
    ) -> None:
        self.memory = MemoryStore(storage_dir)
        self.knowledge = KnowledgeBase(self.memory.storage_dir)
        # Injeção explícita: o caminho vem da configuração do app (C-01/N1).
        self.chroma_db_path = chroma_db_path
        self._vector_store = vector_store
        self.session_manager = session_manager
        self.user_id = str(user_id)
        self.min_relevance = min_relevance
        self.timeout = timeout
        self.embedding_model = (
            embedding_model
            or get_settings().embedding_model
            or DEFAULT_EMBEDDING_MODEL
        )
        logger.info(
            "MemoryManager initialized with storage at %s (vector store %s)",
            self.memory.storage_dir,
            "injetado" if vector_store is not None else "sob demanda",
        )

    # ------------------------------------------------------------------
    # Armazenamento vetorial
    # ------------------------------------------------------------------
    @property
    def vs(self) -> VectorStore:
        """VectorStore do gerenciador, criado na primeira leitura (N2).

        Raises:
            MemoryStoreError: Se o ChromaDB não puder ser inicializado.
        """
        if self._vector_store is None:
            path = self.chroma_db_path or str(get_settings().chroma_path)
            try:
                self._vector_store = VectorStore(storage_dir=path)
            except Exception as exc:  # pylint: disable=broad-except
                raise MemoryStoreError(
                    f"Falha ao abrir o armazenamento vetorial ({type(exc).__name__})."
                ) from exc
        self._sync_embedding_model(self._vector_store)
        return self._vector_store

    def sync_embedding_index(self) -> int:
        """Carrega o modelo atual e garante que o índice vetorial usa esse modelo.

        Reindexa a coleção se o modelo mudou (B-02). Chamado no warm-up do app
        para tirar a reindexação do primeiro turno de chat.
        """
        return int(self.vs.count())

    def _sync_embedding_model(self, store: VectorStore) -> None:
        """Reindexa o índice quando o modelo mudou ou os vetores não são normalizados.

        O limiar de relevância compara distâncias de vetores normalizados. Um
        índice antigo, gravado com vetores sem normalização, é reindexado uma
        vez e marcado com ``embeddings_normalized`` (B-02).
        """
        get_model = getattr(store, "get_embedding_model", None)
        set_model = getattr(store, "set_embedding_model", None)
        update = getattr(store, "update_embeddings", None)
        if get_model is None or set_model is None or update is None:
            return
        current = get_model()
        is_normalized = getattr(store, "embeddings_normalized", None)
        not_normalized = callable(is_normalized) and not is_normalized()
        if current == self.embedding_model and not not_normalized:
            return
        mark_normalized = getattr(store, "mark_embeddings_normalized", None)
        items = store.get_all_items()
        ids = list(items.get("ids") or [])
        if not ids:
            set_model(self.embedding_model)
            if callable(mark_normalized):
                mark_normalized()
            return
        documents = [str(doc or "") for doc in (items.get("documents") or [])]
        if len(documents) != len(ids):
            raise MemoryStoreError(
                "Índice vetorial inconsistente para reindexar (B-02)."
            )
        embeddings = self._create_embeddings(documents)
        update(ids, embeddings)
        set_model(self.embedding_model)
        if callable(mark_normalized):
            mark_normalized()
        logger.info(
            "Índice vetorial reindexado: %d itens (%s -> %s)",
            len(ids),
            current or "desconhecido",
            self.embedding_model,
        )

    @vs.setter
    def vs(self, value: VectorStore) -> None:
        """Permite substituir o armazenamento (testes e implementações novas)."""
        self._vector_store = value

    # ------------------------------------------------------------------
    # Histórico (SQLite)
    # ------------------------------------------------------------------
    def update_session_memory(self, session_id: str, role: str, content: str) -> dict[str, str]:
        """[legacy] Indexa uma mensagem no vetor.

        Deprecated: o histórico é persistido apenas pelo ``SessionManager``. Este
        método não grava mais em ``short_term.json`` (A-006); use
        :meth:`index_message`.
        """
        return self.index_message(session_id, role, content)

    def index_message(self, session_id: str, role: str, content: str) -> dict[str, str]:
        """Indexa uma mensagem no vetor sem gravar histórico em JSON.

        O histórico fica no SQLite (``SessionManager``); o vetor é um índice
        derivado e reconstruível. Falha de embedding não derruba o chat.

        Args:
            session_id: Unique session identifier
            role: Message role ('user', 'assistant', 'system')
            content: Message content

        Returns:
            dict with role and content that was offered for indexing
        """
        entry = {"role": role, "content": content}
        try:
            embedding = self._create_embedding(content)
            self.vs.add_items(
                ids=[str(uuid4())],
                embeddings=[embedding],
                metadatas=[
                    {
                        "session_id": str(session_id),
                        "role": role,
                        "user_id": self.user_id,
                    }
                ],
                documents=[content],
            )
            logger.debug("Message indexed for session %s", session_id)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Falha ao indexar mensagem da sessão %s (histórico segue no SQLite): %s",
                session_id,
                type(exc).__name__,
            )
        return entry

    def _history(self, session_id: str) -> list[Any]:
        """Mensagens da sessão vindas do SQLite (fonte de verdade)."""
        if self.session_manager is None:
            return []
        try:
            return list(self.session_manager.get_messages(str(session_id)))
        except KeyError:
            return []

    def recall_session(self, session_id: str) -> list[str]:
        """Retrieve all message contents for a session.

        Args:
            session_id: Unique session identifier

        Returns:
            List of message contents in chronological order
        """
        try:
            contents = [str(message.content) for message in self._history(session_id)]
            logger.debug("Recalled %d messages for session %s", len(contents), session_id)
            return contents
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "Failed to recall memory for session %s: %s", session_id, type(exc).__name__
            )
            raise

    def search_history(self, session_id: str, query: str) -> list[str]:
        """Search session history for a query string.

        Args:
            session_id: Unique session identifier
            query: Search query (plain text)

        Returns:
            List of matching message contents
        """
        try:
            query_lower = str(query).strip().lower()
            if not query_lower:
                return []
            results = [
                str(message.content)
                for message in self._history(session_id)
                if query_lower in str(message.content).lower()
            ]
            logger.debug(
                "Found %d history matches in session %s", len(results), session_id
            )
            return results
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "Failed to search history for session %s: %s", session_id, type(exc).__name__
            )
            raise

    def get_all_context(self, session_id: str) -> str:
        """Get full context summary for a session.

        Args:
            session_id: Unique session identifier

        Returns:
            Newline-joined string of "role: content" entries
        """
        try:
            summary = "\n".join(
                f"{message.role}: {message.content}"
                for message in self._history(session_id)
            )
            logger.debug("Generated context summary for session %s", session_id)
            return summary
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "Failed to get context for session %s: %s", session_id, type(exc).__name__
            )
            raise

    # ------------------------------------------------------------------
    # Perfil de longo prazo
    # ------------------------------------------------------------------
    def save_user_profile(
        self, profile_name: str = PROFILE_KEY, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Persist user profile data under the single long-term profile.

        Args:
            profile_name: Identifier for the profile (defaults to ``PROFILE_KEY``)
            payload: Dictionary of profile attributes

        Returns:
            Merged profile dictionary
        """
        payload = payload or {}
        try:
            profile = self.memory.save_profile(profile_name, payload)
            logger.info("User profile '%s' saved with %d keys", profile_name, len(payload))
            return profile
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "Failed to save user profile '%s': %s", profile_name, type(exc).__name__
            )
            raise

    def get_user_profile(self, profile_name: str = PROFILE_KEY) -> dict[str, Any]:
        """Retrieve the long-term user profile.

        Args:
            profile_name: Identifier for the profile (defaults to ``PROFILE_KEY``)

        Returns:
            Profile dictionary (empty if not found)
        """
        try:
            profile = self.memory.get_profile(profile_name)
            logger.debug("Retrieved profile '%s' with %d keys", profile_name, len(profile))
            return profile
        except Exception as exc:  # pylint: disable=broad-except
            logger.error(
                "Failed to retrieve user profile '%s': %s", profile_name, type(exc).__name__
            )
            raise

    def forget_profile_field(
        self, field: str, profile_name: str = PROFILE_KEY
    ) -> dict[str, Any]:
        """Remove um campo do perfil para o usuário corrigir o que foi aprendido.

        Args:
            field: Campo a remover (ex.: ``nome``, ``preferencias``).
            profile_name: Identificador do perfil.

        Returns:
            Perfil resultante.
        """
        profile = self.memory.remove_profile_field(profile_name, field)
        logger.info("Profile field '%s' removed from '%s'", field, profile_name)
        return profile

    def forget_all_memories(self) -> int:
        """Apaga o índice vetorial e a base de conhecimento do usuário.

        Devolve quantos itens existiam no índice. O histórico do SQLite não é
        apagado: ele pertence ao ``SessionManager`` e só é removido por uma
        ação explícita da sessão.
        """
        try:
            items = self.vs
            existing = items.get_all_items() if hasattr(items, "get_all_items") else {}
            total = len((existing.get("ids") or []))
            delete = getattr(items, "delete_items", None)
            if delete is not None:
                delete(where={"user_id": self.user_id})
            self.knowledge.clear()
            return total
        except MemoryStoreError:
            raise
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                f"Falha ao apagar a memória vetorial ({type(exc).__name__})."
            ) from exc

    def profile_context(self, max_chars: int = PROFILE_CONTEXT_MAX_CHARS) -> str:
        """Resumo curto do perfil para entrar no contexto do modelo (B-01).

        Só os campos conhecidos entram. O texto é cortado em ``max_chars`` para
        não consumir o orçamento de contexto.
        """
        try:
            profile = self.get_user_profile(self.user_id)
        except Exception:  # pylint: disable=broad-except
            return ""

        parts: list[str] = []
        for field in PROFILE_CONTEXT_FIELDS:
            value = profile.get(field)
            if not value:
                continue
            if isinstance(value, list):
                text = ", ".join(str(item) for item in value if item)
            else:
                text = str(value)
            if text:
                parts.append(f"{field}: {text}")

        if not parts:
            return ""
        return "; ".join(parts)[:max_chars]

    # ------------------------------------------------------------------
    # Busca semântica
    # ------------------------------------------------------------------
    def semantic_search(
        self,
        query: str,
        n_results: int = 5,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> List[str]:
        """Search memory for semantically similar items.

        Uses ChromaDB vector store with real embeddings to find items matching
        the query concept. Returns the actual content of matching memories.

        Sem ``session_id`` a busca alcança todas as sessões do mesmo usuário
        (B-01); ``user_id`` mantém o isolamento entre usuários.

        Args:
            query: Search query text
            n_results: Number of results to return (default: 5)
            session_id: Optional session ID to isolate memory search per session
            user_id: Optional user ID to isolate memory search per user

        Returns:
            List of matching message contents sorted by relevance

        Raises:
            MemoryStoreError: Falha de embedding, timeout ou ChromaDB.
        """
        try:
            embedding = self._create_embedding(query)
            results = self.vs.search(
                embedding,
                n_results=n_results,
                session_id=session_id,
                user_id=user_id or self.user_id,
                min_relevance=self.min_relevance,
                timeout=self.timeout,
            )
        except (MemoryStoreError, MemorySearchTimeout):
            raise
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                f"Falha na busca semântica ({type(exc).__name__})."
            ) from exc

        documents = results.get("documents") or [[]]
        matches: List[str] = [doc for doc in documents[0] if doc] if documents else []
        logger.debug("Semantic search returned %d results", len(matches))
        return matches

    # ------------------------------------------------------------------
    # Descobertas de pesquisa web (Fase 6)
    # ------------------------------------------------------------------
    def save_discovery(
        self,
        query: str,
        summary: str,
        sources: Optional[List[str]] = None,
        *,
        session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Guarda uma descoberta web na memória e no índice vetorial.

        Args:
            query: Assunto pesquisado.
            summary: Resumo da resposta que o usuário pediu para salvar.
            sources: Endereços usados na pesquisa.
            session_id: Sessão de origem (informativo).

        Returns:
            Dicionário com id, query, summary, sources, saved_at e document.

        Raises:
            ValueError: Consulta ou resumo vazios.
            MemoryStoreError: Falha ao gravar no índice vetorial.
        """
        clean_query = " ".join(str(query or "").split())[:300]
        clean_summary = " ".join(str(summary or "").split())[:MAX_DISCOVERY_SUMMARY_CHARS]
        if not clean_query or not clean_summary:
            raise ValueError("A descoberta precisa de consulta e resumo.")
        clean_sources = [
            str(item).strip() for item in (sources or []) if str(item).strip()
        ][:10]
        saved_at = datetime.now().astimezone().isoformat(timespec="seconds")
        source_line = ", ".join(clean_sources) if clean_sources else "sem fontes"
        document = (
            f"Descoberta web ({saved_at}) — {clean_query}: "
            f"{clean_summary} Fontes: {source_line}"
        )
        discovery_id = str(uuid4())
        try:
            embedding = self._create_embedding(document)
            self.vs.add_items(
                ids=[discovery_id],
                embeddings=[embedding],
                metadatas=[
                    {
                        "session_id": str(session_id) if session_id else DISCOVERY_SESSION,
                        "role": "discovery",
                        "user_id": self.user_id,
                        "origin": DISCOVERY_ORIGIN,
                        "query": clean_query,
                        "saved_at": saved_at,
                        "sources": source_line[:500],
                    }
                ],
                documents=[document],
            )
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                f"Falha ao salvar a descoberta ({type(exc).__name__})."
            ) from exc
        try:
            self.memory.remember_fact(DISCOVERY_SESSION, document)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Falha ao gravar a descoberta na memória JSON (%s); "
                "a descoberta segue no índice.",
                type(exc).__name__,
            )
        logger.info(
            "Descoberta web salva no índice (%d fontes)", len(clean_sources)
        )
        return {
            "id": discovery_id,
            "query": clean_query,
            "summary": clean_summary,
            "sources": clean_sources,
            "saved_at": saved_at,
            "document": document,
        }

    # ------------------------------------------------------------------
    # Base de conhecimento (Fase 2 e Fase 6)
    # ------------------------------------------------------------------
    def save_knowledge(
        self,
        kind: str,
        title: str,
        content: str,
        *,
        source: str = "",
    ) -> dict[str, Any]:
        """Guarda um projeto, documento, rotina ou conhecimento na base.

        A entrada vai para o JSON curado e, quando e nova, para o indice
        vetorial (origem ``knowledge``). A busca semantica recupera a entrada
        em turnos futuros. Falha do indice nao desfaz a gravacao no JSON: o
        vetor e indice derivado.

        Returns:
            Entrada com a chave extra ``created`` (verdadeira quando nova).

        Raises:
            ValueError: Conteudo vazio ou base cheia.
        """
        entry, created = self.knowledge.add(
            kind, title, content, source=source
        )
        if created:
            source_line = f" Fonte: {entry['source']}" if entry.get("source") else ""
            document = (
                f"Base de conhecimento ({entry['kind']}) — "
                f"{entry['title']}: {entry['content']}{source_line}"
            )
            try:
                embedding = self._create_embedding(document)
                self.vs.add_items(
                    ids=[entry["id"]],
                    embeddings=[embedding],
                    metadatas=[
                        {
                            "session_id": KNOWLEDGE_SESSION,
                            "role": "knowledge",
                            "user_id": self.user_id,
                            "origin": KNOWLEDGE_ORIGIN,
                            "kind": entry["kind"],
                            "title": entry["title"][:120],
                            "saved_at": entry["saved_at"],
                        }
                    ],
                    documents=[document],
                )
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning(
                    "Falha ao indexar a entrada da base de conhecimento (%s); "
                    "ela segue no JSON.",
                    type(exc).__name__,
                )
        logger.info(
            "Base de conhecimento: entrada '%s' (%s)",
            entry["kind"],
            "criada" if created else "ja existente",
        )
        result = dict(entry)
        result["created"] = created
        return result

    def list_knowledge(self, kind: Optional[str] = None) -> List[dict[str, Any]]:
        """Entradas da base de conhecimento, filtradas por tipo quando dado."""
        return self.knowledge.list(kind)

    def delete_knowledge(self, entry_id: str) -> bool:
        """Remove uma entrada da base e do indice vetorial."""
        removed = self.knowledge.remove(entry_id)
        if removed:
            try:
                delete_items = getattr(self.vs, "delete_items", None)
                if callable(delete_items):
                    delete_items(ids=[str(entry_id)])
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning(
                    "Falha ao remover a entrada do indice vetorial (%s).",
                    type(exc).__name__,
                )
            logger.info("Entrada removida da base de conhecimento")
        return removed

    def knowledge_context(
        self, max_chars: int = KNOWLEDGE_CONTEXT_MAX_CHARS
    ) -> str:
        """Resumo curto da base de conhecimento para o prompt do sistema."""
        try:
            return self.knowledge.context(max_chars)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Base de conhecimento indisponivel (%s).", type(exc).__name__
            )
            return ""

    def knowledge_status(self) -> dict[str, Any]:
        """Contagem por tipo e instante da ultima atualizacao da base."""
        return self.knowledge.summary()

    def refresh_knowledge_base(self) -> dict[str, Any]:
        """Atualiza a base consolidada com as descobertas web salvas.

        Cada descoberta de ``save_discovery`` vira uma entrada do tipo
        ``conhecimento``, sem duplicar o que ja existe. Repetir a atualizacao
        nao cria entradas repetidas. Devolve ``added`` e o resumo da base.
        """
        added = 0
        try:
            discoveries = self.memory.recall(DISCOVERY_SESSION)
        except Exception as exc:  # pylint: disable=broad-except
            logger.warning(
                "Falha ao ler as descobertas salvas (%s).", type(exc).__name__
            )
            discoveries = []
        for document in discoveries:
            parsed = _parse_discovery_document(document)
            if parsed is None:
                logger.warning("Descoberta salva em formato desconhecido; ignorada.")
                continue
            query, summary, sources = parsed
            try:
                entry = self.save_knowledge(
                    "conhecimento", query, summary, source=sources
                )
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning(
                    "Falha ao consolidar descoberta na base (%s).",
                    type(exc).__name__,
                )
                continue
            if entry.get("created"):
                added += 1
        self.knowledge.touch()
        summary_data = self.knowledge_status()
        return {"added": added, **summary_data}

    def _create_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Cria embeddings normalizados de vários textos com o modelo configurado (B-02).

        Vetores com norma 1 deixam a distância quadrática no intervalo [0, 4],
        compatível com o limiar de relevância configurado.
        """
        if not texts:
            return []
        model = _load_embedding_model(self.embedding_model)
        vectors = model.encode(
            texts, convert_to_numpy=True, normalize_embeddings=True
        )
        return [vector.tolist() for vector in vectors]

    def _create_embedding(self, text: str) -> List[float]:
        """Create a real embedding from text using sentence-transformers.

        Loads the configured multilingual model lazily on first use and caches it.

        Args:
            text: Input text to embed

        Returns:
            List of floating point values representing the embedding (384 dimensions)
        """
        return self._create_embeddings([text])[0]
