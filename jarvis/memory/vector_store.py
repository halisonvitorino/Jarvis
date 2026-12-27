"""Vector store for semantic memory search using ChromaDB.

Princípios ASD-STE100:
- Código direto e claro, sem ambiguidade
- Cada responsabilidade isolada em função exclusiva
- nomes de funções e variáveis descritivos em inglês
- Log de todas as operações críticas

Nada é criado em disco no import do módulo (N2): a instância é construída
explicitamente, com caminho vindo de ``Settings`` (N1/C-01).
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, List, Optional

import chromadb

logger = logging.getLogger(__name__)


class MemoryStoreError(RuntimeError):
    """Falha ao falar com o armazenamento vetorial (A-04)."""


class MemorySearchTimeout(MemoryStoreError):
    """A busca vetorial passou do prazo configurado (A-04)."""


class VectorStore:
    """Manages semantic search and storage using ChromaDB.

    Responsibilities:
    - Create/initialize ChromaDB client and collection
    - Store embeddings with metadata
    - Search for similar items by query embedding
    - List and manage stored items
    """

    #: Prazo padrão de uma busca quando o chamador não informa outro.
    DEFAULT_TIMEOUT_SECONDS = 10.0

    def __init__(self, storage_dir: str | Path | None = None) -> None:
        self.storage_dir = Path(storage_dir).resolve() if storage_dir else None
        self.client = chromadb.PersistentClient(
            path=str(self.storage_dir) if self.storage_dir else None
        )
        self.collection = self.client.get_or_create_collection(name="jarvis_memory")
        #: Dimensão do embedding aceita pela coleção nesta execução (B-02).
        self._dimension: int | None = None
        logger.info("VectorStore initialized with collection 'jarvis_memory'")

    # ------------------------------------------------------------------
    # Escrita
    # ------------------------------------------------------------------
    def add_items(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        metadatas: List[dict],
        documents: Optional[List[str]] = None,
    ) -> None:
        """Add items with embeddings to the vector store.

        Args:
            ids: Unique identifiers for each item
            embeddings: List of embedding vectors (same order as ids)
            metadatas: Dictionary metadata for each item (same order as ids)
            documents: Optional text content for each item (same order as ids).
                       Required for search results to return actual content.

        Raises:
            MemoryStoreError: Dimensões inconsistentes ou falha do ChromaDB.
        """
        dimensions = {len(vector) for vector in embeddings}
        if not dimensions:
            raise MemoryStoreError("Nenhum embedding foi enviado para indexação.")
        if len(dimensions) > 1:
            raise MemoryStoreError(
                "Embeddings com dimensões diferentes na mesma chamada."
            )

        dimension = dimensions.pop()
        if self._dimension is not None and dimension != self._dimension:
            raise MemoryStoreError(
                "O modelo de embedding mudou de dimensão "
                f"({self._dimension} -> {dimension}). Reindexe a memória "
                "antes de continuar (B-02)."
            )

        add_kwargs: dict[str, Any] = {
            "ids": ids,
            "embeddings": embeddings,
            "metadatas": metadatas,
        }
        if documents is not None:
            add_kwargs["documents"] = documents

        try:
            self.collection.add(**add_kwargs)
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                "Falha ao gravar no armazenamento vetorial "
                f"({type(exc).__name__}). Se o modelo de embedding mudou, "
                "reindexe a memória (B-02)."
            ) from exc

        self._dimension = dimension
        logger.debug("Added %d items to vector store", len(ids))

    def update_embeddings(
        self, ids: List[str], embeddings: List[List[float]]
    ) -> None:
        """Troca os embeddings dos itens existentes sem apagar os documentos (B-02)."""
        if not ids:
            return
        dimensions = {len(vector) for vector in embeddings}
        if len(dimensions) != 1 or len(ids) != len(embeddings):
            raise MemoryStoreError(
                "Embeddings inválidos para atualização do armazenamento vetorial."
            )
        try:
            self.collection.update(ids=ids, embeddings=embeddings)
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                "Falha ao reindexar o armazenamento vetorial "
                f"({type(exc).__name__})."
            ) from exc
        self._dimension = dimensions.pop()
        logger.debug("Updated embeddings of %d items", len(ids))

    def get_embedding_model(self) -> Optional[str]:
        """Nome do modelo que gerou os embeddings da coleção (B-02)."""
        metadata = self.collection.metadata or {}
        value = metadata.get("embedding_model")
        return str(value) if value else None

    def set_embedding_model(self, model_name: str) -> None:
        """Registra o modelo de embeddings usado pela coleção (B-02)."""
        metadata = dict(self.collection.metadata or {})
        metadata["embedding_model"] = str(model_name)
        try:
            self.collection.modify(metadata=metadata)
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                "Falha ao registrar o modelo de embeddings "
                f"({type(exc).__name__})."
            ) from exc

    def embeddings_normalized(self) -> bool:
        """True quando a coleção foi marcada com vetores normalizados."""
        metadata = self.collection.metadata or {}
        return bool(metadata.get("embeddings_normalized"))

    def mark_embeddings_normalized(self) -> None:
        """Marca a coleção como reindexada com vetores normalizados."""
        metadata = dict(self.collection.metadata or {})
        if metadata.get("embeddings_normalized"):
            return
        metadata["embeddings_normalized"] = True
        try:
            self.collection.modify(metadata=metadata)
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                "Falha ao marcar os embeddings normalizados "
                f"({type(exc).__name__})."
            ) from exc

    def delete_items(
        self,
        ids: Optional[List[str]] = None,
        where: Optional[dict] = None,
    ) -> None:
        """Remove itens por id ou por filtro de metadados (B-01 esquecimento)."""
        if not ids and not where:
            raise MemoryStoreError("É preciso informar ids ou where para remover.")
        kwargs: dict[str, Any] = {}
        if ids:
            kwargs["ids"] = ids
        if where:
            kwargs["where"] = where
        try:
            self.collection.delete(**kwargs)
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                f"Falha ao remover itens do armazenamento vetorial ({type(exc).__name__})."
            ) from exc

    # ------------------------------------------------------------------
    # Leitura
    # ------------------------------------------------------------------
    def search(
        self,
        query_embedding: List[float],
        n_results: int = 5,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        min_relevance: Optional[float] = None,
        timeout: Optional[float] = None,
    ) -> dict:
        """Search for items similar to the query embedding.

        Args:
            query_embedding: The embedding vector to search against
            n_results: Number of results to return (default: 5)
            session_id: Optional session filter (isolates one session)
            user_id: Optional user filter (isolates one user, B-01)
            min_relevance: Distância máxima aceita; descarta o resto (B-02)
            timeout: Prazo da consulta em segundos (A-04)

        Returns:
            Dictionary with ``ids``, ``distances``, ``metadatas`` e ``documents``.

        Raises:
            MemorySearchTimeout: A consulta passou do prazo.
            MemoryStoreError: Qualquer outra falha do ChromaDB.
        """
        where = self._build_where(session_id, user_id)
        query_kwargs: dict[str, Any] = {
            "query_embeddings": [query_embedding],
            "n_results": max(1, int(n_results)),
        }
        if where:
            query_kwargs["where"] = where

        limit = self.DEFAULT_TIMEOUT_SECONDS if timeout is None else float(timeout)
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jarvis-vector")
        try:
            results = pool.submit(self.collection.query, **query_kwargs).result(
                timeout=limit
            )
        except TimeoutError as exc:
            raise MemorySearchTimeout(
                "A busca vetorial passou do prazo configurado."
            ) from exc
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                f"Falha na busca vetorial ({type(exc).__name__})."
            ) from exc
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        filtered = self._filter_by_relevance(results, min_relevance)
        logger.debug(
            "Search returned %d results", len((filtered.get("ids") or [[]])[0] or [])
        )
        return filtered

    def get_all_items(self) -> dict:
        """Retrieve all items from the vector store.

        Returns:
            Dictionary with all stored items

        Raises:
            MemoryStoreError: Se o ChromaDB falhar.
        """
        try:
            return self.collection.get()
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                f"Falha ao ler o armazenamento vetorial ({type(exc).__name__})."
            ) from exc

    def count(self) -> int:
        """Quantidade de itens indexados."""
        try:
            return int(self.collection.count())
        except Exception as exc:  # pylint: disable=broad-except
            raise MemoryStoreError(
                f"Falha ao contar o armazenamento vetorial ({type(exc).__name__})."
            ) from exc

    # ------------------------------------------------------------------
    # Auxiliares
    # ------------------------------------------------------------------
    @staticmethod
    def _build_where(
        session_id: Optional[str],
        user_id: Optional[str],
    ) -> Optional[dict]:
        """Monta o filtro de metadados aceito pelo ChromaDB."""
        conditions: list[dict] = []
        if session_id:
            conditions.append({"session_id": str(session_id)})
        if user_id:
            conditions.append({"user_id": str(user_id)})
        if not conditions:
            return None
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}

    @staticmethod
    def _filter_by_relevance(results: dict, min_relevance: Optional[float]) -> dict:
        """Descarta resultados distantes demais (B-02).

        Sem ``min_relevance`` nada é descartado. Resultados sem ``distances``
        (fakes e implementações antigas) passam intactos.
        """
        if min_relevance is None:
            return results

        distances = results.get("distances") or []
        if not distances or not distances[0]:
            return results

        keep = [
            index
            for index, distance in enumerate(distances[0])
            if distance is not None and float(distance) <= float(min_relevance)
        ]
        filtered: dict[str, Any] = {}
        for key, value in results.items():
            if isinstance(value, list) and value and isinstance(value[0], list):
                filtered[key] = [[value[0][index] for index in keep]]
            else:
                filtered[key] = value
        return filtered
