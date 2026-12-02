"""Montagem de prompt do ``PromptBuilder``.

O formato importa: o ``chat()`` injeta as memórias semânticas como uma linha de
histórico, então mudanças aqui alteram o que o modelo recebe.
"""

from __future__ import annotations

from jarvis.brain.prompt_builder import PromptBuilder


def test_prompt_inclui_historico_na_ordem_e_a_mensagem_do_usuario() -> None:
    prompt = PromptBuilder.build_prompt(
        "Qual é meu nome?",
        ["user: Meu nome é Carlos", "assistant: Prazer, Carlos"],
    )

    assert prompt.splitlines() == [
        "user: Meu nome é Carlos",
        "assistant: Prazer, Carlos",
        "user: Qual é meu nome?",
    ]


def test_prompt_sem_historico_tem_so_a_mensagem() -> None:
    assert PromptBuilder.build_prompt("olá") == "user: olá"


def test_mensagem_vazia_nao_gera_linha() -> None:
    assert PromptBuilder.build_prompt("", ["user: anterior"]) == "user: anterior"


def test_memorias_relevantes_entram_como_linha_de_contexto() -> None:
    historico = [
        "user: mensagem antiga",
        "memórias relevantes: gosto de Python | projeto usa FastAPI",
    ]

    prompt = PromptBuilder.build_prompt("e agora?", historico)

    assert "memórias relevantes: gosto de Python | projeto usa FastAPI" in prompt
    assert prompt.endswith("user: e agora?")


def test_system_prompt_identifica_o_assistente() -> None:
    system_prompt = PromptBuilder.build_system_prompt()

    assert "J.A.R.V.I.S." in system_prompt
    assert system_prompt == PromptBuilder.system_prompt
