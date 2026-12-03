# CORREÇÕES CRÍTICAS — ONDA 2 (dados, testes e camada de UI)

> Documento de execução derivado de `AUDITORIA.md` (Seção 8) e do relatório de auditoria.
> Continuação de `CORRECOES_CRITICAS_01.md` (Onda 1). **Escopo desta onda:**
> reconciliação de dados (SQLite × JSON), reconstrução da suíte de testes apagada,
> remoção dos módulos duplicados remanescentes e separação da camada `ui`.
> Voz/visão, CORS/frontend e migração de protocolo WS continuam nas ondas seguintes.

**Branch:** `developer`
**Baseline:** HEAD `9a9e3c0` (Onda 1 concluída, árvore limpa exceto submódulo `tanstack`).
**Estado dos testes antes de começar:** `python -m pytest -q` → verificar saída real (Onda 1 deixou ~35+ passed).
**Revisão de 2026-12-02 (A-006 marcado como concluído, perfil em `"default"`):** `python -m pytest -q` → **68 passed**. A análise abaixo foi feita nesse estado.

---

## Achados da análise de 2026-12-02 (pré-requisitos do A-013)

O A-006 foi executado (reconciliação, `--dry-run` sem tocar `data/`, escrita dupla removida, perfil consolidado em `"default"`), mas a leitura do código atual mostrou **quatro divergências entre este plano e a árvore**, todas anteriores ao A-013. Nenhuma delas é escopo novo: as três primeiras são itens **já aprovados na Onda 1** que continuam abertos; a quarta é um erro deste documento.

| # | Achado | Evidência no código atual | Impacto | Tratamento |
|---|---|---|---|---|
| 1 | **A-005 continua aberto** — histórico ainda é truncado e reescrito com `DELETE` | `jarvis/brain/session_manager.py:131` (`DELETE FROM messages WHERE session_id = ?` em `_save_session`); `add_message` (linhas 195–200) corta para `MAX_MESSAGES_PER_SESSION = 20` antes de salvar | cada mensagem 21+ **apaga o histórico do banco**; invalida o A-006 (migrar para um banco que apaga as linhas na conversa seguinte) | seção 0a |
| 2 | **WebSockets sem checagem de `Origin`** | `grep -i origin jarvis/ui/api.py` só encontra `Referrer-Policy`; `LoopbackClientMiddleware` retorna cedo quando `scope["type"] != "http"`; `/ws/voice` e `/ws/chat` chamam `accept()` direto, sem inspecionar headers | qualquer página aberta no navegador do usuário conecta em `ws://127.0.0.1/ws/chat` e consome o assistente local | seção 0b |
| 3 | **O 503 de `/api/chat` é código morto** | `AIClientError(RuntimeError)` em `jarvis/integrations/ai_client.py:7`; `except RuntimeError` em `jarvis/ui/api.py:270` vem **antes** de `except (OmnirouteError, GeminiError, NvidiaError)` em `api.py:276` | toda falha de provedor sai como **500 “Erro de configuração”**; o ramo 503 nunca executa | seção 0c |
| 4 | **O exemplo de teste do A-013 importa símbolo inexistente** | não existe `AllProvidersUnavailableError` em `jarvis/integrations/ai_client.py`; `conversation_manager._try_all_providers` lança `RuntimeError` puro e os clientes lançam `GeminiError`/`NvidiaError`/`OmnirouteError` | o teste de amostra nem coleta (`ImportError`), então o critério “teste de 503” era inatingível | exemplo corrigido na seção 2 |

### 0a. [A-005 / P0] Tornar `messages` append-only

**Referência:** `CORRECOES_CRITICAS_01.md`, item 5. **Nada foi alterado em `session_manager.py`.**

Mínimo necessário antes de qualquer teste de histórico:

- `_save_session` grava apenas a linha de `sessions` (`INSERT ... ON CONFLICT(id) DO UPDATE`), **sem** `DELETE FROM messages`.
- `add_message` faz um `INSERT` da mensagem nova em vez de regravar a lista; o truncamento em 20 pode continuar valendo **só para o contexto em RAM**, nunca para o banco.
- `get_messages`/`_load_sessions_from_db` continuam lendo o banco; o `chat()` já limita o contexto a `MAX_CONTEXT_MESSAGES`.

**Aceite:** 25 mensagens na mesma sessão → 25 linhas em `messages`; reiniciar o `SessionManager` e reler a sessão devolve as 25.

> **Ordem obrigatória:** 0a **antes** de rodar `--apply`/`--backup` valendo contra `data/` real. Migrar o `short_term.json` para um banco que se auto-truncou é trabalho perdido.

### 0b. [A-017 / P0] Validar `Origin` no handshake dos WebSockets

**Referência:** `CORRECOES_CRITICAS_01.md`, item 7. **Nada foi alterado em `api.py`.**

O texto do item 2 (A-013) pressupõe que o WS já rejeita origem externa. Hoje ele **não rejeita nada**: o middleware de loopback não cobre `scope["type"] == "websocket"` e os dois endpoints aceitam a conexão antes de olhar qualquer header.

**Aceite:** `/ws/chat` e `/ws/voice` fecham (`WebSocketDisconnect`/close 1008) com `Origin` externo e **sem** `Origin`; aceitam `http://127.0.0.1:<porta>` e `http://localhost:<porta>`. O teste de `tests/test_ws_security.py` (item 2) só pode ser escrito depois disto.

### 0c. [A-002 / P0] Reordenar os `except` de `/api/chat`

**Referência:** `CORRECOES_CRITICAS_01.md`, item 2. **Nada foi alterado em `api.py`.**

Como `AIClientError` herda de `RuntimeError`, o `except RuntimeError` em `api.py:270` captura `GeminiError`/`NvidiaError`/`OmnirouteError` e o ramo de 503 (linha 276) nunca executa.

**Aceite:** exceções de provedor → **503**; erro de configuração (ex.: `sentence-transformers` ausente) → **500** com a mensagem de configuração; `IdempotencyConflictError` → 409; `KeyError` → 404. O teste `test_falha_de_provedor_da_503` (seção 2) é a prova.

---

## Regras desta onda

1. **A-006 é a única tarefa que toca dados existentes.** Ela exige backup verificável **antes** de qualquer escrita e um script idempotente. As demais tarefas não alteram `data/`.
2. **Não apague dados durante a reconciliação.** Se houver conflito entre SQLite e JSON, a regra é: *o SQLite é a fonte de verdade das sessões/mensagens; o JSON de memória é a fonte dos perfis de longo prazo*. Itens órfãos de um lado são **arquivados** (movidos para `data/backup/`), nunca descartados em silêncio.
3. **Um item = um commit pequeno.** Rode `python -m pytest -q` ao final de cada item.
4. **Não declare um item concluído** sem o teste correspondente passando de verdade e sem registrar a saída real.
5. **Nenhum `*_fixed.py` sobrevive** ao fim da onda; nenhum arquivo de teste fica vazio ou só com `assert x is not None`.
6. **Os P0 da seção “Achados” vêm antes do A-013.** Escrever `test_api_errors.py`/`test_ws_security.py`/`test_session_manager_limits.py` sobre o código atual só produz teste vermelho ou teste que documenta bug.

Ordem de execução: **0 → 1 → 2 → 3**, onde **0 = 0a (A-005) + 0b (A-017) + 0c (A-002)**.

- O item **0** destrava o item 2: sem 0c o teste de 503 falha; sem 0b o de origem falha; sem 0a o de histórico fixa o truncamento.
- O item **1 (A-006)** já está implementado em código e testado (68 passed); falta apenas a execução com aprovação contra `data/` real, que deve vir **depois de 0a**.
- O item **3 (A-011/A-012)** é refatoração pura e pode rodar em paralelo **desde que** o split de `api.py` preserve a superfície pública usada pelos testes de API criados no item 2 — e depois de 0b/0c, para não mover código com bug dentro.

---

# 1. [A-006 / P0] Reconciliação SQLite × JSON (com backup + script idempotente)

**Arquivos envolvidos:** `jarvis/memory/__init__.py` (onde vive `MemoryStore`), `jarvis/brain/session_manager.py`, `jarvis/memory/memory_manager.py`, **novo** `scripts/reconcile_memory.py`, **novo** `tests/test_reconcile_memory.py`, `data/backup/` (destino do backup).

> **Status em 2026-12-02:** implementado e testado em código (`scripts/reconcile_memory.py` com `--backup`/`--dry-run`/`--apply`/`--verify`, `MemoryManager.index_message`, histórico lido do SQLite, 68 passed). Falta apenas a execução contra `data/` real, com aprovação — e ela deve vir **depois de 0a**.

**Problema confirmado:** existem **duas fontes de verdade independentes e divergentes** para o histórico de conversas:

- `SessionManager` grava mensagens em `data/jarvis.db` (tabelas `sessions` / `messages`), via `_save_session` + `add_message`.
- `MemoryManager` grava o mesmo histórico em `data/memory/short_term.json` (via `MemoryStore.remember`) e os perfis em `data/memory/long_term.json` (via `save_profile`).

Consequência medida (ver `data/memory/short_term.json`): há dezenas de sessões no JSON (ex.: `sess1`, `29a7b138-…`, `91880844-…`) que **não existem** em `data/jarvis.db`, e vice-versa. `long_term.json` tem perfis indexados por UUID de sessão (`d0335a1f-…`, `71368f8f-…`) que, depois do A-004 da Onda 1, passaram a ser gravados sob a chave `"default"`. Ou seja: **o perfil de longo prazo antigo está órfão** e o histórico curto está duplicado em dois lugares.

**Causa raiz:** a Onda 1 corrigiu a *escrita* da memória no vetor (A-003) e a chave de perfil (A-004), mas não **unificou o armazenamento**. `MemoryStore` (JSON) e `SessionManager` (SQLite) continuam sendo escritos em paralelo no fluxo de `chat()`, sem reconciliação. Nenhuma migração dos dados legados foi feita (ficou deliberadamente fora da Onda 1).

**Decisão de arquitetura desta tarefa (fixa, para não reabrir discussão):**

| Dado | Fonte de verdade após A-006 | Observação |
|---|---|---|
| Sessões (id, título, timestamps) | **SQLite** | `sessions` |
| Mensagens (histórico) | **SQLite** | `messages` |
| Memória vetorial (embeddings) | **ChromaDB** | derivada, reconstruível |
| Perfis de longo prazo | **JSON `long_term.json`**, chave `"default"` | conceito de usuário único (A-004) |
| `short_term.json` | **descontinuado** | migrar para `messages`, depois arquivar |

> Isto significa: `MemoryStore` deixa de ser a fonte do histórico. O `MemoryManager` deve **ler** histórico do SQLite (ou delegar ao `SessionManager`) e manter em JSON apenas os perfis. O arquivo `short_term.json` é migrado uma vez e depois **não é mais escrito**. `MemoryManager.update_session_memory` passa a gravar o vetor (A-003) e deixa o histórico para o `SessionManager` — não duplica em `short_term.json`.

**O que fazer:**

1. **Backup obrigatório e verificável (antes de qualquer escrita):**
   - Criar `scripts/reconcile_memory.py` que, no modo `--backup`, copia `data/jarvis.db` (e seus `-wal`/`-shm`) e `data/memory/*.json` para `data/backup/<UTC-timestamp>/`.
   - Calcular `sha256` de cada arquivo copiado e escrever `manifest.json` no diretório de backup.
   - Se qualquer `sha256` do backup divergir do original, **abortar** com código de saída ≠ 0 e não tocar em nada.

2. **Script de reconciliação idempotente (`scripts/reconcile_memory.py`):**
   - `--dry-run` (padrão): apenas **relata** o que faria — nº de sessões só-no-JSON, só-no-SQLite, mensagens a migrar, perfis órfãos. Não escreve.
   - `--apply`: executa. Regras:
     - **Filas de mensagens do `short_term.json`** → para cada `session_id` que exista em `sessions`, inserir mensagens ausentes em `messages` (dedup por `(session_id, role, content)`), na ordem original. Sessões que só existem no JSON → **criar** a linha em `sessions` (título derivado da 1ª mensagem) e migrar as mensagens. Nada é apagado do JSON nesta fase.
     - **`long_term.json`** → perfis indexados por UUID de sessão são consolidados sob `"default"` por **merge determinístico** (listas: união preservando ordem; escalares: manter o primeiro não-vazio). Escrever o resultado em `long_term.json` **com backup já feito**; os UUIDs antigos são mantidos no arquivo sob uma chave `"_legacy_profiles"` (não lidos pelo app) para rastreabilidade — **não** são apagados.
     - **Idempotência:** rodar `--apply` duas vezes seguidas deve resultar em **zero** inserções na segunda (contar linhas antes/depois). Dedup por chave natural garante isso.
   - `--verify`: relê o banco e o JSON e imprime contagens; usado no teste.
   - O script **não** apaga `short_term.json`; apenas o arquiva em `data/backup/` quando `--apply` termina com sucesso, gravando um `.archived` marker. (Separar o arquivamento permite reverter.)

3. **Desacoplar a escrita dupla no fluxo de chat:**
   - Em `conversation_manager.chat()`, **remover** a chamada `self.memory_manager.update_session_memory(...)` para *histórico* (o `SessionManager.add_message` já persiste). Manter a gravação vetorial via um método novo `MemoryManager.index_message(...)` que só escreve no `VectorStore` (sem tocar `short_term.json`).
   - Em `MemoryManager`, remover o uso de `MemoryStore.remember`/`recall`/`search_history`/`get_context_summary` do caminho de produção do chat; esses métodos permanecem na classe `MemoryStore` apenas para compatibilidade e para o script de migração, marcados `# legacy`.
   - **Critério de aceite importante:** depois de A-006, enviar uma mensagem no chat grava **exatamente uma** linha em `messages` e **uma** entrada no vetor, e **zero** linhas em `short_term.json`.

**Critérios de aceite:**

- [ ] `python scripts/reconcile_memory.py --dry-run` imprime relatório e **não** altera `sha256` de nenhum arquivo em `data/`.
- [ ] `--backup` cria `data/backup/<ts>/` com `manifest.json` cujos `sha256` batem com os originais.
- [ ] `--apply` roda duas vezes: a segunda execução **não** insere nenhuma linha nova (idempotência comprovada por contagem).
- [ ] Após `--apply`, toda sessão que existia no `short_term.json` existe em `sessions`, e toda mensagem foi migrada (contagem esperada = soma das listas originais, sem duplicar as que já estavam no SQLite).
- [ ] Perfis de UUID antigos aparecem consolidados em `long_term.json` sob `"default"` e preservados em `"_legacy_profiles"`.
- [ ] `short_term.json` não é mais escrito pelo app (verificado enviando mensagem de chat e conferindo `mtime`/conteúdo inalterado) e foi arquivado pelo script.
- [ ] `python -m pytest -q` verde.

**Testes (`tests/test_reconcile_memory.py`):**

```python
import json
from pathlib import Path

import pytest


def _seed(tmp_path):
    """Cria um data/ mínimo com SQLite e short_term.json divergentes."""
    db = tmp_path / "jarvis.db"
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "short_term.json").write_text(json.dumps({
        "only_json": [
            {"role": "user", "content": "oi do json"},
            {"role": "assistant", "content": "olá"},
        ]
    }), encoding="utf-8")
    (memory / "long_term.json").write_text(json.dumps({
        "uuid-1": {"nome": ["João"]},
        "uuid-2": {"preferencias": ["Python"]},
    }), encoding="utf-8")
    return db, memory


def test_dry_run_nao_altera_arquivos(tmp_path):
    from scripts.reconcile_memory import run_reconcile
    db, memory = _seed(tmp_path)
    before = (memory / "short_term.json").read_bytes()
    run_reconcile(db_path=db, memory_dir=memory, apply=False)
    assert (memory / "short_term.json").read_bytes() == before


def test_apply_migra_e_e_idempotente(tmp_path):
    from scripts.reconcile_memory import run_reconcile
    from jarvis.database.connection import open_connection
    db, memory = _seed(tmp_path)
    run_reconcile(db_path=db, memory_dir=memory, apply=True)
    with open_connection(db) as conn:
        n1 = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        s1 = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    run_reconcile(db_path=db, memory_dir=memory, apply=True)
    with open_connection(db) as conn:
        n2 = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        s2 = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    assert (n1, s1) == (n2, s2)
    assert n1 == 2 and s1 == 1


def test_backup_tem_manifest_com_sha256(tmp_path):
    from scripts.reconcile_memory import run_backup
    db, memory = _seed(tmp_path)
    out = run_backup(db_path=db, memory_dir=memory, backup_root=tmp_path / "backup")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest and all(len(v) == 64 for v in manifest.values())
```

> **Nota de segurança:** o teste usa `tmp_path`; nunca rode o script `--apply` contra `data/` real sem aprovação explícita. A verificação manual contra dados reais está descrita abaixo e **exige** o backup primeiro.

**Verificação manual (dados reais, com aprovação):**

```bash
python scripts/reconcile_memory.py --backup
python scripts/reconcile_memory.py --dry-run        # conferir o relatório
python scripts/reconcile_memory.py --apply          # só após revisar o dry-run
python scripts/reconcile_memory.py --verify
```

> **Pré-requisito (achado 1):** não rode `--apply` contra `data/` real enquanto 0a (A-005) estiver aberto. O `--apply` migra o `short_term.json` para `messages`; o primeiro `add_message` acima de 20 mensagens apagaria justamente o que foi migrado. `data/` já está no `.gitignore`, então o backup não vai para o repositório.

---

# 2. [A-013 / P1] Reconstruir os 7 arquivos de teste apagados

**Arquivos envolvidos:** `tests/` (novos arquivos listados abaixo), conforme `TESTS_RULES_PHASE_1/2/3.md` e `TESTING_PLAN.md`.

**Problema confirmado:** a suíte regrediu. Estado em 2026-12-02 (`68 passed`):

```
tests/test_config.py
tests/test_model_router.py
tests/test_reconcile_memory.py                 # criado no A-006
tests/memory-system-tests/{test_memory_chat_integration,test_memory_manager,test_session_persistence,test_vector_store}.py
tests/voice-tests/{test_automation_*}.py
```

Há também `tests/api_fixtures.py` (fakes, não é coletado como teste) e `tests/*-tests/*.spec.ts` (Playwright, **não** executados pelo pytest — não contam como cobertura Python).

Faltam os testes de comportamento central que a auditoria pressupõe. A Onda 1 criou `test_config.py` e os testes de memória/sessão, mas **não** reconstruiu os módulos apagados. Os 7 arquivos a reconstruir (um por área crítica ainda descoberta):

| # | Arquivo novo | Cobre | Origem/regra |
|---|---|---|---|
| 1 | `tests/test_api_errors.py` | Ordem dos `except` em `/api/chat` → 503 vs 500 (A-002) — **requer 0c** | Onda 1, item 2 |
| 2 | `tests/test_ws_security.py` | WS rejeita origem externa / sem Origin (A-017) — **requer 0b** | Onda 1, item 7 |
| 3 | `tests/test_conversation_manager.py` | `chat()` idempotência (`request_id`), fallback de provedores, título automático | `conversation_manager.py` |
| 4 | `tests/test_prompt_builder.py` | Montagem de prompt/system prompt e inclusão de memórias | `prompt_builder.py` |
| 5 | `tests/test_session_manager_limits.py` | `MAX_SESSIONS` (429), `delete_session`, `get_messages`, append-only acima de 20 — **requer 0a** | `session_manager.py` |
| 6 | `tests/test_memory_store_legacy.py` | `MemoryStore` JSON: `remember`/`recall`/`save_profile`/`search_history` (dados pós-migração A-006) | `jarvis/memory/__init__.py` |
| 7 | `tests/test_ai_client_errors.py` | Hierarquia `AIClientError`/`NonRetryableError` (todas `RuntimeError`), `is_available` | `jarvis/integrations/ai_client.py` |

> Se algum desses arquivos já existir parcialmente (a Onda 1 pode ter criado `test_api_errors.py`/`test_ws_security.py`), **estender**, não recriar. O critério é cobertura, não quantidade de arquivos.

**O que fazer:**

1. Criar/estender cada arquivo acima com **casos reais** (nada de `assert x is not None`). Cada teste deve exercitar comportamento observável: status HTTP, exceção levantada, conteúdo persistido, ordem de chamadas.
2. Usar `tmp_path` para qualquer coisa que toque disco. Mockar provedores/clientes de IA (não chamar rede).
3. Alinhar nomes de teste em português descritivo, como nos existentes (`test_rejeita_gemini_sem_chave`).
4. Registrar no `TESTING_PLAN.md` a matriz arquivo → área para que a próxima onda não volte a apagar.

**Critérios de aceite:**

- [ ] Os 7 arquivos existem e cada um tem ≥ 2 testes de comportamento (não triviais).
- [ ] `pytest --collect-only -q` lista todos os novos testes.
- [ ] `python -m pytest -q` verde, com a contagem total **maior que 68** (baseline de 2026-12-02, após A-006).
- [ ] Nenhum teste depende de rede ou de chave de API, e nenhum **lê ou escreve deliberadamente** em `data/` (o efeito colateral de importar `jarvis.ui.api` — `app = create_app()` no módulo — está registrado na observação acima e deve ser resolvido no item 3b).
- [ ] `grep -rn "is not None$" tests/` não retorna nenhum teste cujo corpo inteiro seja só essa asserção.

**Testes de amostra (para os dois mais críticos):**

```python
# tests/test_api_errors.py
from fastapi.testclient import TestClient

# ATENÇÃO: AllProvidersUnavailableError (exemplo anterior) NÃO existe.
# O fallback de conversation_manager lança RuntimeError puro; as falhas de
# cliente são GeminiError/NvidiaError/OmnirouteError, todas AIClientError
# (que herda de RuntimeError — origem do bug do item 0c).
from jarvis.integrations.gemini_client import GeminiError
from jarvis.ui.api import create_app


class _ManagerProvedorIndisponivel:
    def chat(self, *a, **k):
        raise GeminiError("gemini caiu")


class _ManagerErroConfig:
    def chat(self, *a, **k):
        raise RuntimeError("sentence-transformers ausente")


def test_falha_de_provedor_da_503():
    # Só passa depois de 0c (hoje o except RuntimeError captura isto e devolve 500).
    client = TestClient(create_app(manager=_ManagerProvedorIndisponivel(), load_tts=False))
    r = client.post("/api/chat", json={"session_id": "s", "message": "oi"})
    assert r.status_code == 503


def test_erro_de_configuracao_da_500():
    client = TestClient(create_app(manager=_ManagerErroConfig(), load_tts=False))
    r = client.post("/api/chat", json={"session_id": "s", "message": "oi"})
    assert r.status_code == 500
```

> **Observação de hermeticidade:** importar `jarvis.ui.api` executa `app = create_app()` no fim do módulo (linha 564), que instancia `ConversationManager` e abre `data/jarvis.db`. Os testes acima passam `load_tts=False` para não carregar TTS, mas o `app` de módulo continua sendo criado no import. Se algum teste precisar de isolamento total, resolva isso junto com o split (item 3b) — não mude o contrato público.

```python
# tests/test_ws_security.py
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis.ui.api import create_app


class _ManagerOk:
    def list_sessions(self):
        return []


def test_ws_rejeita_origem_externa():
    # Só passa depois de 0b: hoje /ws/chat aceita qualquer Origin.
    client = TestClient(create_app(manager=_ManagerOk(), load_tts=False))
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/chat", headers={"origin": "http://evil.com"}) as ws:
            ws.receive_text()
```

> As classes `_Manager*` devem satisfazer o mínimo que `create_app` chama na rota exercitada; se `create_app` exigir mais métodos, adicione-os vazios no fake — não afrouxe a validação de produção.

---

# 3. [A-011 / A-012 / P1] Remover duplicatas remanescentes e separar `api.py`

### 3a. [A-011] Nenhum módulo `*_fixed.py`

**Problema:** a auditoria cita `api_fixed.py` e arquivos `*_fixed` como duplicatas de trabalho. Verificação atual: **`glob *//*_fixed.py` retorna 0** — os `*_fixed.py` já foram removidos. Resta garantir que não voltem e consolidar qualquer lógica que tenha migrado "pela metade".

**O que fazer:**
- Rodar `grep -rn "_fixed" --include=*.py .` e confirmar zero ocorrências de import.
- Se houver função duplicada entre módulos (ex.: serialização de sessão repetida em `api.py` e em outro lugar), extrair para um único helper.

**Critérios de aceite:**
- [ ] `find . -name "*_fixed.py" -not -path "./.venv/*"` → vazio.
- [ ] Nenhum `import .*_fixed` no código.

### 3b. [A-012] Dividir `jarvis/ui/api.py`

**Problema confirmado:** `jarvis/ui/api.py` concentra **tudo**: middlewares de segurança (`RequestBodyLimitMiddleware`, `LoopbackClientMiddleware`), schemas Pydantic, serialização, rotas HTTP, **dois** endpoints WebSocket com lógica de negócio embutida (análise FFT/áudio em `/ws/voice`, orquestração de chat + simulação de áudio em `/ws/chat`), e um helper de limpeza de TTS. É um arquivo de ~600 linhas com responsabilidades misturadas — exatamente o "responsabilidades misturadas / acoplamento excessivo" que a auditoria aponta em 2.5.

**Alvo do split (sem mudar comportamento nem contratos públicos):**

```
jarvis/ui/
  api.py            # create_app() + wiring de middlewares + inclusão dos routers + `app = create_app()`
  schemas.py        # SessionCreateRequest, ChatRequest + validators
  serializers.py    # _serialize_message, _serialize_session, _clean_text_for_tts
  middlewares.py    # RequestBodyLimitMiddleware, LoopbackClientMiddleware, _is_local_websocket
  routes_http.py    # APIRouter: /, /api/sessions*, /api/chat, /api/test/sessions (delete)
  routes_ws.py      # APIRouter: /ws/voice, /ws/chat (conexão, loop principal)
  voice_analysis.py # funções puras de FFT/RMS/bandas extraídas de /ws/voice
```

**Regras do split:**
1. **Contrato público inalterado:** `from jarvis.ui.api import create_app, app` continua funcionando; `api.py` reexporta o necessário. Os testes (`test_api_errors.py`, `test_ws_security.py`) **não** devem precisar mudar de import.
2. Mover **lógica pura** (cálculo de RMS/FFT/bandas) para `voice_analysis.py` como funções testáveis sem WebSocket. O endpoint passa a chamá-las.
3. `create_app(manager=..., tts=...)` mantém a mesma assinatura e o mesmo comportamento de `lifespan` (incluindo o fix do executor/shutdown que a Onda 1 fez, se aplicável).
4. Não alterar regras de segurança (loopback, TrustedHost, CSP). Só mover.
5. **Não** reescrever o protocolo WS nesta tarefa (isso é Onda 3). Mover o código como está.

**Critérios de aceite:**

- [ ] `api.py` tem ≤ ~150 linhas e só faz wiring/inclusão de routers.
- [ ] `create_app` e `app` importáveis de `jarvis.ui.api` (reexport).
- [ ] `voice_analysis` tem teste unitário próprio (RMS e bandas para um sinal conhecido, ex.: senoide).
- [ ] **Nenhuma** mudança de resposta observável: `python -m pytest -q` verde com os mesmos status/formatos de antes.
- [ ] Middlewares ainda aplicados (loopback 403, TrustedHost, limite de corpo 413) — cobertos por teste.

**Teste de `voice_analysis` (exemplo):**

```python
# tests/test_voice_analysis.py
import numpy as np

from jarvis.ui.voice_analysis import compute_bands, compute_rms


def test_rms_de_senoide_conhecida():
    t = np.linspace(0, 1, 1024, endpoint=False)
    sinal = 0.5 * np.sin(2 * np.pi * 440 * t)
    # RMS de A*sen = A/sqrt(2) ≈ 0.3536
    assert abs(compute_rms(sinal) - 0.3536) < 0.01


def test_bands_tem_16_elementos_em_0_1():
    sinal = np.random.default_rng(0).standard_normal(1024).astype(np.float32)
    bands = compute_bands(sinal, n_bands=16)
    assert len(bands) == 16
    assert all(0.0 <= b <= 1.0 for b in bands)
```

**Verificação manual do split:**

```bash
python -c "from jarvis.ui.api import app, create_app; print('ok')"
python -m pytest -q
wc -l jarvis/ui/api.py jarvis/ui/routes_ws.py jarvis/ui/routes_http.py
```

---

## O que ficou **deliberadamente fora** desta onda (e por quê)

| Item | Por que não agora |
|---|---|
| **C-001** (CORS) | Só faz sentido junto com frontend versionado + URL por env (Onda 3). |
| **C-005** (protocolo WS versionado) | O split de `api.py` (item 3b) move o WS como está; versionar o protocolo é Onda 3 para não misturar refatoração com mudança de contrato. |
| **B-004** (desacoplar Model Router) | Depende de B-001/002/003; o fallback recém-corrigido precisa ficar estável antes. Onda 3. |
| **D-001/D-002** (voz/visão) | Dependem do protocolo WS versionado. Onda 5. |
| **Migração destrutiva de `long_term.json`** | A-006 consolida e preserva em `"_legacy_profiles"`; apagar de fato é decisão posterior com nova aprovação. |

---

## Checklist final da Onda 2

- [x] **0a:** `messages` append-only (25 mensagens → 25 linhas; sem `DELETE FROM messages` em `_save_session`).
- [x] **0b:** `/ws/chat` e `/ws/voice` rejeitam `Origin` externo e ausente; aceitam loopback.
- [x] **0c:** falha de provedor em `/api/chat` → 503; erro de configuração → 500.
- [x] Exemplo de `test_api_errors.py` usa `GeminiError`/`RuntimeError` (não `AllProvidersUnavailableError`, que não existe).
- [x] `python -m pytest -q` verde, com os testes novos de reconciliação, os 7 arquivos de teste reconstruídos e `test_voice_analysis.py` → **125 passed**.
- [ ] `scripts/reconcile_memory.py` tem `--backup`, `--dry-run`, `--apply`, `--verify`; idempotência comprovada por teste.
- [ ] Backup em `data/backup/<ts>/manifest.json` com `sha256` válidos.
- [ ] Após A-006: `short_term.json` não é mais escrito pelo app; histórico vem só do SQLite; perfis só do `long_term.json` sob `"default"`.
- [x] Nenhum `*_fixed.py`; nenhum import `_fixed`.
- [x] `jarvis/ui/api.py` reduzido a wiring (102 linhas); `create_app`/`app` inalterados como contrato público; comportamento idêntico (125 testes verdes).
- [ ] `git log` mostra um commit por item (4 grupos: 0a/0b/0c — podem ser 1 a 3 commits —, A-006, A-013, A-011/A-012).
- [ ] Relatório de conclusão com: arquivos alterados, testes executados, saída real, contagens de reconciliação antes/depois, pendências.

**Quando terminar, me avise que eu preparo a Onda 3** (`CORRECOES_CRITICAS_03.md`): CORS/frontend versionado, protocolo WS versionado (C-005), desacoplamento do Model Router (B-004) e integração definitiva da interface (Fase C).
