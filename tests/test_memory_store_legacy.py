"""Contrato legado do ``MemoryStore`` (JSON).

Depois do A-006 o histórico fica no SQLite; ``MemoryStore.remember``/``recall``
existem apenas para o script de reconciliação e são marcados como legado. Já
``save_profile``/``get_profile`` continuam no caminho de produção: é onde o
perfil único (``"default"``) é persistido.
"""

from __future__ import annotations

import json
from pathlib import Path

from jarvis.memory import MemoryStore
from jarvis.memory.memory_manager import PROFILE_KEY


def test_remember_e_recall_gravam_short_term(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path)

    store.remember("sess1", "user", "olá")
    store.remember("sess1", "assistant", "oi")

    assert store.recall("sess1") == ["olá", "oi"]
    assert json.loads((tmp_path / "short_term.json").read_text(encoding="utf-8")) == {
        "sess1": [
            {"role": "user", "content": "olá"},
            {"role": "assistant", "content": "oi"},
        ]
    }


def test_recall_de_sessao_inexistente_e_vazio(tmp_path: Path) -> None:
    assert MemoryStore(tmp_path).recall("nao-existe") == []


def test_search_history_e_case_insensitive(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path)
    store.remember("s1", "user", "Gosto de Python")
    store.remember("s1", "user", "Gosto de café")

    assert store.search_history("s1", "PYTHON") == ["Gosto de Python"]
    assert store.search_history("s1", "   ") == []


def test_save_profile_faz_merge_de_listas_sem_duplicar(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path)

    store.save_profile(PROFILE_KEY, {"nome": ["João"], "preferencias": ["Python"]})
    perfil = store.save_profile(
        PROFILE_KEY, {"nome": ["João", "Maria"], "preferencias": ["Python", "Rust"]}
    )

    assert perfil["nome"] == ["João", "Maria"]
    assert perfil["preferencias"] == ["Python", "Rust"]


def test_save_profile_faz_merge_de_dicts(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path)

    store.save_profile(PROFILE_KEY, {"preferencias": {"cor": "azul"}})
    perfil = store.save_profile(
        PROFILE_KEY, {"preferencias": {"cor": "verde", "fonte": "grande"}}
    )

    assert perfil["preferencias"] == {"cor": "verde", "fonte": "grande"}


def test_profile_persiste_entre_instancias(tmp_path: Path) -> None:
    MemoryStore(tmp_path).save_profile(PROFILE_KEY, {"nome": ["Ana"]})

    recarregado = MemoryStore(tmp_path).get_profile(PROFILE_KEY)

    assert recarregado == {"nome": ["Ana"]}


def test_get_profile_inexistente_e_vazio_e_nao_vaza_referencia(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path)
    store.save_profile(PROFILE_KEY, {"nome": ["Ana"]})

    copia = store.get_profile(PROFILE_KEY)
    copia["nome"].append("Outro")

    assert store.get_profile("nao-existe") == {}
    assert store.get_profile(PROFILE_KEY)["nome"] == ["Ana"]


def test_json_corrompido_nao_derruba_o_store(tmp_path: Path) -> None:
    (tmp_path / "long_term.json").write_text("{invalido", encoding="utf-8")
    (tmp_path / "short_term.json").write_text("também inválido", encoding="utf-8")

    store = MemoryStore(tmp_path)

    assert store.get_profile(PROFILE_KEY) == {}
    assert store.recall("qualquer") == []


def test_get_context_summary_formata_papeis(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path)
    store.remember("s1", "user", "olá")
    store.remember("s1", "assistant", "oi")

    assert store.get_context_summary("s1") == "user: olá\nassistant: oi"
