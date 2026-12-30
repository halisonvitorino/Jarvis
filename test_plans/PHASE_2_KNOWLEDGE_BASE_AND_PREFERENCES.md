# Test Plan: Base de conhecimento, preferências pessoais e atualização da base

## 1. Visão geral

**Projeto**: J.A.R.V.I.S - Just A Rather Very Intelligent System
**Fases**: 2 - Memory System (preferências pessoais e armazenamento de
projetos/documentos/rotinas/conhecimentos) e 6 - Web Intelligence (atualização
da base de conhecimento consolidada)
**Módulos**: `jarvis/memory/knowledge_base.py`,
`jarvis/memory/memory_manager.py`, `jarvis/brain/conversation_manager.py`,
`jarvis/brain/prompt_builder.py`, `jarvis/ui/routes_http.py`
**Data do plano**: 2026-12-30
**Estado**: implementação concluída e validada manualmente em 29/12/2026
(horário local, -03:00): **24 de 24 casos PASS** com modelo real
(`gemini-3.5-flash-lite`), embeddings reais, rede real e armazenamento
temporário. Suíte focada após a revisão: **63 passed** (`18` testes em
`tests/test_knowledge_base.py`). Ver seção 8.

O JARVIS guarda projetos, documentos, rotinas e conhecimentos aprendidos em
uma base curada (`data/memory/knowledge_base.json`), indexa cada entrada nova
na busca semântica e mostra o resumo no prompt do sistema. As preferências
pessoais continuam no perfil único `default`
(`data/memory/long_term.json`, campo `preferencias`) e também entram no prompt.
O comando `atualize a base de conhecimento` consolida as descobertas web salvas
em entradas `conhecimento`, sem duplicar.

---

## 2. Escopo

### 2.1 Dentro do escopo

- Comandos de chat que gravam projeto, documento, rotina e conhecimento sem
  chamar o modelo.
- Resposta de entrada duplicada e comportamento com a flag desligada.
- Persistência entre conversas e recuperação pelo prompt e pela busca
  semântica.
- Comando e rota que atualizam a base consolidada com as descobertas web.
- Rotas `GET /api/knowledge/status` e `POST /api/knowledge/refresh`.
- Preferências positivas e negadas no perfil de longo prazo.
- Regressão dos comandos de salvar pesquisa da Fase 6 e do log.

### 2.2 Fora do escopo

- Fase 7 (External Integrations).
- Interface visual (nenhum arquivo de frontend foi alterado nesta rodada).
- Edição ou remoção de entradas pela interface (existe só o método
  `MemoryManager.delete_knowledge`, sem rota nem botão).

---

## 3. Pré-requisitos

1. `.env` na raiz com um provedor de modelo configurado (chave de API), para
   os casos que chamam o modelo (preferências e pergunta sobre a base).
2. Flags no `.env` (ou ausentes, porque o padrão é `true`):

   ```
   JARVIS_KNOWLEDGE_ENABLED=true
   JARVIS_WEB_SEARCH_ENABLED=true
   JARVIS_WEB_SAVE_ENABLED=true
   ```

3. Internet real ligada apenas para os casos de atualização que usam uma
   descoberta web (TC-12 a TC-14).
4. **Backup antes de começar**: com o app parado, copiar
   `data/memory/knowledge_base.json` (se existir) e `data/memory/long_term.json`
   (se existir) para outra pasta. Os comandos de chat gravam na memória real do
   app. Restaurar os arquivos no final, se quiser o estado anterior.
5. Iniciar o app:

   ```
   python scripts/start_dev.py
   ```

   O painel abre em `http://127.0.0.1:8080` e a API fica em
   `http://127.0.0.1:8001`. Pare com Ctrl+C.
6. Conferir a rota de status no navegador ou no terminal:

   ```
   curl http://127.0.0.1:8001/api/knowledge/status
   ```

7. Para os casos com flag desligada, mudar o `.env`, parar o app com Ctrl+C e
   iniciar de novo.
8. Anotar o tempo de cada resposta do chat que chama o modelo (use um relógio ou
   cronômetro). Comandos de conhecimento, atualização e preferências simples
   (frase declarativa) não mostram confirmação da preferência: a resposta vem do
   modelo.

---

## 4. Critérios de aceite

| ID | Critério | Prioridade | Tipo |
|----|----------|-----------|------|
| AC-01 | `GET /api/knowledge/status` mostra `enabled`, `total`, `by_kind` e `updated_at` | Alta | Funcional |
| AC-02 | `lembre que meu projeto é ...`, `guarde o documento ...`, `minha rotina é ...` e `aprenda que ...` gravam a entrada com o tipo certo | Crítica | Funcional |
| AC-03 | Comando de conhecimento responde fixo com modelo `conhecimento`, sem chamar o provedor | Alta | Funcional |
| AC-04 | Repetir o mesmo comando não cria entrada duplicada e informa que já existia | Alta | Funcional |
| AC-05 | Com `JARVIS_KNOWLEDGE_ENABLED=false`, nenhum comando grava e a resposta informa isso | Crítica | Segurança |
| AC-06 | Entrada gravada persiste em `knowledge_base.json` e aparece em conversa nova | Crítica | Funcional |
| AC-07 | A busca semântica recupera a entrada gravada em uma pergunta relacionada | Alta | Funcional |
| AC-08 | `atualize a base de conhecimento` converte descobertas web salvas em entradas `conhecimento` | Crítica | Funcional |
| AC-09 | Repetir a atualização devolve `0 novas` e não duplica entradas | Alta | Funcional |
| AC-10 | `POST /api/knowledge/refresh` funciona e devolve `403`/`knowledge_disabled` com a flag desligada | Alta | Funcional/Segurança |
| AC-11 | Preferências positivas (`gosto de`, `prefiro`) vão para `preferencias` do perfil `default` | Crítica | Funcional |
| AC-12 | Preferências negadas (`não gosto de`, `não prefiro`) guardam o termo de negação | Alta | Funcional |
| AC-13 | Conversa nova usa a base de conhecimento e as preferências na resposta | Crítica | Funcional |
| AC-14 | O log não mostra o conteúdo do conhecimento nem a preferência; só o tipo | Alta | Segurança |
| AC-15 | Os comandos `salve essa pesquisa`/`salve isso` da Fase 6 continuam funcionando | Média | Regressão |

---

## 5. Casos de teste manuais

Prioridade: P1 = bloqueia entrega, P2 = importante, P3 = desejável.

### 5.1 Configuração e rotas (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-01 | Status inicial | Iniciar o app. Abrir `http://127.0.0.1:8001/api/knowledge/status`. | HTTP 200 com `enabled: true`, `total` igual ao número de entradas atuais, `by_kind` com as chaves `projeto`, `documento`, `rotina` e `conhecimento`, e `updated_at`. |
| TC-02 | Atualizar pela rota | Com o app no ar, no terminal: `curl -X POST http://127.0.0.1:8001/api/knowledge/refresh`. | HTTP 200 com `enabled: true`, `added`, `total`, `by_kind` e `updated_at`. Se não houver descoberta nova, `added` é `0`. Conferir `GET /api/knowledge/status`: `updated_at` mudou e `total` igual ao da resposta. |
| TC-03 | Flag desligada | Pôr `JARVIS_KNOWLEDGE_ENABLED=false` no `.env`. Reiniciar. Abrir `GET /api/knowledge/status`. Enviar `curl -X POST http://127.0.0.1:8001/api/knowledge/refresh`. No chat: `lembre que meu projeto é Teste`. | Status mostra `enabled: false`. A rota de atualização devolve HTTP 403 com `{"error":"knowledge_disabled", ...}`. O chat responde `A base de conhecimento está desligada. Nada foi gravado.` e o arquivo `knowledge_base.json` não muda. |

### 5.2 Base de conhecimento pelo chat (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-04 | Gravar projeto | No chat: `lembre que meu projeto é Alpha: aplicativo em Python`. | Resposta: `Guardei na base de conhecimento (projeto): "Alpha".` Modelo `conhecimento`; sem chamada ao provedor (rápido). `GET /api/knowledge/status` mostra `by_kind.projeto` igual a 1 e `total` aumentou 1. |
| TC-05 | Gravar documento | No chat: `guarde o documento Contrato: vence na sexta`. | Resposta: `Guardei na base de conhecimento (documento): "Contrato".` `by_kind.documento` sobe 1. |
| TC-06 | Gravar rotina | No chat: `minha rotina é estudar inglês toda manhã`. | Resposta: `Guardei na base de conhecimento (rotina): "estudar inglês toda manhã".` `by_kind.rotina` sobe 1. |
| TC-07 | Gravar conhecimento | No chat: `aprenda que o servidor usa a porta 8001`. | Resposta: `Guardei na base de conhecimento (conhecimento): "o servidor usa a porta 8001".` `by_kind.conhecimento` sobe 1. |
| TC-08 | Comando duplicado | Repetir o TC-07 na mesma conversa: `aprenda que o servidor usa a porta 8001`. | Resposta: `Já estava na base de conhecimento (conhecimento): "o servidor usa a porta 8001".` `total` e `by_kind` não mudam. |
| TC-09 | Persistência e contexto | Criar uma conversa nova. Enviar `qual é o meu projeto?`. | A resposta cita `Alpha` e o aplicativo em Python. Anotar o tempo. |
| TC-10 | Recuperação semântica | Criar uma conversa nova. Enviar `o que eu sei sobre o servidor?`. | A resposta cita a porta `8001` (entrada `conhecimento`), pelo prompt da base ou pela busca semântica. Anotar o tempo. |
| TC-11 | Arquivo do JSON | Abrir `data/memory/knowledge_base.json`. | Contém as entradas criadas nos TC-04 a TC-07 com `id`, `kind`, `title`, `content`, `source`, `saved_at` e `updated_at`. |

### 5.3 Atualização da base de conhecimento (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-12 | Salvar descoberta web | Em uma conversa nova: `pesquise sobre energia solar no Brasil`, esperar a resposta e enviar `salve essa pesquisa`. | Resposta da Fase 6: `Salvei a descoberta sobre "<assunto>" na memória.` |
| TC-13 | Atualizar pelo chat | Na mesma conversa: `atualize a base de conhecimento`. | Resposta começa com `Base de conhecimento atualizada:` e informa o total e `1 nova a partir das descobertas` (o texto usa singular quando o número é 1). Modelo `conhecimento`. `GET /api/knowledge/status` mostra `by_kind.conhecimento` aumentado em 1 e `total` atualizado. |
| TC-14 | Atualizar de novo (idempotente) | Enviar outra vez `atualize a base de conhecimento`. | Resposta informa o mesmo total e `0 novas a partir das descobertas`. Nenhuma entrada duplicada em `knowledge_base.json`. |
| TC-15 | Conferir entrada consolidada | Abrir `data/memory/knowledge_base.json` e procurar o `kind: "conhecimento"` criado no TC-13. | `title` é o assunto pesquisado, `content` é o resumo da resposta e `source` cita as URLs encontradas (ou fica vazio). |

### 5.4 Preferências pessoais (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-16 | Preferência positiva | No chat: `Gosto de café sem açúcar`. Depois de responder, abrir `data/memory/long_term.json`. | O perfil `default` tem `"preferencias"` com `"café sem açúcar"`. |
| TC-17 | Preferência com `prefiro` | No chat: `Prefiro respostas curtas`. | `long_term.json` inclui `"respostas curtas"` em `preferencias`, sem apagar a anterior. |
| TC-18 | Preferência negada | No chat: `Não gosto de reuniões longas`. | `long_term.json` inclui `"não gosto de reuniões longas"` em `preferencias`. |
| TC-19 | Outra forma negada | No chat: `Não prefiro ruído alto`. | `long_term.json` inclui `"não prefiro ruído alto"` em `preferencias`. |
| TC-20 | Preferências em conversa nova | Criar uma conversa nova. Enviar `Quais são minhas preferências?`. | A resposta cita as preferências guardadas nos TC-16 a TC-19. Anotar o tempo. |
| TC-21 | Frase sem preferência | No chat: `Qual é a capital da França?`. | Nenhuma nova preferência é gravada em `preferencias`. |

### 5.5 Log e regressão (P2)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-22 | Log sem conteúdo | Depois dos casos acima, abrir `logs/jarvis.log`. Procurar as linhas `Base de conhecimento:`. | As linhas mostram só o tipo e se a entrada foi criada ou já existia. Não mostram `title`, `content` nem a preferência. |
| TC-23 | Regressão: salvar pesquisa | Em uma conversa nova, enviar `salve essa pesquisa`. | Resposta: `Não há pesquisa nesta sessão para salvar.` (continua no fluxo da Fase 6, não vira conhecimento). |
| TC-24 | Regressão: hora e data | No chat: `que horas são?`. | Resposta local com hora e data atuais (modelo `relogio`), sem modelo de IA. |

---

## 6. Roteiro rápido para o chat (perguntas e comandos reais)

Usar na ordem, com as flags ligadas e o modelo configurado. Preencher tempo e
resultado.

| Nº | Mensagem | Tempo (s) | Resultado | Observação |
|----|----------|-----------|-----------|------------|
| 1 | `lembre que meu projeto é Alpha: aplicativo em Python` | | | |
| 2 | `guarde o documento Contrato: vence na sexta` | | | |
| 3 | `minha rotina é estudar inglês toda manhã` | | | |
| 4 | `aprenda que o servidor usa a porta 8001` | | | |
| 5 | `qual é o meu projeto?` (conversa nova) | | | |
| 6 | `pesquise sobre energia solar no Brasil` | | | |
| 7 | `salve essa pesquisa` | | | |
| 8 | `atualize a base de conhecimento` | | | |
| 9 | `Gosto de café sem açúcar` | | | |
| 10 | `Não gosto de reuniões longas` | | | |
| 11 | `Quais são minhas preferências?` (conversa nova) | | | |

---

## 7. Comandos de verificação no terminal

```bash
# Estado da base
curl http://127.0.0.1:8001/api/knowledge/status

# Atualizar a base pela rota
curl -X POST http://127.0.0.1:8001/api/knowledge/refresh

# Conferir o arquivo da base e o perfil (Git Bash)
cat data/memory/knowledge_base.json
cat data/memory/long_term.json
```

---

## 8. Registro de execução

Preencher ao final da validação.

Execução em 29/12/2026 (horário local, -03:00), com `ConversationManager` e
rotas reais (`TestClient` de loopback), modelo `gemini-3.5-flash-lite`,
embeddings reais e diretório temporário. Nada foi gravado na memória real do
app. Os tempos são do turno completo do chat.

| ID | Data | Resultado | Observação |
|----|------|-----------|------------|
| TC-01 | 29/12/2026 | Passou | HTTP 200; `enabled: true`, `total: 0`, `by_kind` com os 4 tipos zerados; `updated_at` vazio. |
| TC-02 | 29/12/2026 | Passou | `POST /api/knowledge/refresh`: HTTP 200, `added: 0`, `total: 0`; `updated_at` preenchido (`2026-12-29T22:23:17-03:00`) e igual no status seguinte. |
| TC-03 | 29/12/2026 | Passou | `enabled: false`; refresh HTTP 403 `knowledge_disabled`; chat `A base de conhecimento está desligada. Nada foi gravado.`; arquivo sem entradas. O tempo de 25,46 s é a carga única do modelo de embeddings. |
| TC-04 | 29/12/2026 | Passou | `Guardei na base de conhecimento (projeto): "Alpha".`; modelo `conhecimento`; 0,48 s; `projeto: 1`, `total: 1`. |
| TC-05 | 29/12/2026 | Passou | `Guardei na base de conhecimento (documento): "Contrato".`; 0,21 s; `documento: 1`. |
| TC-06 | 29/12/2026 | Passou | `Guardei na base de conhecimento (rotina): "estudar inglês toda manhã".`; 0,24 s; `rotina: 1`. |
| TC-07 | 29/12/2026 | Passou | `Guardei na base de conhecimento (conhecimento): "o servidor usa a porta 8001".`; 0,35 s; `conhecimento: 1`. |
| TC-08 | 29/12/2026 | Passou | `Já estava na base de conhecimento (conhecimento): "o servidor usa a porta 8001".`; 0,17 s; `total 4 -> 4`, sem duplicar. |
| TC-09 | 29/12/2026 | Passou | Conversa nova: `Seu projeto é o Alpha, um aplicativo em Python.`; 1,33 s. |
| TC-10 | 29/12/2026 | Passou | Conversa nova: `O servidor usa a porta 8001.`; 1,02 s. |
| TC-11 | 29/12/2026 | Passou | `knowledge_base.json` com 4 entradas (`projeto`, `documento`, `rotina`, `conhecimento`) e todos os campos esperados. |
| TC-12 | 29/12/2026 | Passou | Busca real em 3,38 s (resposta citou [1] e fontes); `salve essa pesquisa` em 0,33 s: `Salvei a descoberta sobre "pesquise sobre energia solar no Brasil" na memória.` |
| TC-13 | 29/12/2026 | Passou | `Base de conhecimento atualizada: 5 entradas no total, 1 nova a partir das descobertas.`; 0,31 s; `total 4 -> 5`, `conhecimento 1 -> 2`. |
| TC-14 | 29/12/2026 | Passou | `Base de conhecimento atualizada: 5 entradas no total, 0 novas a partir das descobertas.`; 0,18 s; sem duplicadas. |
| TC-15 | 29/12/2026 | Passou | Entrada `conhecimento` com título `pesquise sobre energia solar no Brasil`, resumo da resposta (com `Fontes:` e URLs no texto) e campos completos. |
| TC-16 | 29/12/2026 | Passou | `preferencias: ["café sem açúcar"]`; 1,34 s. |
| TC-17 | 29/12/2026 | Passou | `preferencias: ["café sem açúcar", "respostas curtas"]`; 1,28 s. |
| TC-18 | 29/12/2026 | Passou | Incluiu `"não gosto de reuniões longas"`; 1,17 s. |
| TC-19 | 29/12/2026 | Passou | Incluiu `"não prefiro ruído alto"`; 2,08 s. |
| TC-20 | 29/12/2026 | Passou | Conversa nova citou café sem açúcar, respostas curtas, reuniões longas e ruído alto; 1,78 s. |
| TC-21 | 29/12/2026 | Passou | `A capital da França é Paris.` em 0,89 s; lista de preferências não mudou. |
| TC-22 | 29/12/2026 | Passou | 9 linhas `Base de conhecimento:` no log, só tipo e `criada`/`ja existente`; nenhum vazamento de título, conteúdo ou preferência. |
| TC-23 | 29/12/2026 | Passou | `Não há pesquisa nesta sessão para salvar.`; 0,14 s; modelo `web`. |
| TC-24 | 29/12/2026 | Passou | `Agora são 22:24. Hoje é terça-feira, 29/12/2026.`; 0,18 s; modelo `relogio`. |

---

## 9. Suíte automatizada relacionada

Executar com:

```
python -m pytest -q tests/test_knowledge_base.py tests/test_web_save.py tests/memory-system-tests/test_memory_chat_integration.py tests/test_prompt_builder.py
```

| Arquivo | Área |
|---------|------|
| `tests/test_knowledge_base.py` | Comandos, JSON da base, índice e busca semântica, atualização consolidada, chat e streaming, flag desligada, prompt, preferências, rotas |
| `tests/test_web_save.py` | Salvar descoberta e recuperação na busca semântica (Fase 6) |
| `tests/memory-system-tests/test_memory_chat_integration.py` | Perfil extraído no chat, persistência entre sessões |
| `tests/test_prompt_builder.py` | Montagem do prompt do sistema |

Última execução da suíte completa: **564 passed** em 30/12/2026 (antes dos 2
testes novos da revisão). Depois da revisão, os testes focados deram
**63 passed**. Os testes usam vetor simulado e não chamam modelo real; a
validação manual com modelo real está na seção 8 (24 de 24 casos PASS).
