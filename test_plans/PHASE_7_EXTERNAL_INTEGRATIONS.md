# Test Plan: PHASE 7 - EXTERNAL INTEGRATIONS

## 1. Visão geral

**Projeto**: J.A.R.V.I.S - Just A Rather Very Intelligent System
**Fase**: 7 - External Integrations, rodada 7.1 (GitHub e Google Calendar)
**Módulos**: `jarvis/integrations/external_http.py`,
`jarvis/integrations/github_client.py`,
`jarvis/integrations/google_calendar.py`,
`jarvis/integrations/external_context.py`,
`jarvis/brain/conversation_manager.py`,
`jarvis/brain/prompt_builder.py`,
`jarvis/ui/routes_http.py`,
`jarvis/core/config.py`
**Data do plano**: 2026-12-30
**Estado**: implementação concluída; suíte automatizada verde. Validação manual
pendente (preencher a seção 6).

A Fase 7.1 adiciona GitHub e Google Calendar **somente leitura** e **desligados
por padrão**. O JARVIS não cria issue, não comenta, não fecha, não altera
código, não faz push, não cria, não edita e não apaga eventos.

---

## 2. Escopo

### 2.1 Dentro do escopo

- Cliente HTTP comum com HTTPS, host fixo, sem redirecionamento, prazo e
  limite de bytes.
- GitHub: issues atribuídas e pull requests abertas.
- Google Calendar: troca de refresh token em memória e próximos eventos.
- Pedidos explícitos no chat e bloco de contexto no prompt.
- Rotas `GET /api/integrations/status`,
  `GET /api/integrations/github/issues`,
  `GET /api/integrations/github/repos/{owner}/{repo}/pulls` e
  `GET /api/integrations/calendar/events`.
- Flags desligadas, credencial ausente, erro de provedor e log seguro.

### 2.2 Fora do escopo

- Gmail, Google Drive, WhatsApp, OneDrive, Home Assistant e Google Workspace.
- Qualquer ação de escrita no GitHub ou no Calendar.
- Fluxo de login OAuth dentro do app.
- Alteração de interface visual.

---

## 3. Pré-requisitos

1. `.env` na raiz com um provedor de modelo configurado (chave de API), para
   o chat responder quando houver dados reais.
2. Flags e limites no `.env` (padrão):

   ```
   JARVIS_GITHUB_ENABLED=false
   JARVIS_GITHUB_TOKEN=
   JARVIS_GITHUB_API_URL=https://api.github.com
   JARVIS_GOOGLE_CALENDAR_ENABLED=false
   JARVIS_GOOGLE_CLIENT_ID=
   JARVIS_GOOGLE_CLIENT_SECRET=
   JARVIS_GOOGLE_REFRESH_TOKEN=
   JARVIS_GOOGLE_CALENDAR_ID=primary
   JARVIS_EXTERNAL_TIMEOUT_SECONDS=10
   JARVIS_EXTERNAL_MAX_ITEMS=5
   JARVIS_EXTERNAL_MAX_RESPONSE_BYTES=262144
   JARVIS_EXTERNAL_MAX_OUTPUT_CHARS=4000
   ```

3. Internet real ligada para os casos com provedor real (TC-05 e TC-06).
4. Iniciar o app:

   ```
   python scripts/start_dev.py
   ```

   O painel abre em `http://127.0.0.1:8080` e a API fica em
   `http://127.0.0.1:8001`. Pare com Ctrl+C.
5. Script de apoio (não altera dados externos):

   ```
   python scripts/check_external_integrations.py
   python scripts/check_external_integrations.py --message "minhas issues no github"
   ```

6. Para trocar uma flag, editar o `.env`, parar o app com Ctrl+C e iniciar de
   novo.

### Como obter as credenciais (fora do app)

- **GitHub**: criar um fine-grained token no GitHub com leitura de Issues,
  Pull requests e Metadata dos repositórios desejados. Colocar em
  `JARVIS_GITHUB_TOKEN`. Não usar token clássico com escopo amplo.
- **Google Calendar**: criar um cliente OAuth do tipo "Desktop" no Google
  Cloud, ativar a Calendar API e gerar um refresh token com escopo
  `https://www.googleapis.com/auth/calendar.readonly` por um script local ou
  pelo OAuth Playground. Colocar client id, secret e refresh token no `.env`.
  O app não abre tela de consentimento nesta fase.

---

## 4. Critérios de aceite

| ID | Critério | Prioridade | Tipo |
|----|----------|-----------|------|
| AC-01 | Com as duas flags `false`, o chat e as rotas atuais ficam iguais e a suíte existente passa | Crítica | Regressão |
| AC-02 | `GET /api/integrations/status` mostra as duas integrações, `enabled`, `configured` e os limites, sem segredo | Alta | Segurança |
| AC-03 | Com a flag desligada, as rotas de dados devolvem `403`/`integration_disabled` e o chat responde fixo sem chamar o modelo | Crítica | Funcional |
| AC-04 | Sem credencial com a flag ligada, rota e chat devolvem mensagem clara de configuração ausente, sem erro 500 e sem rede | Crítica | Resiliência |
| AC-05 | GitHub lista issues atribuídas e pull requests abertas com campos fechados, até `JARVIS_EXTERNAL_MAX_ITEMS` | Crítica | Funcional |
| AC-06 | Google Calendar renova o token em memória, lista eventos até o limite de dias e itens e não expõe descrição, participantes ou anexos | Crítica | Funcional |
| AC-07 | Host fora da lista, URL sem HTTPS, redirecionamento e credencial na URL são recusados antes da chamada | Crítica | Segurança |
| AC-08 | Resposta acima do limite de bytes ou sem JSON gera erro de indisponibilidade; prazo gera erro de prazo | Alta | Resiliência |
| AC-09 | O bloco do prompt respeita `JARVIS_EXTERNAL_MAX_OUTPUT_CHARS` e instrui a tratar o conteúdo como dado não confiável | Alta | Segurança |
| AC-10 | Token do GitHub, client secret e refresh token não aparecem em resposta de rota, log nem contexto do prompt | Crítica | Segurança |
| AC-11 | Falha de rede, `401`, `403`, `429` e resposta inválida nunca derrubam o turno nem geram erro 500 | Crítica | Resiliência |
| AC-12 | Nenhuma rota ou comando de escrita externa existe nesta fase | Crítica | Segurança |

---

## 5. Casos de teste manuais

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-01 | Status com as duas flags desligadas | Com o `.env` padrão, iniciar o app. Rodar `python scripts/check_external_integrations.py`. | `GET /api/integrations/status` devolve HTTP 200 com `github.enabled=false`, `github.configured=false`, `google_calendar.enabled=false`, `google_calendar.configured=false` e `limits` 10, 5, 4000. Nenhum segredo aparece na saída. |
| TC-02 | Status com flag ligada e sem credencial | Pôr `JARVIS_GITHUB_ENABLED=true` e `JARVIS_GITHUB_TOKEN=` no `.env`. Reiniciar. Abrir `GET /api/integrations/status`. | `github` aparece com `enabled=true` e `configured=false`. `google_calendar` continua `false`. |
| TC-03 | Rota com flag desligada | No chat: `minhas issues no github`. No terminal: `curl http://127.0.0.1:8001/api/integrations/github/issues`. Repetir para `minha agenda` e `/api/integrations/calendar/events`. | Chat responde `A integração com o GitHub está desligada.` e `A integração com o Google Calendar está desligada.`, com modelo `external`, sem chamar o modelo. As rotas devolvem HTTP 403 com `error: integration_disabled`. |
| TC-04 | Flag ligada sem credencial | Com `JARVIS_GITHUB_ENABLED=true` e token vazio, enviar `minhas issues no github` no chat. Abrir `/api/integrations/github/issues`. Repetir para o Calendar com `JARVIS_GOOGLE_CALENDAR_ENABLED=true` e credenciais vazias. | Chat responde `A integração com o GitHub não está configurada.` (ou Google Calendar), modelo `external`, sem erro 500. A rota devolve HTTP 503 com `error: integration_not_configured`. Nenhuma chamada de rede. |
| TC-05 | GitHub real com token de leitura | Pôr `JARVIS_GITHUB_ENABLED=true` e o fine-grained token no `.env`. Reiniciar. Rodar `python scripts/check_external_integrations.py --message "minhas issues no github"`. No chat: `pull requests abertas em <owner>/<repo> no github`. | A rota `/api/integrations/github/issues` devolve HTTP 200 com `items` e os campos `number`, `title`, `repository`, `url`, `state`, `updated_at`, até 5 itens. A rota de pulls devolve `items` com `number`, `title`, `url`, `state`, `updated_at`. A resposta do chat cita itens reais do bloco. Anotar o tempo. |
| TC-06 | Google Calendar real com refresh token | Pôr `JARVIS_GOOGLE_CALENDAR_ENABLED=true`, client id, secret, refresh token e `JARVIS_GOOGLE_CALENDAR_ID=primary` no `.env`. Reiniciar. Rodar `python scripts/check_external_integrations.py --message "minha agenda"`. No chat: `agenda de hoje` e `próximos compromissos`. | A rota `/api/integrations/calendar/events` devolve HTTP 200 com `items` e os campos `title`, `start`, `end`, `location`, `link`, `all_day`. Nenhum campo `description`, `attendees` ou `attachment` aparece. `agenda de hoje` consulta 1 dia; `minha agenda` consulta 7 dias. O segundo pedido não troca o token de novo. Anotar o tempo. |
| TC-07 | Erro de credencial sem quebrar o turno | Com a flag ligada, pôr um token do GitHub inválido. Reiniciar. Rodar `python scripts/check_external_integrations.py --message "minhas issues no github"`. Abrir `/api/integrations/github/issues`. | A rota devolve HTTP 503 com `error: integration_unavailable`. O chat responde pelo modelo sem erro 500 e informa que a consulta falhou. O token não aparece na rota, na resposta nem no log. |
| TC-08 | Parâmetros inválidos | Abrir no terminal: `/api/integrations/github/issues?limit=0`, `/api/integrations/github/issues?limit=abc`, `/api/integrations/github/repos/acme/bad%20repo/pulls`, `/api/integrations/calendar/events?days=31`. | Todas devolvem HTTP 422 com `error: invalid_request`. |
| TC-09 | Log seguro | Depois dos casos acima, abrir `logs/jarvis.log`. Procurar linhas de integração externa. | O log mostra só o provedor e o tipo do erro, como `Falha na integração externa (provedor=github, erro=unauthorized).`. Não mostra token, client secret, refresh token, título de issue nem título de evento. |
| TC-10 | Sem rota de escrita | Rodar `curl -X POST http://127.0.0.1:8001/api/integrations/github/issues`. | HTTP 405. Nenhuma rota de escrita existe em `/api/integrations`. |

---

## 6. Registro de execução

Preencher ao final da validação manual.

| ID | Data | Resultado | Tempo | Observação |
|----|------|-----------|-------|------------|
| TC-01 | | | | |
| TC-02 | | | | |
| TC-03 | | | | |
| TC-04 | | | | |
| TC-05 | | | | |
| TC-06 | | | | |
| TC-07 | | | | |
| TC-08 | | | | |
| TC-09 | | | | |
| TC-10 | | | | |

---

## 7. Suíte automatizada da fase

Executar com:

```
python -m pytest -q tests/test_external_http.py tests/test_github_client.py tests/test_google_calendar.py tests/test_external_chat.py tests/test_integrations_routes.py tests/test_prompt_builder.py
```

| Arquivo | Área |
|---------|------|
| `tests/test_external_http.py` | Host permitido, HTTPS, credencial na URL, redirecionamento, método, prazo, limite de bytes, JSON inválido, erros HTTP mapeados |
| `tests/test_github_client.py` | Cabeçalhos e token, parsing com fixtures, limite de itens, `owner`/`repo` inválidos, `401`/`403`/`429`, resposta sem JSON, token ausente |
| `tests/test_google_calendar.py` | Troca de refresh token, cache em memória, renovação antes de expirar, parsing com data e dia inteiro, lista fechada de campos, `days` e `calendar_id` inválidos, falha de token e de API |
| `tests/test_external_chat.py` | Pedidos reconhecidos, flag desligada, credencial ausente, bloco no prompt, teto de caracteres, falha do provedor sem quebrar o turno, log só com provedor e tipo, streaming |
| `tests/test_integrations_routes.py` | Status sem segredo, `403`, `422`, `503`, `429`, sucesso, ausência de rota de escrita |
| `tests/test_prompt_builder.py` | Bloco "Dados externos" e instrução de dado não confiável, mantendo o prompt atual sem bloco |

Todos os testes usam dublê de HTTP, sem rede e sem credencial real.
