"""Testes unitários para o VectorStore (JARVIS-A-022)."""

from __future__ import annotations

import shutil

import pytest

from jarvis.memory.vector_store import VectorStore


@pytest.fixture
def vector_store_tmp(tmp_path):
    """Cria um VectorStore com diretório temporário."""
    store_dir = tmp_path / "chroma_test"
    vs = VectorStore(storage_dir=str(store_dir))
    yield vs
    shutil.rmtree(store_dir, ignore_errors=True)


def test_vector_store_initializes(vector_store_tmp):
    vs = vector_store_tmp
    assert vs is not None


def test_vector_store_add_and_search(vector_store_tmp):
    vs = vector_store_tmp
    vs.add_items(
        ids=["id1", "id2"],
        embeddings=[[0.1, 0.2, 0.3], [0.9, 0.8, 0.7]],
        metadatas=[{"session_id": "s1"}, {"session_id": "s1"}],
        documents=["Documento sobre Python", "Documento sobre culinária"],
    )
    results = vs.search([0.1, 0.2, 0.3], n_results=5, session_id="s1")
    ids = results.get("ids", [[]])[0]
    assert "id1" in ids


def test_vector_store_returns_documents(vector_store_tmp):
    vs = vector_store_tmp
    vs.add_items(
        ids=["id1"],
        embeddings=[[0.1, 0.2, 0.3]],
        metadatas=[{"session_id": "s1"}],
        documents=["Conteúdo real do documento"],
    )
    results = vs.search([0.1, 0.2, 0.3], n_results=5, session_id="s1")
    documents = results.get("documents", [[]])[0]
    assert len(documents) > 0
    assert "Conteúdo real" in documents[0]


def test_vector_store_session_isolation(vector_store_tmp):
    vs = vector_store_tmp
    vs.add_items(
        ids=["s1_item", "s2_item"],
        embeddings=[[0.1, 0.2, 0.3], [0.9, 0.8, 0.7]],
        metadatas=[{"session_id": "s1"}, {"session_id": "s2"}],
        documents=["Conteúdo sessão 1", "Conteúdo sessão 2"],
    )
    results_s1 = vs.search([0.1, 0.2, 0.3], n_results=5, session_id="s1")
    ids_s1 = results_s1.get("ids", [[]])[0]
    assert "s1_item" in ids_s1
    assert "s2_item" not in ids_s1


def test_vector_store_registra_modelo_de_embeddings(vector_store_tmp):
    vs = vector_store_tmp
    assert vs.get_embedding_model() is None
    vs.set_embedding_model("modelo-a")
    assert vs.get_embedding_model() == "modelo-a"
    vs2 = VectorStore(storage_dir=str(vs.storage_dir))
    assert vs2.get_embedding_model() == "modelo-a"


def test_vector_store_update_embeddings_mantem_documentos(vector_store_tmp):
    vs = vector_store_tmp
    vs.add_items(
        ids=["id1"],
        embeddings=[[1.0, 0.0, 0.0]],
        metadatas=[{"session_id": "s1"}],
        documents=["Documento original"],
    )
    vs.update_embeddings(["id1"], [[0.0, 1.0, 0.0]])
    results = vs.search([0.0, 1.0, 0.0], n_results=1, session_id="s1")
    assert results["ids"][0] == ["id1"]
    assert results["documents"][0] == ["Documento original"]


def test_vector_store_persistence(vector_store_tmp):
    vs = vector_store_tmp
    vs.add_items(
        ids=["persist_id"],
        embeddings=[[0.5, 0.5, 0.5]],
        metadatas=[{"session_id": "s1"}],
        documents=["Dados que devem persistir"],
    )
    # Nova instância com mesmo diretório deve recuperar os dados
    vs2 = VectorStore(storage_dir=str(vector_store_tmp.storage_dir))
    results = vs2.search([0.5, 0.5, 0.5], n_results=5, session_id="s1")
    ids = results.get("ids", [[]])[0]
    assert "persist_id" in ids
