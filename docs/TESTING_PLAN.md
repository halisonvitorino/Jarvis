# Testing Plan Summary - Interface Change Analysis

> **Nota (07/12/2026):** a seção abaixo é histórica e ficou pausada; a
decisão foi coberta depois pelos specs `tests/chat_assistant-tests/` e pelo
E2E do CI. Estado atual e comandos oficiais estão no `README.md` e no
encerramento da auditoria corretiva 02 (`AUDITORIA_CORRETIVA_02.md`, seção 11).

## Task Status (histórico): PAUSED - Awaiting User Instructions

### What I've Explored So Far:

1. **Project Structure:**
   - `prototipo/` directory contains 5 images:
     - `jarvis_after_message.png` - Chat state after sending message
     - `jarvis_local.png` - Local mode interface
     - `jarvis_local_detailed.png` - Detailed local mode view
     - `jarvis_websocket_full.png` - Full WebSocket connection state
     - `jarvis_websocket_test.png` - WebSocket test state
   - `tests\chat_assistant-tests\chat-interface.spec.ts` - 8 existing tests (CT-01 to CT-08)
   - `test_plans\PHASE_1_CORE_CHAT_ASSISTANT.md` - 14 acceptance criteria (AC-01 to AC-14)

2. **Current Tests (CT-01 to CT-08):**
   - CT-01: Application loads with essential elements
   - CT-02: Create new conversation
   - CT-03: Send message and receive response
   - CT-04: Multiple messages maintain context
   - CT-05: Navigate history
   - CT-06: Empty field validation
   - CT-07: Mobile responsiveness (375px)
   - CT-08: Accessibility attributes

3. **Prototype Images Analysis:**
   - The images suggest new interface states not covered by existing tests
   - `jarvis_after_message.png` likely shows chat after message sending
   - `jarvis_local.png` and `jarvis_local_detailed.png` suggest "local mode" UI
   - `jarvis_websocket_full.png` and `jarvis_websocket_test.png` suggest WebSocket connection states

### Next Steps (Pending User Decision):

The user needs to decide which approach to take:

**Option 1:** Update only existing tests (CT-01 to CT-08) to ensure they pass with the new interface - no new test cases for new interface elements

**Option 2:** Add new test cases covering the new interface elements from the prototype images (local mode, websocket states, after-message state) while keeping existing tests

**Option 3:** Both - update existing tests AND add new tests for the new interface elements from the prototype

**Option 4:** Specify particular elements to test - user describes which ones are critical

### Current State:
- Existing tests file: `tests\chat_assistant-tests\chat-interface.spec.ts` (read and understood)
- Prototype images available in `prototipo/` directory
- Playwright test framework configured and ready
- Phase 1 test plan with 14 acceptance criteria documented

---
*Task paused at user request. Please provide guidance on which testing approach to follow.*

---

# Matriz dos testes Python (Onda 2 — A-013)

Executados por `python -m pytest -q` (baseline após A-013: **125 passed**;
contagem atual em 07/12/2026: **229 passed**).
Nenhum deles usa rede, chave de API ou lê/escreve dados reais: banco, memória e
vetor são temporários/fakes.

| Arquivo | Área | O que trava (regressão que impede) |
|---|---|---|
| `tests/test_config.py` | `jarvis/core/config.py` | Carregamento/validação de settings e defaults |
| `tests/test_model_router.py` | `jarvis/brain/model_router.py` | Escolha de modelo e ordem de provedores |
| `tests/test_reconcile_memory.py` | `scripts/reconcile_memory.py` | Backup com sha256, dry-run sem escrita, idempotência, consolidação de perfis |
| `tests/test_api_errors.py` | `jarvis/ui` (rotas + middlewares) | 503/500/409/404/429/422, 413 de corpo, 403 de loopback, CSP/headers, app lazy |
| `tests/test_ws_security.py` | `jarvis/ui/routes_ws.py` | WS rejeita `Origin` externo/ausente; aceita loopback; estado de voz |
| `tests/test_conversation_manager.py` | `jarvis/brain/conversation_manager.py` | Idempotência por `request_id`, fallback de provedores, título automático, invariante A-006 |
| `tests/test_session_manager_limits.py` | `jarvis/brain/session_manager.py` | `MAX_SESSIONS` (429), append-only acima de 20, `delete_session`, `get_messages` |
| `tests/test_ai_client_errors.py` | `jarvis/integrations/ai_client.py` | Hierarquia `AIClientError ⊂ RuntimeError`, `is_available`, health check |
| `tests/test_memory_store_legacy.py` | `jarvis/memory/__init__.py` | Contrato JSON legado do histórico + merge do perfil `"default"` |
| `tests/test_prompt_builder.py` | `jarvis/brain/prompt_builder.py` | Formato do prompt e linha de memórias relevantes |
| `tests/test_voice_analysis.py` | `jarvis/ui/voice_analysis.py` | RMS e 16 bandas reais em 0..1 |
| `tests/memory-system-tests/test_memory_manager.py` | `jarvis/memory/memory_manager.py` | Histórico lido do SQLite, `index_message` sem JSON, perfil `"default"` |
| `tests/memory-system-tests/test_memory_chat_integration.py` | chat + memória | Perfil sobrevive a sessão nova; histórico/vetor isolados por sessão |
| `tests/memory-system-tests/test_session_persistence.py` | `SessionManager` | Persistência entre instâncias, ordem e isolamento |
| `tests/memory-system-tests/test_vector_store.py` | `jarvis/memory/vector_store.py` | Indexação e busca vetorial |
| `tests/voice-tests/test_automation_*.py` | `jarvis/automation` + API | Fluxos de automação/voice contra a API local |
| `tests/test_cors.py` | `jarvis/ui/api.py` + `middlewares.py` | Preflight CORS de loopback (200 + ACAO), origem externa sem CORS, CSP com `connect-src` local (C-001) |
| `tests/test_ws_protocol.py` | `jarvis/ui/routes_ws.py` + `ws_protocol.py` | Envelope `v:1`, erro malformado sem fechar, `session_not_found`, ping/pong, `caption` incremental (C-005/C-006/C-008) |
| `tests/test_streaming.py` | `jarvis/brain/conversation_manager.py` + `ai_client.py` | `chat_stream` com deltas, fallback antes do 1º delta, sem duplicar após falha, parser SSE (C-006) |
| `tests/test_provider_registry.py` | `jarvis/integrations/provider_registry.py` | Registro/criação de provedores, ausência de import de clientes concretos, provedor novo só por registro (B-004) |

**Não contam como cobertura Python:** `tests/**/*.spec.ts` (Playwright, rodados
por `npx playwright test`, servidor iniciado via `tests.api_fixtures:create_test_app`)
e `tests/api_fixtures.py` (módulo de fakes, não é arquivo de teste).

**Regra para a próxima onda:** nenhum desses arquivos pode ser apagado sem
substituição equivalente; `pytest --collect-only -q` deve continuar listando ≥ 125
testes e nenhum teste pode ter corpo só com `assert x is not None`.