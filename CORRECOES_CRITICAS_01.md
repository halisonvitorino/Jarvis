# CORREÇÕES CRÍTICAS — ONDA 1 (estabilização do núcleo)

> Documento de execução derivado de `AUDITORIA.md` (Seção 8) e do relatório de auditoria.
> **Escopo desta onda:** apenas correções **P0 de backend** que impedem o sistema de ser confiável.
> Interface (CORS/frontend), voz/visão e migração de dados ficam para as ondas seguintes.

**Branch:** `developer`
**Baseline da auditoria:** HEAD `23aa0ad` + working tree com 20 arquivos modificados.
**Estado dos testes antes de começar:** `python -m pytest -q` → **35 passed** (≈99 s).

---

## Regras desta onda

1. **Não altere dados existentes.** Nada de editar/apagar `data/jarvis.db`, `data/memory/*.json` ou `data/chroma`. Se precisar de teste com persistência, use `tmp_path`.
2. **Antes de começar, torne o working tree rastreável**: faça commit (ou `git stash`) das 20 modificações pendentes. Sem isso não é possível atribuir cada correção a um commit (regra 17 do `AUDITORIA.md`).
3. **Um item = um commit pequeno.** Rode `python -m pytest -q` ao final de cada item.
4. **Não antecipe** as tarefas de design (relevância de memória, protocolo WS, streaming). Elas estão na Onda 2/3 com justificativa.
5. **Não declare um item concluído** sem o teste correspondente passando de verdade.

Ordem de execução: **1 → 2 → 3 → 4 → 5 → 6 → 7**. Os itens 1, 2, 6 são independentes entre si; 3, 4, 5 formam uma cadeia (mesma família de arquivos).

---

# 1. [A-001 / P0] Validação de configuração por provedor

**Arquivo:** `jarvis/core/config.py`

**Problema confirmado (reproduzido):** com `JARVIS_DEFAULT_PROVIDER=nvidia` e `JARVIS_NVIDIA_API_KEY` preenchida, o app ainda falha exigindo `JARVIS_GEMINI_API_KEY`.

**Causa raiz:** os três `field_validator` (linhas **68–101**) leem `info.data.get("default_provider", "gemini")`, mas `default_provider` é declarado na **linha 64** e as chaves nas linhas 53/56/61 — validadores de campo rodam na ordem de declaração, então `info.data` nunca contém `default_provider` e o valor cai sempre em `"gemini"`.

**O que fazer:**

- Remover `_validate_gemini_key`, `_validate_nvidia_key` e `_validate_omniroute_key`.
- Importar `model_validator` de `pydantic` e adicionar **um** validador de modelo que roda depois de todos os campos:

```python
@model_validator(mode="after")
def _validate_provider_credentials(self) -> "Settings":
    key_by_provider = {
        "gemini": (self.gemini_api_key, "JARVIS_GEMINI_API_KEY"),
        "nvidia": (self.nvidia_api_key, "JARVIS_NVIDIA_API_KEY"),
        "omniroute": (self.omniroute_api_key, "JARVIS_OMNIROUTE_API_KEY"),
    }
    provider = (self.default_provider or "").strip().lower()
    if provider not in key_by_provider:
        raise ValueError(
            f"default_provider='{self.default_provider}' inválido. "
            f"Use: {', '.join(sorted(key_by_provider))}."
        )
    value, env_name = key_by_provider[provider]
    if not value.strip():
        raise ValueError(
            f"{env_name} é obrigatória quando default_provider='{provider}'. Configure no .env."
        )
    return self
```

- Manter `default_provider` como `str` (a normalização fica no validador). **Não** usar `Literal` — mudaria o tipo e quebraria `TestConversationManager` em `api_test.py`, que faz `self.settings.default_provider = provider`.
- Se `default_provider` for `ollama` (cliente ainda não existe), a mensagem de erro deve ser a de provedor inválido — não invente suporte a Ollama aqui (isso é B-002).

**Critérios de aceite:**

- [ ] `default_provider=nvidia` + chave NVIDIA → `load_settings` **passa** sem chave Gemini.
- [ ] `default_provider=gemini` sem chave → erro citando `JARVIS_GEMINI_API_KEY`.
- [ ] `default_provider=xyz` → erro citando provedores válidos.
- [ ] Nenhum `field_validator` de chave restou no arquivo.

**Testes (criar `tests/test_config.py` — o arquivo foi apagado):**

```python
from jarvis.core.config import load_settings

def test_aceita_provedor_nvidia_sem_chave_gemini():
    s = load_settings(_env_file=None, default_provider="nvidia",
                      nvidia_api_key="k", gemini_api_key="")
    assert s.default_provider == "nvidia"

def test_rejeita_gemini_sem_chave():
    import pytest
    from jarvis.core.errors import ConfigurationError
    with pytest.raises(ConfigurationError, match="JARVIS_GEMINI_API_KEY"):
        load_settings(_env_file=None, default_provider="gemini", gemini_api_key="")

def test_rejeita_provedor_invalido():
    import pytest
    from jarvis.core.errors import ConfigurationError
    with pytest.raises(ConfigurationError, match="inválido"):
        load_settings(_env_file=None, default_provider="xyz")
```

> Cuidado: `get_settings()` tem `lru_cache`. Se algum teste o chamar, use `get_settings.cache_clear()` no teardown.

**Verificação manual:**

```bash
JARVIS_DEFAULT_PROVIDER=nvidia JARVIS_NVIDIA_API_KEY=k JARVIS_GEMINI_API_KEY= \
  python -c "from jarvis.core.config import load_settings; print(load_settings(_env_file=None).default_provider)"
```

---

# 2. [A-002 / P0] Falha de provedor precisa retornar 503 (hoje retorna 500)

**Arquivos:** `jarvis/ui/api.py`, `jarvis/brain/conversation_manager.py`, `jarvis/integrations/ai_client.py`

**Problema confirmado:** em `api.py` a ordem dos `except` é:

```
265  except IdempotencyConflictError -> 409
267  except KeyError                  -> 404
269  except RuntimeError              -> 500 "Erro de configuração"
275  except (OmnirouteError, GeminiError, NvidiaError) -> 503
```

Como `AIClientError` herda de `RuntimeError`, **o 503 da linha 275 é inalcançável**. Toda falha de IA vira 500.

**Causa raiz secundária:** `ConversationManager._try_all_providers` converte qualquer falha em `RuntimeError("Todos os provedores...")`, apagando o tipo original.

**O que fazer:**

1. Em `jarvis/integrations/ai_client.py`, criar:

```python
class AllProvidersUnavailableError(AIClientError):
    """Nenhum provedor de IA conseguiu responder."""
```

2. Em `conversation_manager.py`, em `_try_all_providers`, trocar `raise RuntimeError(error_msg)` por `raise AllProvidersUnavailableError(error_msg) from last_error`.
3. Em `conversation_manager.chat()`, remover o `try/except RuntimeError` que só loga e re-lança (linhas ~262–267) — ele esconde o tipo.
4. Em `api.py`, ordenar do mais específico para o mais genérico:

```python
except IdempotencyConflictError -> 409
except KeyError                   -> 404
except AllProvidersUnavailableError -> 503
except (OmnirouteError, GeminiError, NvidiaError) -> 503
except ValueError                 -> 400   # provedor desconhecido
except RuntimeError               -> 500   # configuração real (ex.: embedding ausente)
```

> `RuntimeError` deve ficar por último. Se preferir, troque o 500 genérico por `HTTPException(500, "Erro interno")` e logue `logger.exception`.

**Critérios de aceite:**

- [ ] Todos os provedores falhando → **503** com `detail` "Provedor de IA indisponível".
- [ ] `sentence-transformers` ausente → **500** (não 503).
- [ ] Nenhum `except RuntimeError` aparece antes de um `except` de subclasse nos handlers de `/api/chat`.
- [ ] `grep -n "except" jarvis/ui/api.py` na função `chat` mostra a ordem acima.

**Testes (criar `tests/test_api_errors.py`):** use `create_app(manager=FakeManager())` com um `ConversationManager` falso que levanta `AllProvidersUnavailableError` / `RuntimeError`, e `fastapi.testclient.TestClient`. Verifique `response.status_code` 503 e 500.

**Verificação manual:** com todas as chaves vazias e `default_provider=gemini`, `POST /api/chat` deve devolver 503 — não 500 "Erro de configuração".

---

# 3. [A-003 / P0] A memória nunca é gravada no VectorStore

**Arquivos:** `jarvis/memory/memory_manager.py`, `jarvis/memory/vector_store.py`

**Problema confirmado:** `VectorStore.add_items` (linha 40) **não tem nenhum chamador** no repositório. `MemoryManager.update_session_memory` (linha 46) só grava JSON via `self.memory.remember`. Consequência medida: `collection.count() == 1` (item órfão `test-1`, sem embedding) e toda `semantic_search` retorna `documents: [[]]`.

**Causa raiz:** a integração de escrita foi projetada mas nunca conectada.

**O que fazer:**

1. Em `vector_store.py`, adicionar `upsert_items(...)` (ou trocar `add_items` para `self.collection.upsert`), para que regravar o mesmo ID não levante exceção de duplicidade. Manter `documents` obrigatório na prática.
2. Em `memory_manager.py`:
   - aceitar injeção do store no construtor, para testes: `def __init__(..., vector_store_instance=None)` e `self.vs = vector_store_instance or vector_store` (**não** trocar o nome público `self.vs`);
   - em `update_session_memory`, após `entry = self.memory.remember(...)`, gerar embedding e gravar:

```python
import hashlib

memory_id = f"{session_id}:{role}:{hashlib.sha256(content.encode('utf-8')).hexdigest()[:16]}"
metadata = {
    "session_id": str(session_id),
    "role": role,
    "created_at": datetime.now(timezone.utc).isoformat(),
}
self.vs.upsert_items(
    ids=[memory_id],
    embeddings=[self._create_embedding(content)],
    metadatas=[metadata],
    documents=[content],
)
```

   - **tratar falha de embedding sem derrubar o chat:** `logger.warning(...)` e retornar `entry` mesmo assim. O JSON continua sendo o log íntegro; o vetor é índice derivado. (O `chat()` já envolve `update_session_memory` em `try/except`, mas não dependa disso.)
3. Não mudar `semantic_search` nesta tarefa.

**Critérios de aceite:**

- [ ] Uma mensagem gravada → `collection.count()` incrementa em 1.
- [ ] `search` com embedding da mesma frase retorna o texto em `documents[0]`.
- [ ] Reenvio do mesmo conteúdo **não** duplica (mesmo ID determinístico).
- [ ] Falha de `_create_embedding` não propaga exceção para o chat (fica em `logger.warning`).

**Testes (substituir `tests/memory-system-tests/test_vector_store.py`, que hoje só testa `is not None`):**

```python
def test_update_session_memory_grava_no_vetor(tmp_path):
    from jarvis.memory.vector_store import VectorStore
    from jarvis.memory.memory_manager import MemoryManager
    vs = VectorStore(storage_dir=tmp_path / "chroma")
    mm = MemoryManager(storage_dir=tmp_path / "memory", vector_store_instance=vs)
    mm.update_session_memory("s1", "user", "Meu projeto usa FastAPI")
    assert vs.collection.count() == 1
    assert "FastAPI" in vs.get_all_items()["documents"][0]
```

Use um embedder falso (`monkeypatch.setattr(mm, "_create_embedding", lambda t: [0.1] * 384)`) para o teste não baixar modelo.

**Verificação manual:**

```bash
python -c "
from jarvis.memory.memory_manager import MemoryManager
mm = MemoryManager()
mm.update_session_memory('audit-check','user','teste de escrita vetorial')
from jarvis.memory.vector_store import vector_store
print('count:', vector_store.collection.count())
print(vector_store.search(mm._create_embedding('teste'), n_results=3)['documents'])
"
```

> Escreve 1 item em `data/chroma`. Se não quiser tocar em `data/`, use o teste com `tmp_path`.

---

# 4. [A-004 / P0 — recorte mínimo] Perfil de longo prazo não pode morrer com a sessão

**Arquivo:** `jarvis/brain/conversation_manager.py` (linhas 291 e 310)

**Problema confirmado:** `_extract_and_save_profile(message, session_key)` grava o perfil com `session_id` como chave. Abrir outra sessão = “JARVIS não sabe mais seu nome”. Isso contradiz memória de longo prazo.

**Causa raiz:** uso do identificador de sessão como identidade de usuário — não existe conceito de usuário no projeto.

**O que fazer (mínimo, sem inventar sistema de usuários):**

- Definir no topo do módulo: `PROFILE_KEY = "default"` e `save_user_profile(PROFILE_KEY, merged)` / `get_user_profile(PROFILE_KEY)`.
- Manter a extração por regex como está (ela é limitada, mas o recorte de “relevância de memória” é Onda 2).
- Atualizar o teste de integração existente: `tests/memory-system-tests/test_memory_chat_integration.py::test_session_isolation_in_chat` **afirma o comportamento oposto** (perfil por sessão). Ele precisa ser reescrito para: perfil é global; **memória vetorial** continua isolada por sessão.

**Critérios de aceite:**

- [ ] Nome dito na sessão A é recuperado em `get_user_profile("default")` depois de criar a sessão B.
- [ ] `_extract_and_save_profile` não usa mais `session_key` como chave de perfil (só para log).
- [ ] Nenhuma memória vetorial atravessa sessões (`session_id` continua no filtro de `semantic_search`).

**Testes:** estender `test_memory_chat_integration.py` com `test_profile_survives_new_session`; ajustar `test_session_isolation_in_chat`.

> Este item mexe em dados de perfil existentes? **Não.** Perfis antigos ficam com as chaves antigas (UUIDs) e simplesmente não são lidos. Não migre nem apague — isso é A-006, com backup e aprovação.

---

# 5. [A-005 / P0] Histórico é apagado permanentemente acima de 20 mensagens

**Arquivo:** `jarvis/brain/session_manager.py` (linhas 14, 116–145, 195–205) e `README.md`

**Problema confirmado:** `MAX_MESSAGES_PER_SESSION = 20`; `add_message` trunca a lista em RAM; `_save_session` executa `DELETE FROM messages WHERE session_id = ?` e reinsere apenas as 20 restantes. **Cada mensagem 21 em diante apaga as anteriores do banco.** O README promete 200.

**O que fazer:**

1. **Persistência append-only:**
   - `_save_session` passa a apenas fazer `INSERT ... ON CONFLICT(id) DO UPDATE` da linha de `sessions` (título/updated_at). **Remover o `DELETE FROM messages`.**
   - Criar `_insert_message(session_id, message)` com um único `INSERT INTO messages (session_id, role, content, created_at)`.
   - `add_message` chama `_insert_message` depois do append em RAM.
2. **Remover o truncamento em RAM** (`MAX_MESSAGES_PER_SESSION`) — o banco é a fonte de verdade. O limite de contexto (20) continua **somente** em `conversation_manager.MAX_CONTEXT_MESSAGES`.
3. **Ordem determinística:** em `get_session` e `_load_sessions_from_db`, trocar `ORDER BY created_at ASC` por `ORDER BY id ASC` (timestamps iguais são possíveis em gravações no mesmo milissegundo).
4. **Documentação:** ajustar no `README.md` a frase “mantém até 200 mensagens por sessão” para “o histórico é persistido integralmente; o modelo recebe as 20 mensagens mais recentes como contexto”.

**Critérios de aceite:**

- [ ] 250 mensagens em uma sessão → `SELECT COUNT(*) FROM messages WHERE session_id=?` = **250**.
- [ ] Após reiniciar o processo, `get_session` devolve 250 mensagens na ordem de envio.
- [ ] Nenhum `DELETE FROM messages` no fluxo de `add_message`/`_save_session` (sobra apenas em `delete_session`/`clear_all_sessions`).
- [ ] `MAX_MESSAGES_PER_SESSION` não existe mais.
- [ ] README não contradiz o código.

**Testes (estender `tests/memory-system-tests/test_session_persistence.py`):**

```python
def test_historico_nao_e_truncado(session_manager):
    s = session_manager.create_session("Longa")
    for i in range(250):
        session_manager.add_message(s.id, "user", f"msg {i}")
    with open_connection(session_manager.database_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM messages WHERE session_id=?", (s.id,)).fetchone()[0]
    assert total == 250
    sm2 = SessionManager(database_path=session_manager.database_path)
    assert len(sm2.get_session(s.id).messages) == 250
```

**Risco:** o banco atual já está truncado (0 linhas). Esta correção **não recupera** o que foi perdido; ela impede perda futura.

---

# 6. [A-008 / P0] Dependência `numpy` ausente

**Arquivos:** `requirements.txt`, `pyproject.toml`

**Problema confirmado:** `jarvis/ui/api.py:326` faz `import numpy as np` dentro de `/ws/voice`; `numpy` **não está declarado** em nenhum dos dois arquivos. Instalação limpa seguindo a documentação quebra o WebSocket de voz em runtime.

**O que fazer:**

- `requirements.txt`: adicionar `numpy>=1.26,<3` na seção de voz (junto de `sounddevice`/`soundfile`).
- `pyproject.toml`: adicionar `"numpy>=1.26,<3"` em `[project].dependencies` **ou** declarar um extra `voice` — escolha uma e documente. Recomendado: extra `voice` em `pyproject` + linha direta em `requirements.txt`, porque o projeto instala por `requirements`.
- Não adicionar `numpy` como dependência de teste separada.

**Critérios de aceite:**

- [ ] `python -c "import numpy"` funciona em venv criado só com `requirements.txt`.
- [ ] `grep -n numpy requirements.txt pyproject.toml` retorna ambas as declarações.
- [ ] Nenhum outro import de terceiro dentro de handlers (`grep -n "import " jarvis/ui/api.py`).

**Testes:** não há teste unitário natural; a verificação é o job de instalação limpa do CI (A-015, Onda 2).

---

# 7. [A-017 / P0] WebSockets aceitam conexão de qualquer origem

**Arquivo:** `jarvis/ui/api.py` (classes nas linhas 97–114; endpoints nas 321 e 398)

**Problema confirmado:** `LoopbackClientMiddleware` e `TrustedHostMiddleware` só atuam quando `scope["type"] == "http"` (linhas 102 e equivalente). Conexões `websocket` passam direto, sem checagem de IP nem de `Origin`.

**O que fazer:**

1. Criar um helper no módulo:

```python
_ALLOWED_WS_ORIGINS = ("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")

def _is_local_websocket(websocket: WebSocket) -> bool:
    client = websocket.client
    if client is None:
        return False
    try:
        if not ipaddress.ip_address(client.host).is_loopback:
            return False
    except ValueError:
        return False
    origin = websocket.headers.get("origin", "")
    return any(origin == allowed or origin.startswith(allowed + ":") for allowed in _ALLOWED_WS_ORIGINS)
```

2. Nos **dois** endpoints (`/ws/voice` e `/ws/chat`), antes de `accept()`:

```python
if not _is_local_websocket(websocket):
    await websocket.close(code=1008)
    return
await websocket.accept()
```

3. Encerrar o executor no shutdown: no `lifespan`, após o `yield`, chamar `executor.shutdown(wait=False)` — mas atenção: `executor` é criado **depois** do `yield` atual do lifespan (linha 207). Mova a criação do `ThreadPoolExecutor` para **antes** do `yield` e envolva o `yield` em `try/finally` para o shutdown.

**Critérios de aceite:**

- [ ] `websocket_connect` sem `Origin` ou com `Origin: http://evil.com` → conexão fechada com 1008.
- [ ] `Origin: http://localhost:8080` e `http://127.0.0.1:5173` → conecta.
- [ ] Nenhum `accept()` acontece antes da validação.
- [ ] O executor é encerrado quando a app finaliza.

**Testes (criar `tests/test_ws_security.py`)** com `TestClient(app)`:

```python
def test_ws_rejeita_origem_externa():
    client = TestClient(create_app(manager=FakeManager()))
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/chat", headers={"origin": "http://evil.com"}) as ws:
            ws.receive_text()
```

> `TestClient` define `client.host` como `testclient` por padrão — se o teste local falhar por isso, injete o host permitido no teste (ex.: `TestClient(app, client=("127.0.0.1", 50000))`) em vez de afrouxar a regra de produção.

---

## O que ficou **deliberadamente fora** desta onda (e por quê)

| Item | Por que não agora |
|---|---|
| **A-006** (unificar SQLite × JSON) | Altera/migra dados existentes (200 sessões só no JSON). Exige backup, script idempotente e sua aprovação explícita. Onda 2, primeiro item. |
| **A-013** (reconstruir 7 arquivos de teste apagados) | É trabalho de suíte inteira; esta onda já cria 4 arquivos de teste focados nas correções. Onda 2. |
| **A-011 / A-012** (remover `*_fixed`, dividir `api.py`) | Refatoração sem mudança de comportamento; depois que os P0 de comportamento estiverem verdes. Onda 2. |
| **C-001** (CORS) | Só faz sentido junto com C-002/C-003 (frontend versionado + URL por env). Onda 3. |
| **B-004** (desacoplar Model Router) | Depende de B-001/002/003; mexer antes quebra o fallback recém-corrigido. Onda 3. |
| **D-001/D-002** (voz) | Dependem de protocolo WS versionado (C-005). Onda 5. |

---

## Checklist final da Onda 1

- [ ] `python -m pytest -q` verde, com os novos testes de `test_config.py`, `test_api_errors.py`, `test_ws_security.py` e os testes reescritos de memória/sessão.
- [ ] Nenhum arquivo em `data/` alterado pela implementação.
- [ ] `git log` mostra um commit por item (7 commits).
- [ ] Nenhum `_fixed.py`, nenhum arquivo de teste vazio e nenhum `DELETE FROM messages` no caminho de escrita.
- [ ] Relatório de conclusão com: arquivos alterados, testes executados, saída real, pendências.

**Quando terminar, me avise que eu preparo a Onda 2** (`CORRECOES_CRITICAS_02.md`): reconciliação de dados com backup, reconstrução da suíte de testes, remoção dos módulos duplicados e separação da camada `ui`.
