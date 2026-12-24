"""Fatiador incremental de frases para TTS em streaming (Fase 2)."""

from __future__ import annotations

from jarvis.voice.sentence_splitter import SentenceSplitter


def test_frases_simples_em_ordem() -> None:
    splitter = SentenceSplitter()
    assert splitter.feed("Olá. ") == ["Olá."]
    assert splitter.feed("Como vai? ") == ["Como vai?"]
    assert splitter.feed("Tudo bem!") == ["Tudo bem!"]
    assert splitter.flush() == []


def test_abreviacoes_nao_cortam() -> None:
    splitter = SentenceSplitter()
    frases = splitter.feed("Fale com o Sr. Silva agora. Depois disso, venha.")
    frases += splitter.flush()
    assert frases == ["Fale com o Sr. Silva agora.", "Depois disso, venha."]


def test_decimais_e_milhares_nao_cortam() -> None:
    splitter = SentenceSplitter()
    frases = splitter.feed("O valor é 3.14 hoje. Custa 1.000 reais. Certo.")
    frases += splitter.flush()
    assert frases == [
        "O valor é 3.14 hoje.",
        "Custa 1.000 reais.",
        "Certo.",
    ]


def test_delta_cortado_no_meio_da_palavra() -> None:
    splitter = SentenceSplitter()
    assert splitter.feed("Estou pen") == []
    assert splitter.feed("sando. Pronto") == ["Estou pensando."]
    assert splitter.flush() == ["Pronto"]


def test_reticencias_e_aspas() -> None:
    splitter = SentenceSplitter()
    frases = splitter.feed('Hum... deixa eu ver. Ele disse "Olá." Depois.')
    frases += splitter.flush()
    assert frases == [
        "Hum.",
        "deixa eu ver.",
        'Ele disse "Olá."',
        "Depois.",
    ]


def test_texto_longo_sem_pontuacao_corta_por_tamanho() -> None:
    splitter = SentenceSplitter(max_chars=60)
    texto = "palavra " * 30
    frases = splitter.feed(texto)
    assert frases, "o corte antecipado precisa emitir uma frase"
    assert len(frases[0]) <= 60
    restante = frases + splitter.flush()
    assert " ".join(restante).split() == texto.split()


def test_markdown_e_codigo_sao_removidos() -> None:
    splitter = SentenceSplitter()
    frases = splitter.feed("Veja:\n```python\nprint(1)\n```\nPronto.")
    frases += splitter.flush()
    texto = " ".join(frases)
    assert "print" not in texto
    assert "```" not in texto
    assert "código" in texto
    assert "Pronto." in texto


def test_flush_emite_resto_sem_pontuacao() -> None:
    splitter = SentenceSplitter()
    assert splitter.feed("sem ponto final") == []
    assert splitter.flush() == ["sem ponto final"]
    assert splitter.flush() == []


def test_bloco_de_codigo_aberto_no_fim() -> None:
    splitter = SentenceSplitter()
    frases = splitter.feed("Veja:\n```python\nprint(1")
    frases += splitter.flush()
    texto = " ".join(frases)
    assert "print" not in texto
    assert "código" in texto
