# CORREÇÕES CRÍTICAS — ONDA 3 (CORS, Frontend Versionado, Protocolo WS, Streaming e Desacoplamento do Model Router)

> Documento de execução derivado de `AUDITORIA.md` (Seção 8) e do relatório de auditoria.
> Continuação de `CORRECOES_CRITICAS_02.md` (Onda 2). **Escopo desta onda:**
> Habilitação de CORS e CSP, versionamento do frontend no repositório principal, externalização de URLs, versionamento e formalização do protocolo WebSocket, streaming real de respostas, correção de duplicação de mensagens na UI, tratamento de sessões inexistentes, conclusão de estados de conversação e o **desacoplamento do Model Router dos provedores concretos (B-004)**.
> Voz/visão (Fase D) continuam para as ondas seguintes.

**Branch:** `developer`
**Baseline:** HEAD pós-Onda 2 (125 testes passando no pytest).
**Regras de execução:**
1. **Não altere dados existentes** em `data/`.
2. **Um item = um commit pequeno.** Rode `python -m pytest -q` (e testes do frontend quando aplicável) ao final de cada item.
3. **Não declare um item concluído** sem o teste correspondente passando de verdade.
4. **Sem implementação nesta etapa** — este arquivo é o guia da Onda 3.

---

# 1. [C-001 / P0] Habilitar CORS e alinhar CSP para o frontend

**Arquivos:** `jarvis/ui/api.py` (ou `middlewares.py`)

**Problema:** O frontend rodando em servidor de desenvolvimento (ex.: Vite na porta 5173 ou 3000) não consegue consumir a API FastAPI devido à ausência de CORS e a uma política CSP restrita (`connect-src 'self'`).

**O que fazer:**
- Adicionar `CORSMiddleware` do `fastapi.middleware.cors` com origens permitidas explícitas (`http://localhost:*`, `http://127.0.0.1:*`).
- Atualizar o CSP nos cabeçalhos de segurança (`add_security_headers`) para permitir conexões `ws://localhost:*`, `ws://127.0.0.1:*`, `http://localhost:*` e `http://127.0.0.1:*` em `connect-src`.

**Critérios de aceite:**
- [ ] Requisição `OPTIONS` com cabeçalho `Origin: http://localhost:5173` retorna status 200/220 com cabeçalhos CORS (`Access-Control-Allow-Origin`).
- [ ] Origem desconhecida não recebe permissão CORS.
- [ ] Testes automatizados cobrem o preflight CORS.

---

# 2. [C-002 / P0] Versionar o frontend no repositório principal

**Arquivos:** `jarvis/ui/tanstack/` (remover git interno se houver), `.gitignore`, `jarvis/ui/static/`

**Problema:** O diretório do frontend (`jarvis/ui/tanstack`) é um repositório git aninhado não rastreado, e os artefatos gerados (`static/`) não estão versionados, quebrando um clone limpo.

**O que fazer:**
- Remover o `.gitignore` ou `.git` interno de `jarvis/ui/tanstack` para que os fontes sejam rastreados pelo repositório principal.
- Garantir que `node_modules` e diretórios de build (`dist/`) continuem ignorados.
- Documentar o processo de build do frontend no README.

**Critérios de aceite:**
- [ ] `git ls-files jarvis/ui/tanstack/src` lista os arquivos-fonte do frontend.
- [ ] Um clone limpo permite rodar `npm ci && npm run build` sem erros.

---

# 3. [C-003 / P1] Externalizar URL da API e do WebSocket

**Arquivos:** `jarvis/ui/tanstack/src/routes/index.tsx`, arquivos de configuração do frontend

**Problema:** As URLs (`http://localhost:8001`, `ws://localhost:8001`) estão hardcoded no código do frontend, apontando inclusive para a porta de testes.

**O que fazer:**
- Substituir URLs hardcoded por variáveis de ambiente do Vite (`import.meta.env.VITE_JARVIS_API` e `import.meta.env.VITE_JARVIS_WS`) com fallback para `window.location.origin`.

**Critérios de aceite:**
- [ ] Nenhuma ocorrência literal de `8001` no código-fonte do frontend.
- [ ] O frontend respeita variáveis de ambiente de build para apontar para o backend correto.

---

# 4. [C-005 / P0] Documentar e versionar o protocolo WebSocket

**Arquivos:** `docs/protocolo-ws.md`, `jarvis/ui/routes_ws.py`, `jarvis/ui/tanstack/src/`

**Problema:** O protocolo WebSocket entre cliente e servidor não possui versionamento explícito, tratamento robusto de erros ou estrutura formal de mensagens.

**O que fazer:**
- Criar a especificação em `docs/protocolo-ws.md` definindo o envelope JSON `{v: 1, type: "...", ...}` (`hello`, `state`, `transcript`, `caption`, `audio`, `error`, `ping/pong`).
- Atualizar os endpoints WS em `routes_ws.py` para emitir e validar mensagens segundo o envelope versionado.

**Critérios de aceite:**
- [ ] Documentação completa do protocolo criada.
- [ ] Mensagens enviadas/recebidas seguem rigorosamente o envelope versionado `v: 1`.
- [ ] Mensagens malformadas geram evento de erro sem derrubar a conexão.

---

# 5. [C-006 / P1] Implementar streaming real de resposta

**Arquivos:** `jarvis/brain/conversation_manager.py`, `jarvis/integrations/*`, `jarvis/ui/routes_ws.py`

**Problema:** As respostas da IA aguardam a conclusão integral da chamada síncrona antes de serem enviadas ao cliente via WebSocket.

**O que fazer:**
- Adicionar suporte a streaming (`stream=True` / geradores assíncronos) nos clientes de IA (`Gemini`, `Nvidia`, `Omniroute`).
- Ajustar `ConversationManager` e o endpoint `/ws/chat` para transmitir deltas em tempo real (`caption` com `final: false` e `final: true`).

**Critérios de aceite:**
- [ ] Respostas do modelo chegam de forma incremental ao cliente via WebSocket.
- [ ] Fallback gracioso para provedores que não suportam streaming.

---

# 6. [C-007 / P1] Corrigir duplicação de mensagem do usuário na UI

**Arquivos:** `jarvis/ui/tanstack/src/routes/index.tsx`

**Problema:** A mensagem enviada pelo usuário aparece duplicada na interface devido à adição otimista no cliente combinada com o eco do `transcript` retornado pelo servidor.

**O que fazer:**
- Ajustar a lógica de exibição no frontend para deduplicar ou tratar o `transcript` do servidor como confirmação da mensagem otimizada usando IDs de cliente (`client_id`).

**Critérios de aceite:**
- [ ] Cada mensagem enviada pelo usuário aparece exatamente uma vez no chat.

---

# 7. [C-008 / P1] Tratar sessão inexistente no WebSocket

**Arquivos:** `jarvis/ui/routes_ws.py`

**Problema:** O envio de um `session_id` inválido ou inexistente pelo WebSocket resulta em exceção genérica tratada como erro de string.

**O que fazer:**
- Validar a existência da sessão no início da conexão ou no primeiro payload de chat; se não existir, retornar mensagem estruturada de erro (`error` com código `session_not_found`).

**Critérios de aceite:**
- [ ] Sessão inexistente gera evento de erro estruturado sem fechar abruptamente a conexão com exceção não tratada.

---

# 8. [C-009 / P2] Completar estados de conversação na UI

**Arquivos:** `jarvis/ui/tanstack/src/routes/index.tsx`

**Problema:** A interface carece de indicadores claros de carregamento, erros persistentes e estados de conexão (conectando, reconectando, offline).

**O que fazer:**
- Implementar barra/indicador de status de conexão e estados visuais de "pensando" / "carregando" durante a espera de resposta do backend.

**Critérios de aceite:**
- [ ] Indicadores de status de conexão e carregamento visíveis na UI.

---

# 9. [B-004 / P0] Desacoplar o Model Router dos provedores concretos

**Arquivos:** `jarvis/brain/conversation_manager.py`, `jarvis/brain/model_router.py`, `jarvis/integrations/`

**Problema:** `ConversationManager` instancia diretamente clientes concretos (`GeminiClient`, `NvidiaClient`, `OmnirouteClient`) e acopla a lógica de roteamento a implementações específicas.

**O que fazer:**
- Criar um `ProviderRegistry` (fábrica de provedores) para registrar clientes sob uma interface comum (`AIClient`).
- Refatorar `ModelRouter` e `ConversationManager` para interagirem apenas com a abstração, eliminando acoplamentos diretos.

**Critérios de aceite:**
- [ ] `ConversationManager` não importa nenhum cliente concreto de IA.
- [ ] Adicionar ou trocar um provedor exige apenas registro na fábrica, sem alterar o cérebro.
- [ ] Testes unitários com provedores fakes passam com sucesso.

---

## Checklist de Conclusão da Onda 3 (Executado)

- [x] CORS e CSP habilitados e testados — `CORSMiddleware` com regex de loopback em `api.py`, `connect-src` local em `middlewares.py`, `tests/test_cors.py`.
- [x] Frontend versionado no repositório principal — `git ls-files jarvis/ui/tanstack/src` lista 63 fontes; sem `.git` aninhado; build documentado no README.
- [x] URLs externalizadas via variáveis de ambiente — `src/lib/api.ts` (`VITE_JARVIS_API`/`VITE_JARVIS_WS`, fallback na origem); zero ocorrências de `8001` em `src/`.
- [x] Protocolo WebSocket documentado (`docs/protocolo-ws.md`) e validado — envelope `v:1` em `ws_protocol.py`, `tests/test_ws_protocol.py`.
- [x] Streaming real de resposta implementado e testado — `AIClient.generate_stream`, SSE em Gemini/NVIDIA/Omniroute, `ConversationManager.chat_stream`, `tests/test_streaming.py`.
- [x] Duplicação de mensagens na UI corrigida — `client_id` no envio, eco no `transcript`, dedup em `addMsg`.
- [x] Tratamento de sessão inexistente no WS implementado — `error`/`session_not_found` sem fechar a conexão.
- [x] Estados de conversação na UI completados — barra CONEXÃO/NÚCLEO, estados `off|connecting|reconnecting|on`, indicador “JARVIS está pensando…” e faixa de erro persistente.
- [x] Model Router desacoplado dos provedores concretos (B-004) — `ProviderRegistry`/`build_default_registry`, `ConversationManager` só importa `AIClient` + fábrica, `ModelRouter.register_model`.
- [x] `python -m pytest -q` totalmente verde — **151 passed** (baseline da Onda 2: 125).
