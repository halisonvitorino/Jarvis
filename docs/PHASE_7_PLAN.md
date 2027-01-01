# PHASE 7 - EXTERNAL INTEGRATIONS

Plano da Fase 7. A fase adiciona integrações com serviços externos usados pelo
proprietário. A primeira rodada é **somente leitura** e fica **desligada por
padrão**. Cada integração tem flag própria. O sistema continua funcional quando
a integração está desligada, sem credencial, sem rede ou com erro do provedor.

## Objetivo

Permitir que o JARVIS consulte dados do proprietário em serviços externos e
responda no chat com esses dados, sem expor credenciais e sem executar ações de
escrita. O JARVIS não envia mensagens, não cria eventos e não altera dados
externos nesta fase.

## Escopo inicial (Fase 7.1)

| Integração | O que faz na 7.1 | O que não faz |
| --- | --- | --- |
| GitHub | Lista as issues atribuídas ao usuário e as pull requests abertas de um repositório | Não cria issue, não comenta, não fecha, não altera código, não faz push |
| Google Calendar | Lista os próximos eventos da agenda (até 7 dias por padrão) | Não cria, não edita e não apaga eventos |

Ficam para as rodadas seguintes (7.2 e adiante), fora deste plano de
implementação:

- Gmail (leitura e envio) e Google Drive.
- WhatsApp (envio e leitura).
- Microsoft OneDrive.
- Home Assistant.
- Google Workspace além de Calendar.
- Qualquer ação de escrita no GitHub.
- Fluxo de login OAuth dentro do app.

## Decisões de projeto

- **Desligadas por padrão.** `JARVIS_GITHUB_ENABLED=false` e
  `JARVIS_GOOGLE_CALENDAR_ENABLED=false`. Com as flags desligadas, o
  comportamento do chat e das rotas é o atual, e rotas de integração devolvem
  `403` com `integration_disabled`.
- **Somente leitura.** O código só usa `GET` nos dados do usuário. A única
  exceção é o `POST` para trocar o refresh token do Google no endpoint de
  token (`oauth2.googleapis.com/token`), que não altera dados do usuário.
- **Credenciais só no ambiente.** Tokens vêm do `.env` (prefixo `JARVIS_`).
  Nenhuma rota devolve token, client secret ou cabeçalho `Authorization`.
  Nenhum log guarda token, consulta ou texto de issue/evento.
- **Sem dependência nova obrigatória.** HTTP com `urllib.request` da biblioteca
  padrão, como `page_reader.py` e os clientes de IA. Só entra biblioteca nova se
  algum requisito real (ex.: assinatura de webhook) exigir.
- **Host fixo e HTTPS.** Cada cliente só chama hosts permitidos, em HTTPS,
  sem seguir redirecionamento. O host de token do Google fica isolado em uma
  constante.
- **Falha não derruba o turno.** Erro de rede, prazo, `401`, `403`, `429` ou
  resposta inválida vira mensagem de indisponibilidade, com log só do tipo do
  erro e do provedor.
- **Dados externos são não confiáveis.** Título, corpo e descrição entram no
  prompt como dados. A instrução do sistema manda ignorar ordens escritas nesses
  textos. Campos passam por uma lista fechada antes de sair do cliente.
- **Sem cache persistente.** O token renovado do Google fica só em memória, até
  expirar. Respostas de API não vão para disco.

## Módulos

| Módulo | Responsabilidade |
| --- | --- |
| `jarvis/integrations/external_http.py` | Cliente HTTP comum: `GET`/`POST` em host permitido, HTTPS, sem redirecionamento, prazo, limite de bytes, JSON válido, erro de domínio |
| `jarvis/integrations/github_client.py` | `GitHubClient`: `list_assigned_issues()`, `list_open_pull_requests(owner, repo)` e `status()` |
| `jarvis/integrations/google_calendar.py` | `GoogleCalendarClient`: renovar token em memória, `list_upcoming_events(days)`, `list_today_events()` e `CalendarEventsResult(items, truncated)` |
| `jarvis/integrations/external_context.py` | Reconhecer pedidos explícitos no chat e montar o bloco de contexto limitado para o prompt |
| `jarvis/brain/conversation_manager.py` | Ligar o contexto externo ao turno; responder fixo quando a flag está desligada; falha não derruba o turno |
| `jarvis/brain/prompt_builder.py` | Bloco "Dados externos" e instrução de tratar o conteúdo como dado não confiável |
| `jarvis/ui/routes_http.py` | `GET /api/integrations/status`, `GET /api/integrations/github/issues`, `GET /api/integrations/github/repos/{owner}/{repo}/pulls`, `GET /api/integrations/calendar/events` |
| `jarvis/core/config.py` | Flags e limites novos com prefixo `JARVIS_` |
| `.env.example` | Variáveis novas com flags `false` e credenciais vazias |

## Configuração

| Variável | Padrão | Uso |
| --- | --- | --- |
| `JARVIS_GITHUB_ENABLED` | `false` | Liga a integração com o GitHub |
| `JARVIS_GITHUB_TOKEN` | vazio | Token pessoal (fine-grained) com leitura de Issues, Pull requests e Metadata |
| `JARVIS_GITHUB_API_URL` | `https://api.github.com` | Base da API. Só HTTPS e host permitido |
| `JARVIS_GOOGLE_CALENDAR_ENABLED` | `false` | Liga a integração com o Google Calendar |
| `JARVIS_GOOGLE_CLIENT_ID` | vazio | ID do cliente OAuth do Google |
| `JARVIS_GOOGLE_CLIENT_SECRET` | vazio | Segredo do cliente OAuth do Google |
| `JARVIS_GOOGLE_REFRESH_TOKEN` | vazio | Refresh token com escopo `calendar.readonly` |
| `JARVIS_GOOGLE_CALENDAR_ID` | `primary` | Agenda consultada (`primary` ou e-mail validado) |
| `JARVIS_EXTERNAL_TIMEOUT_SECONDS` | `10` | Prazo de cada chamada a provedor externo |
| `JARVIS_EXTERNAL_MAX_ITEMS` | `5` | Máximo de itens por consulta e por bloco de contexto |
| `JARVIS_EXTERNAL_MAX_RESPONSE_BYTES` | `262144` | Limite de bytes aceitos em uma resposta de API |
| `JARVIS_EXTERNAL_MAX_OUTPUT_CHARS` | `4000` | Teto do bloco externo que entra no prompt |

Como obter as credenciais (fora do app, documentado no README):

1. **GitHub**: criar um fine-grained token no GitHub com acesso de leitura a
   Issues, Pull requests e Metadata dos repositórios desejados. Colocar em
   `JARVIS_GITHUB_TOKEN`. Não usar token clássico com escopo amplo.
2. **Google Calendar**: criar um cliente OAuth do tipo "Desktop" no Google
   Cloud, ativar a Calendar API e gerar um refresh token com escopo
   `https://www.googleapis.com/auth/calendar.readonly` por um script local ou
   pelo OAuth Playground. Colocar client id, secret e refresh token no `.env`.
   O app não abre tela de consentimento nesta fase.

## Funcionalidades

### 1. Cliente HTTP externo

- `ExternalHttpClient` recebe a lista de hosts permitidos no construtor.
- `request_json(method, url, *, headers, body, timeout, max_bytes)`:
  - aceita só `GET` e o `POST` de token; qualquer outro método gera erro;
  - valida o esquema HTTPS e o host exato contra a lista permitida;
  - recusa credenciais na URL e recusa redirecionamento (`3xx` vira erro);
  - aplica prazo e corta a leitura em `max_bytes`;
  - aceita só `application/json`;
  - devolve `dict`/`list` ou levanta `ExternalIntegrationError` com código
    estável (`disabled`, `unavailable`, `unauthorized`, `rate_limited`,
    `invalid_response`, `timeout`).
- O cabeçalho `User-Agent` é próprio do JARVIS (`Jarvis/0.1`). O cliente não
  envia cookies.

### 2. GitHub (somente leitura)

- `GitHubClient(settings)` usa `JARVIS_GITHUB_TOKEN` no cabeçalho
  `Authorization: Bearer <token>` e os cabeçalhos `Accept` e
  `X-GitHub-Api-Version` fixos.
- `list_assigned_issues(limit)` chama `GET /issues?filter=assigned&state=open`
  com `per_page` até `JARVIS_EXTERNAL_MAX_ITEMS` e `page` de 1 até no máximo 10
  (`_MAX_ASSIGNED_ISSUE_PAGES`), montando a página localmente no mesmo host e
  caminho permitidos. Pull requests são descartadas em cada página. Para ao
  completar o limite, numa página vazia/curta ou em 10 páginas. Devolve
  `AssignedIssuesResult(items, truncated)`: só número, título, repositório
  (`owner/name`), URL, estado e data de atualização, e `truncated=true` quando o
  teto de páginas é atingido sem completar o limite. Erro em página posterior
  aborta a consulta sem resultado parcial.
- `list_open_pull_requests(owner, repo, limit)` chama
  `GET /repos/{owner}/{repo}/pulls?state=open`. `owner` e `repo` são validados
  por `^[A-Za-z0-9_.-]+$` antes de montar a URL; valor inválido gera erro de
  pedido, não chamada de rede.
- `status()` devolve `enabled` e `configured` sem expor o token.
- Erro `401`/`403` vira `unauthorized`; `429` vira `rate_limited`; rede/prazo
  vira `unavailable`/`timeout`. O turno continua.

### 3. Google Calendar (somente leitura)

- `GoogleCalendarClient(settings)` troca o refresh token por access token em
  `POST https://oauth2.googleapis.com/token` com
  `grant_type=refresh_token`. O access token fica só em memória e é renovado
  quando faltar menos de 60 s para expirar.
- `list_upcoming_events(days)` valida `days` entre 1 e 30 e
  `JARVIS_GOOGLE_CALENDAR_ID` (`primary` ou formato de e-mail simples). Monta
  `timeMin` (agora) e `timeMax` (agora + dias) em RFC 3339 com fuso local e
  chama `GET /calendar/v3/calendars/{calendar_id}/events` com
  `singleEvents=true`, `orderBy=startTime` e `maxResults` = limite + 1.
- `list_today_events()` cobre o restante do dia civil local: `timeMin` é agora
  e `timeMax` é a próxima meia-noite na data civil local (não `agora + 24h`).
- Ambos devolvem `CalendarEventsResult(items, truncated)`. `truncated=true`
  quando há pelo menos um evento válido além do limite ou quando a resposta traz
  `nextPageToken` não vazio; o token não é seguido nem exposto. Entradas que não
  sejam `dict` são ignoradas e não contam para truncamento.
- Devolve só: título, início, fim, local, link e se é dia inteiro. Campos
  ausentes viram texto vazio. Nenhum participante, descrição ou anexo vai para
  o prompt nesta rodada.
- Falha na renovação ou na consulta vira erro de integração. O turno não quebra.

### 4. Chat

- Pedidos explícitos reconhecidos por `external_context.py`, sem depender do
  modelo:
  - GitHub: `minhas issues no github`, `issues atribuídas a mim`,
    `pull requests abertas em <owner>/<repo> no github`.
  - Agenda: `minha agenda`, `agenda de hoje`, `próximos compromissos`,
    `o que tenho no calendário`.
- Com a flag desligada e o pedido reconhecido, o chat responde fixo, com modelo
  `external`: `A integração com o GitHub está desligada.` ou
  `A integração com o Google Calendar está desligada.`. Não chama o modelo.
- Com a integração ligada e credencial ausente, responde fixo que a integração
  não está configurada e o turno termina sem erro 500.
- Com dados, o bloco externo entra no prompt do sistema, com provedor, data e
  hora da consulta, itens numerados e a instrução para tratar o texto como dado
  não confiável e não inventar itens. O limite é
  `JARVIS_EXTERNAL_MAX_OUTPUT_CHARS`.
- Falha de rede ou da API: o bloco não entra; o prompt recebe a linha de que a
  integração falhou e o modelo responde sem inventar dados. Log só com provedor
  e tipo de erro (D-04).

### 5. Rotas

| Método | Rota | Resposta |
| --- | --- | --- |
| GET | `/api/integrations/status` | `{github: {enabled, configured}, google_calendar: {enabled, configured}, limits: {timeout_seconds, max_items, max_output_chars}}` |
| GET | `/api/integrations/github/issues` | `{items: [{number, title, repository, url, state, updated_at}], truncated}`; aceita `?limit=` até o teto; `truncated=true` quando a paginação atinge 10 páginas sem completar o limite |
| GET | `/api/integrations/github/repos/{owner}/{repo}/pulls` | `{items: [{number, title, url, state, updated_at}]}`; aceita `?limit=` |
| GET | `/api/integrations/calendar/events` | `{items: [{title, start, end, location, link, all_day}], truncated}`; aceita `?days=` (1 a 30), `?scope=today` e `?scope=upcoming`; `scope=today` com `days` é rejeitado |

Erros estáveis: `403`/`integration_disabled` com a flag desligada;
`422`/`invalid_request` para `owner`, `repo`, `calendar_id`, `limit`, `days` ou
`scope` inválidos; `503`/`integration_not_configured` sem credencial;
`503`/`integration_unavailable` em falha do provedor; `503`/`integration_timeout`
em prazo; `429`/`integration_rate_limited` quando o provedor limita.

As rotas herdam o middleware de loopback e o limite de corpo já existentes. Não
há rota de escrita nesta fase.

## Segurança

- **Segredos**: só no `.env`. `.env.example` mantém os campos vazios. Rotas e
  logs nunca mostram token, secret ou cabeçalho de autorização. Testes conferem
  que a string do token não aparece na resposta nem no log.
- **Escopo mínimo**: token do GitHub fine-grained somente leitura; refresh token
  do Google com `calendar.readonly`. Nada de escrita.
- **Rede**: HTTPS obrigatório; host exato em lista permitida; sem credenciais
  embutidas na URL; sem redirecionamento; prazo e limite de bytes; só JSON.
- **Injeção de prompt**: títulos e textos externos são dados não confiáveis. O
  prompt manda ignorar ordens contidas neles. Nenhuma ferramenta é acionada a
  partir desse texto.
- **Validação de entrada**: `owner`, `repo`, `calendar_id`, `days` e `limit`
  passam por padrão estrito; nada vai para o caminho da URL sem validação.
- **Privacidade**: só campos da lista fechada entram no prompt e nas rotas.
  Descrição, participantes e anexos de eventos ficam fora.
- **Falha segura**: erro de provedor devolve mensagem genérica. Exceção interna
  só vai para o log como tipo.
- **Sem efeito colateral**: as rotas e o chat não alteram dados externos.
- **Testes herméticos**: nenhum teste chama a rede real nem usa credencial real.
  A borda HTTP é substituída por dublê.

## Riscos

- **Token vazando em log ou resposta**: mitigação por lista fechada de campos,
  proibição de logar cabeçalhos e teste que procura a string do token.
- **Token expirado ou revogado**: mitigação com `401`/`403` → mensagem clara e
  log de tipo; o usuário renova a credencial no `.env`.
- **Limite de taxa da API**: mitigação com limite de itens, resposta clara
  `rate_limited` e sem repetição automática.
- **Latência extra no turno**: mitigação com prazo curto, consulta só em pedido
  explícito e falha rápida.
- **Injeção de prompt por título de issue/evento**: mitigação com bloco marcado
  como dado e instrução de descarte.
- **Escopo de token amplo demais**: mitigação documentando fine-grained e
  `calendar.readonly`, sem escopo de escrita.
- **Mudança de contrato das APIs**: mitigação com parser tolerante, lista de
  campos e teste por fixture gravada em JSON.
- **Calendário com fuso diferente**: mitigação com RFC 3339 e fuso local; exibir
  o horário como veio da API, sem converter duas vezes.

## Critérios de aceite

- [x] Com `JARVIS_GITHUB_ENABLED=false` e
      `JARVIS_GOOGLE_CALENDAR_ENABLED=false`, o chat e as rotas atuais ficam
      iguais e a suíte existente continua verde.
- [x] `GET /api/integrations/status` mostra as duas integrações, `enabled`,
      `configured` e os limites, sem nenhum segredo.
- [x] Com a flag desligada, as rotas de dados devolvem `403`/`integration_disabled`
      e o pedido no chat responde fixo, sem chamar o modelo.
- [x] Sem credencial com a flag ligada, rota e chat devolvem mensagem clara de
      configuração ausente; sem erro 500 e sem chamada de rede.
- [x] GitHub lista issues atribuídas e pull requests abertas com os campos
      fechados, até `JARVIS_EXTERNAL_MAX_ITEMS`.
- [x] Google Calendar renova o token em memória, lista eventos até o limite de
      dias e itens e não expõe descrição, participantes ou anexos.
- [x] Host fora da lista, URL sem HTTPS, redirecionamento e credencial na URL
      são recusados antes de qualquer chamada.
- [x] Resposta acima de `JARVIS_EXTERNAL_MAX_RESPONSE_BYTES` ou sem JSON gera
      `invalid_response`; prazo gera `timeout`.
- [x] O bloco do prompt respeita `JARVIS_EXTERNAL_MAX_OUTPUT_CHARS` e instrui a
      tratar o conteúdo como dado não confiável.
- [x] Token do GitHub, client secret e refresh token não aparecem em resposta
      de rota, log nem contexto do prompt.
- [x] Falha de rede, `401`, `403`, `429` e resposta inválida nunca derrubam o
      turno nem geram erro 500.
- [x] Todos os testes da fase usam dublê de HTTP, sem rede e sem credencial
      real; suíte completa verde.
- [x] Nenhuma rota ou comando de escrita externa existe nesta fase.
- [x] `.env.example`, `README.md`, `docs/contrato-http.md`, `docs/TASKS.md`,
      `docs/PROGRESS.md` e o plano de teste manual atualizados.
- [ ] Validação manual registrada em `docs/PROGRESS.md`, com tempo de resposta
      e falhas observadas.

## Ordem de implementação

1. Configuração no `Settings` e `.env.example` (flags `false`, limites).
2. `external_http.py` e testes de host, HTTPS, redirecionamento, prazo e bytes.
3. `github_client.py` e testes com fixtures gravadas.
4. `google_calendar.py` e testes de troca de token, expiração e eventos.
5. `external_context.py`, integração no chat e `PromptBuilder`.
6. Rotas em `routes_http.py` e testes de status, `403`, `503` e campos.
7. Documentação: `README.md`, `docs/contrato-http.md`, `docs/TASKS.md`,
   `docs/PROGRESS.md`.
8. Plano de teste manual `test_plans/PHASE_7_EXTERNAL_INTEGRATIONS.md` e
   validação manual.

## Testes previstos

- `tests/test_external_http.py`: host fora da lista, HTTP sem TLS,
  redirecionamento, URL com credencial, método não permitido, prazo, limite de
  bytes, JSON inválido e erros mapeados.
- `tests/test_github_client.py`: cabeçalhos e token, parsing de issues e pulls,
  limite de itens, `owner`/`repo` inválidos, `401`, `403`, `429`, resposta sem
  JSON e token ausente.
- `tests/test_google_calendar.py`: troca de refresh token, cache em memória,
  renovação antes de expirar, parsing de evento com data e com dia inteiro,
  lista fechada de campos, `days` inválido, falha de token e falha de API.
- `tests/test_external_chat.py`: pedidos reconhecidos, flag desligada, credencial
  ausente, bloco no prompt, teto de caracteres, falha do provedor sem quebrar o
  turno e sem chamar o modelo quando a resposta é fixa.
- `tests/test_integrations_routes.py`: status sem segredo, `403`, `422`, `503`,
  `429`, respostas de sucesso e ausência de rota de escrita.
- `tests/test_prompt_builder.py`: bloco de dados externos e instrução de dado
  não confiável, mantendo o prompt atual quando não há bloco.

## Teste manual previsto

Criar `test_plans/PHASE_7_EXTERNAL_INTEGRATIONS.md` com casos para:

1. Status com as duas flags `false` e com uma flag `true` sem credencial.
2. Flag desligada: rota `403` e comando no chat com resposta fixa.
3. GitHub real com token de leitura: issues atribuídas e pull requests de um
   repositório.
4. Google Calendar real com refresh token: agenda de hoje e próximos eventos.
5. Erro de credencial: token inválido não quebra o turno e não vaza token.
6. Log: sem token, sem título de issue/evento e só com tipo de erro.

O plano de teste manual só é escrito depois da implementação, para registrar
também os nomes reais das respostas.
