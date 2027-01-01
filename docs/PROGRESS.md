# PROGRESS

Registro do estado atual do projeto, decisões tomadas e próximos passos.
Leia junto com PROJECT_CONTEXT.md, ARCHITECTURE.md, ROADMAP.md, AI_RULES.md e TASKS.md para entender o projeto e seu status antes de qualquer decisão.

---

# F71-08 - Restringir fechamento de processo à allowlist (01/01/2027)

Fecha o achado A4 da auditoria da Fase 5: `close_program(pid)` deixa de
aceitar qualquer PID não protegido e passa a exigir nome atual na allowlist.
F71-09 continua aberto e não foi iniciado.

## O que foi entregue

- **Consulta exata por PID** — `_resolve_process(pid, run)` em
  `jarvis/automation/processes.py` consulta o PID exato (`tasklist /FI "PID eq
  <pid>" /FO CSV /NH` no Windows, `ps -p <pid> -o comm=` no Unix) sem usar a
  listagem truncada. `None` só quando a consulta foi bem-sucedida e o PID não
  existe; falha do comando vira `CapabilityUnavailable`, sem matar nada.
- **Pré-validação reutilizável** — `validate_close_target(pid, policy, run=...)`
  confere PID > 0, proteção (próprio JARVIS, pai, PID ≤ 4 no Windows),
  existência e `policy.ensure_program(nome atual)`. Na allowlist devolve
  `{"pid", "program"}`; fora, script ou nome inválido levanta
  `ProgramNotAllowed`; PID inválido/protegido/inexistente levanta `ValueError`.
- **Revalidação antes do kill** — `close_program` faz, em ordem: automação
  ligada, confirmação interna, pré-validação, nova resolução do PID e
  exigência de mesmo PID + mesmo nome normalizado. Se o processo sumiu ou o
  PID foi reutilizado por outro nome, recusa sem matar.
- **Fechamento sem árvore** — Windows usa `taskkill /PID <pid> /F`, sem `/T`;
  Unix envia `SIGTERM` somente ao PID validado, sem grupo. Se o comando falhar
  e o processo continuar vivo com o mesmo nome, erro estável
  (`CapabilityUnavailable`); se a consulta confirmar ausência, trata como
  fechado. Retorno inclui `{"action": "close", "pid", "program"}` e o log
  registra programa + PID.
- **Rota HTTP** — `POST /api/automation/processes/close` pré-valida o alvo
  antes de emitir `confirmation_token`: alvo inválido responde `422` sem
  confirmar; alvo válido mantém o fluxo em dois passos da F71-05 e revalida
  ao fechar. Com confirmação desligada, pré-validação e revalidação continuam.
- **Chat** — `_close_program` resolve o nome pela allowlist/apelido, usa
  correspondência exata de nome normalizado (sem substring), pede confirmação
  com programa e PID quando há um único processo e, com vários PIDs do mesmo
  programa, lista os PIDs sem criar pendência. Programa fora da allowlist não
  vira alvo.
- **Testes** — `tests/test_automation_processes.py`,
  `tests/test_automation_commands.py` e `tests/test_automation_routes.py`
  cobrem permitido, fora da allowlist, inexistente, protegidos, script,
  allowlist com extensão nos dois sentidos, reuso de PID, processo que some na
  revalidação, Windows sem `/T`, Unix só no PID, falha de consulta, pré-validação
  da rota, dois passos com troca de nome, chat exato/ambiguado/fora da
  allowlist/substring e regressões de automação desligada e confirmação,
  contando chamadas de kill nas recusas.
- **Documentação** — `docs/contrato-http.md` (regra de fechamento, retorno com
  `program`) e esta seção.

## Limitação residual

Existe janela teórica de TOCTOU entre a última consulta de nome/PID e o kill
(reuso de PID). A revalidação reduz a janela, mas não elimina a corrida.

## Validação

- Testes focados (`processes`, `safety`, `commands`, `routes`): `156 passed`.
- Suíte completa (`python -m pytest -q`): `829 passed`.
- `git diff --check`: sem erros.

## Revisões

- **QA Test Engineer** — matriz permitido/fora/inexistente/protegido/reuso/
  ambíguo/rota/chat conferida nos testes focados; sem achado bloqueante.
- **Code Reviewer** — conferido parse CSV do `tasklist`, `ps` por PID, ordem de
  revalidação, contrato da rota e retorno com `program`; sem achado bloqueante.
- **Security Reviewer** — conferidos bypass por substring, PID reutilizado,
  allowlist com script, árvore de processos (sem `/T`/grupo), confirmação para
  alvo inválido e nome parecido; limitação residual de TOCTOU registrada.
  Sem achado bloqueante.

---

# F71-07 - Revalidar redirects de download (01/01/2027)

Fecha o achado A3 da auditoria da Fase 5 para o download da automação. A4
(fechar PID sem vínculo com allowlist) continua aberto (F71-08/F71-09).

## O que foi entregue

- **Sem redirect automático** — `download_file` usa um `HTTPRedirectHandler`
  local (`_NoRedirect`, `redirect_request` devolve `None`) como opener
  padrão; redirecionamentos aparecem como status `301/302/303/307/308`.
- **Loop manual validado por salto** — constante
  `MAX_DOWNLOAD_REDIRECTS = 5`. Antes da primeira requisição e de cada
  salto a URL passa por `validate_url` (só `http`/`https`, com host e sem
  credencial) e `ensure_public_host` (resolver injetável nos testes, padrão
  `host_addresses`). `Location` ausente/vazio é erro; relativo é resolvido
  com `urljoin`; downgrade `https -> http` é recusado; `http -> https` e
  mesmo esquema para host público são aceitos. O sexto salto não é seguido.
- **Resposta final e escrita** — só grava depois de resposta final
  não-redirect com status `200`–`299`. `Content-Length` presente é validado
  (inválido/negativo/maior que o limite recusa antes de gravar); ausente
  continua aceito com limite durante a leitura em chunks. Qualquer falha
  remove o parcial; falha antes da resposta final não cria arquivo.
- **Retorno e log** — `url` retornada e logada é a URL final efetivamente
  baixada; `action`, `path` e `bytes` mantidos. Log não inclui header,
  cookie ou credencial.
- **Testes** — `tests/test_automation_browser.py` cobre download direto,
  redirect público absoluto/relativo, redirect como `HTTPError`, local,
  privado (`10`, `172.16`, `192.168`, link-local), host que resolve para
  privado, esquema proibido, credencial, downgrade, sem `Location`, salto
  demais, status final `404`/`500`, `Content-Length` acima/inválido, corpo
  acima do limite, destino existente, URL inicial local e automação
  desligada, contando chamadas do opener nas recusas.

## Limitação conhecida

A validação de DNS ocorre antes da conexão feita pelo urllib, então existe
janela teórica de DNS rebinding/TOCTOU entre resolver e conectar — a mesma
limitação do `page_reader`. F71-07 fecha o redirect sem revalidação; não há
pinagem de IP e o SSRF não está "totalmente resolvido".

## Validação

- Focados (`tests/test_automation_browser.py`, `tests/test_web_page_reader.py`,
  `tests/test_automation_routes.py`): `88 passed`. Não existe
  `tests/test_net_safety.py`; a regressão de net safety é coberta via
  `test_automation_browser.py` e `test_web_page_reader.py`.
- Suíte completa (`python -m pytest -q`): `807 passed`.
- `git diff --check`: sem erros.

## Revisões

- **QA Test Engineer** — matriz direto/redirect público/relativo/local/
  privado/esquema/downgrade/limite/erro executada nos testes focados; sem
  achado bloqueante.
- **Code Reviewer** — loop, fechamento de respostas/`HTTPError`, contrato do
  opener injetável (`Request` + `timeout`) e retorno com URL final; sem
  achado bloqueante.
- **Security Reviewer** — tentativa de bypass por `Location` relativo,
  credencial, esquema alternativo, downgrade, cadeia longa, host que resolve
  para privado e `Content-Length` mentiroso; sem achado bloqueante.

---

# F71-06 - Abrir programa sem argumentos livres (01/01/2027)

Fecha o achado A2 da auditoria da Fase 5 para abertura de programas.
A3 (redirect de download) e A4 (fechar PID sem vínculo com allowlist)
continuam abertos (F71-07 a F71-09).

## O que foi entregue

- **Sem `args` de ponta a ponta** — `AutomationProcessOpenRequest` perdeu o
  campo `args` (com `extra="forbid"`, pedido com `args` responde `422` sem
  executar); a rota chama `processes.open_program(payload.program, policy)` e
  `open_program` não aceita mais `args`. O launcher recebe uma lista com um
  único item, o executável resolvido. Nenhum chamador interno passa
  argumento; o chat continua chamando `open_program(target, policy)` e texto
  como `abra chrome https://exemplo` ou `abra code C:\projeto` é recusado.
- **Extensões no Windows** — `_WINDOWS_EXECUTABLE_EXTS` virou `(.exe, .com)`;
  `_find_executable` procura só essas extensões, recusa resultado com outra
  extensão mesmo que `shutil.which` devolva algo diferente (comparação sem
  caixa) e, fora do Windows, recusa resultado terminado em `.bat`, `.cmd`,
  `.ps1`, `.vbs`, `.js` ou `.sh` mantendo executável Unix sem extensão.
- **Validação do nome e da allowlist** — `_normalize_program` em
  `jarvis/automation/safety.py` recusa vazio, `/`, `\`, `:`, aspas, crase,
  metacaracteres de shell (`; & | < > ^ % $`), quebra de linha, controle,
  início com `-` ou `/` e extensão diferente de `.exe`/`.com` (inclusive
  `.bat`, `.cmd`, `.ps1`, `.lnk` e extensão dupla `evil.exe.bat`). Remove só
  `.exe`/`.com`, resolve apelido (inclusive com espaço, como `bloco de
  notas`) e compara com allowlist normalizada; entrada inválida da allowlist
  é ignorada (`evil.bat` não autoriza `evil`) e não aparece em
  `Permitidos:`.
- **Documentação** — `docs/contrato-http.md` (abertura só com `program`,
  `args` desconhecido → `422`), `README.md` e `.env.example` (allowlist é de
  nome `.exe`/`.com` no Windows, sem argumentos nem scripts).
- **Testes** — `tests/test_automation_processes.py`,
  `tests/test_automation_safety.py`, `tests/test_automation_commands.py` e
  `tests/test_automation_routes.py` cobrem HTTP com/sem `args`, assinatura
  interna, launcher com lista de um item, Windows `.exe`/`.com`, ausência de
  `.bat`/`.cmd`, resultado com extensão errada, script na allowlist,
  allowlist `.exe` nos dois sentidos, flag, caminho, URL, metacaractere,
  chat com alvo, apelido válido, fora da allowlist, automação desligada e
  regressões da F71-05.

## Validação

- Focados (`processes`, `safety`, `commands`, `routes`, `aliases`, `folders`):
  `146 passed`.
- Suíte completa (`python -m pytest -q`): `779 passed`.
- `git diff --check`: sem erros.

## Revisões

- **QA Test Engineer** — conferiu a matriz HTTP/chat/interno, extensões e
  allowlist nos testes focados; sem achado bloqueante.
- **Code Reviewer** — conferiu chamadores de `open_program`, schema, rota e
  contrato; nenhum `args` residual fora do teste de assinatura.
- **Security Reviewer** — testou flag, caminho, URL, metacaractere, extensão
  dupla, allowlist com script e `which` devolvendo script; sem achado
  bloqueante.

---

# F71-05 - Autenticação e confirmação da automação (01/01/2027)

Fecha o achado A1 da auditoria da Fase 5 nas rotas `/api/automation` e na
confirmação do chat. A2/A3/A4 continuam abertos (F71-06 a F71-09).

## O que foi entregue

- **Token local** — `JARVIS_AUTOMATION_TOKEN` em `jarvis/core/config.py` e
  `.env.example` (vazio por padrão; se preenchido, mínimo de 32 caracteres e
  valor curto é erro de configuração). Todas as rotas `/api/automation/*`
  exigem `X-JARVIS-Automation-Token` comparado em tempo constante. Sem token
  configurado: `503 automation_token_not_configured`; ausente/errado: `401
  automation_unauthorized`; token não é aceito por query, corpo ou cookie.
- **Origem local** — `is_local_origin` em `jarvis/ui/middlewares.py` (usado
  também por `is_allowed_ws_origin`, sem mudar o comportamento do WebSocket).
  Nas rotas de automação, `Origin`/`Referer` de origem externa ou
  `Sec-Fetch-Site: cross-site` devolvem `403 automation_origin_forbidden`
  mesmo com token correto. Cliente local sem `Origin`/`Referer` continua
  aceito com token.
- **Confirmação em dois passos** — schemas de automação passam a rejeitar
  campo desconhecido (`extra="forbid"`) e `confirm: bool` foi removido de
  processo e arquivo; entrada agora é `confirmation_token` opcional. Ações
  destrutivas HTTP (`processes/close`, `files` delete e `create` com
  `overwrite=true` em destino existente) respondem `409
  confirmation_required` com token aleatório, expiração de 60 s e uso único,
  vinculado à rota e ao payload canônico, guardado só como hash em memória
  (teto de 128, relógio monotônico injetável). Com confirmação desligada, a
  ação autenticada executa sem token de confirmação.
- **Chat** — `_CONFIRM_WORDS` passa a ser somente `sim`, `confirmo` e
  `autorizo`; palavras fracas não confirmam. `PendingAction` ganha expiração
  com relógio monotônico injetável e TTL de 120 s. Pendência expirada não
  executa nem com palavra forte e responde `A confirmação expirou. Repita o
  comando.`; outra mensagem descarta a pendência como antes.
- **Documentação** — `docs/contrato-http.md` (header, origem, erros e
  confirmação em dois passos), `.env.example` e `README.md` (sem valor de
  exemplo).
- **Testes** — `tests/test_automation_routes.py`, `tests/test_automation_commands.py`
  e `tests/test_config.py` cobrem token ausente/curto/correto, origem externa,
  local e sem origem, `Sec-Fetch-Site`, `confirm: true` rejeitado, dois passos
  para delete/close/overwrite, token vinculado, reutilizado e expirado,
  confirmação desligada, palavras fortes/fracas, TTL do chat e não vazamento
  de segredo em status, erro, log e `system_events`.

## Revisões

- **QA Test Engineer** — conferiu a matriz auth/origem/confirmação/TTL e as
  evidências dos comandos abaixo; sem achado bloqueante.
- **Code Reviewer** — revisou diff, contrato, schemas, chamadores e docs; sem
  achado bloqueante.
- **Security Reviewer** — conferiu bypass por header ausente, origem externa,
  token em query, `confirm: true`, payload trocado, replay, expiração e
  vazamento em log/status; sem achado bloqueante.

## Validação

- Testes focados (`python -m pytest tests/test_automation_routes.py tests/test_automation_commands.py tests/test_config.py tests/test_cors.py tests/test_automation_safety.py -q`): **90 passed**, exit 0 (12,33 s), em 01/01/2027.
- Suíte completa (`python -m pytest -q`): **721 passed**, exit 0 (86,44 s), em 01/01/2027.
- `git diff --check`: sem erros, exit 0.
- **Validação manual**: não executada nesta tarefa. O cliente HTTP externo que
  chamar `/api/automation` precisa configurar o token local; o frontend
  estático não recebeu segredo.

---

# F71-03 - Calendar: dia civil local e truncamento (01/01/2027)

Corrige a semântica da agenda do Google Calendar: “agenda de hoje” cobre o
restante do dia civil local, e o resultado sinaliza truncamento na rota e no
chat.

## O que foi entregue

- **Cliente Calendar** — `CalendarEventsResult(items, truncated)` (dataclass
  congelada) em `jarvis/integrations/google_calendar.py`.
  `list_upcoming_events(days)` continua janela móvel de agora até
  agora + `days` dias (1 a 30) e passa a devolver o resultado tipado.
  Novo `list_today_events()`: `timeMin` é agora e `timeMax` é a próxima
  meia-noite na data civil local (`datetime.combine(current.date() + 1 dia,
  time.min, tzinfo=current.tzinfo)`), não `agora + 24h`. Consulta comum em
  `_list_events(time_min, time_max)`.
- **Truncamento** — a consulta pede `maxResults = limite + 1`, converte no
  máximo `JARVIS_EXTERNAL_MAX_ITEMS` eventos válidos (ignora entradas que não
  sejam `dict`) e marca `truncated=true` quando há evento válido além do
  limite ou quando a resposta traz `nextPageToken` não vazio. O token não é
  seguido nem exposto.
- **Chat** — `ExternalRequest` ganhou `scope` (`today`/`upcoming`, padrão
  `upcoming`). “agenda de hoje” gera `scope=today`; “minha agenda” e “próximos
  compromissos” continuam `scope=upcoming, days=7`. `ConversationManager`
  chama `list_today_events()` ou `list_upcoming_events(days)`.
  `format_calendar_events(..., truncated=False)` adiciona aviso curto quando
  truncado, sem inventar total.
- **Rota** — `GET /api/integrations/calendar/events` devolve
  `{items, truncated}`; aceita `?days=` (1 a 30), `?scope=today` e
  `?scope=upcoming`. `scope` inválido e `scope=today` com `days` devolvem
  `422`/`invalid_request`.
- **Testes** — `tests/test_google_calendar.py`, `tests/test_external_chat.py` e
  `tests/test_integrations_routes.py` cobrem hoje à tarde, hoje perto da
  meia-noite, transição de fuso (data civil, não +24h), próximos dias
  inalterados, detecção no chat, truncamento por item extra, limite exato,
  `nextPageToken` sem exposição, entrada não `dict`, rota com `scope`/`days`
  e campos fechados/segredos.
- **Documentação** — `docs/contrato-http.md` e `docs/PHASE_7_PLAN.md`.

## Revisões

- **QA Test Engineer** — conferiu janelas de meia-noite/fuso, truncamento por
  item extra e por `nextPageToken`, rota/chat e evidências dos comandos abaixo.
  Sem achado bloqueante.
- **Code Reviewer** — revisou diff, contrato, chamadores e fakes; sem achado
  bloqueante.
- **Security Reviewer** — revisou allowlist de hosts (inalterada), tokens,
  campos fechados, `nextPageToken` e conteúdo externo no prompt; sem achado
  bloqueante.

## Validação

- Testes focados (`pytest tests/test_google_calendar.py tests/test_external_chat.py tests/test_integrations_routes.py -q`): **67 passed**, exit 0 (4,27 s), em 01/01/2027.
- `pytest tests/test_external_http.py -q`: **23 passed**, exit 0 (0,11 s), em 01/01/2027.
- Suíte completa (`pytest -q`): **692 passed**, exit 0 (66,81 s), em 01/01/2027.
- `git diff --check`: sem erros, exit 0.
- **Validação manual**: não executada nesta tarefa. TC-01–TC-10 continuam
  pendentes (F71-10).

---

# F71-02 - Paginação das issues atribuídas do GitHub (01/01/2027)

Corrige `GitHubClient.list_assigned_issues()` para que pull requests misturadas
na resposta de `GET /issues` não reduzam o número de issues devolvido quando
ainda há issues nas páginas seguintes.

## O que foi entregue

- **Cliente GitHub** — `list_assigned_issues()` pagina `GET /issues` com
  `filter=assigned`, `state=open`, `per_page=limit` e `page=1..10`
  (`_MAX_ASSIGNED_ISSUE_PAGES = 10`), montando a página localmente no mesmo
  host/caminho permitidos. Descarta entradas que não sejam `dict` ou com
  `pull_request`. Para ao completar o limite, numa página vazia/curta ou após
  10 páginas. Erro ou payload inválido em qualquer página aborta a operação
  com o erro estável existente, sem resultado parcial. Continua somente
  leitura, com campos fechados e sem expor o token.
- **Resultado** — novo `AssignedIssuesResult(items, truncated)`
  (`dataclass` congelada) no próprio cliente. `truncated=true` quando as 10
  páginas são consumidas com a última cheia e o limite não foi completado.
- **Rota HTTP** — `GET /api/integrations/github/issues` devolve
  `{items, truncated}`. `list_open_pull_requests()` não mudou.
- **Chat** — `format_github_issues()` aceita `truncated` e adiciona aviso curto
  de que a busca atingiu o limite de páginas e pode haver mais issues, sem
  inventar total.
- **Testes** — `tests/test_github_client.py`, `tests/test_external_chat.py` e
  `tests/test_integrations_routes.py` cobrem PRs na primeira página, página
  mista, fim antes do limite, teto de 10 páginas, limite completado na última
  página, erro/payload inválido em página posterior, campos fechados, token
  ausente, rota com `truncated` e aviso no chat.
- **Documentação** — `docs/contrato-http.md` e `docs/PHASE_7_PLAN.md`.

## Validação

- Testes focados (`pytest tests/test_github_client.py tests/test_external_chat.py tests/test_integrations_routes.py -q`): **65 passed**, exit 0 (8,20 s), em 01/01/2027.
- `pytest tests/test_external_http.py -q`: **23 passed**, exit 0 (0,35 s), em 01/01/2027.
- Suíte completa (`pytest -q`): **682 passed**, exit 0 (108,12 s), em 01/01/2027.
- `git diff --check`: sem erros, exit 0.
- **Validação manual**: não executada nesta tarefa. TC-01–TC-10 continuam
  pendentes (F71-10).

---

# Fase 7.1 - Integrações externas: GitHub e Google Calendar (30/12/2026)

Primeira rodada da PHASE 7 (External Integrations). Somente leitura e desligada
por padrão (`JARVIS_GITHUB_ENABLED=false`,
`JARVIS_GOOGLE_CALENDAR_ENABLED=false`).

## O que foi entregue

- **Cliente HTTP comum** — `jarvis/integrations/external_http.py`
  (`ExternalHttpClient`, `ExternalIntegrationError`): só HTTPS, host exato em
  lista permitida, sem credencial na URL, sem redirecionamento, só `GET` e
  `POST`, prazo, limite de bytes, só `application/json` e códigos estáveis.
- **GitHub** — `jarvis/integrations/github_client.py` (`GitHubClient`):
  `list_assigned_issues()`, `list_open_pull_requests(owner, repo)` e
  `status()`; token em `Authorization: Bearer`; `owner` e `repo` validados por
  `^[A-Za-z0-9_.-]+$`; campo fechado por item; pull requests excluídas da
  listagem de issues.
- **Google Calendar** — `jarvis/integrations/google_calendar.py`
  (`GoogleCalendarClient`): troca do refresh token em
  `https://oauth2.googleapis.com/token`, access token só em memória renovado
  quando faltam menos de 60 s, `list_upcoming_events(days)` com `days` de 1 a
  30, `calendar_id` validado, RFC 3339 com fuso local e campos fechados (sem
  descrição, participantes ou anexos).
- **Contexto externo** — `jarvis/integrations/external_context.py`: reconhece
  `minhas issues no github`, `issues atribuídas a mim`,
  `pull requests abertas em <owner>/<repo> no github`, `minha agenda`,
  `agenda de hoje`, `próximos compromissos` e `o que tenho no calendário`;
  monta o bloco limitado por `JARVIS_EXTERNAL_MAX_OUTPUT_CHARS`.
- **Chat** — `ConversationManager` liga o contexto externo ao turno; com a
  flag desligada responde fixo com modelo `external`, sem chamar o modelo; sem
  credencial responde que a integração não está configurada; falha de rede ou
  de API vira linha de falha no prompt e o turno continua; o log guarda só o
  provedor e o tipo do erro.
- **Prompt** — `PromptBuilder.build_system_prompt` recebe
  `external_context` e adiciona o bloco `Dados externos:` com a instrução de
  tratar o texto como dado não confiável e não inventar itens. Sem bloco, o
  prompt fica igual ao anterior.
- **Rotas** — `GET /api/integrations/status`,
  `GET /api/integrations/github/issues`,
  `GET /api/integrations/github/repos/{owner}/{repo}/pulls` e
  `GET /api/integrations/calendar/events`. Erros estáveis: `403`
  `integration_disabled`, `422` `invalid_request`, `503`
  `integration_not_configured`, `503` `integration_unavailable`, `503`
  `integration_timeout` e `429` `integration_rate_limited`.
- **Configuração** — flags e limites novos em `jarvis/core/config.py` e
  `.env.example`.
- **Testes** — `tests/test_external_http.py`, `tests/test_github_client.py`,
  `tests/test_google_calendar.py`, `tests/test_external_chat.py`,
  `tests/test_integrations_routes.py` e `tests/test_prompt_builder.py`, todos
  com dublê de HTTP e fixtures JSON em `tests/fixtures/`.
- **Documentação** — `README.md`, `docs/contrato-http.md`, `docs/TASKS.md`,
  `docs/PHASE_7_PLAN.md` e
  [test_plans/PHASE_7_EXTERNAL_INTEGRATIONS.md](../test_plans/PHASE_7_EXTERNAL_INTEGRATIONS.md).
  Script de apoio: `scripts/check_external_integrations.py`
  (`--message "..."` testa o chat).

## Validação

- Testes focados da fase: **107 passed** (inclui `tests/test_prompt_builder.py`),
  exit 0 (8,82 s), em 30/12/2026.
- Suíte completa (`pytest -q`): **668 passed**, exit 0 (103,15 s), em
  30/12/2026.
- **Validação manual**: pendente. Roteiro em
  `test_plans/PHASE_7_EXTERNAL_INTEGRATIONS.md` (TC-01 a TC-10). O registro de
  tempo e falhas vai na seção 6 do roteiro e depois nesta seção.

---

# Limpeza de código morto (30/12/2026)

Aplicação dos 38 itens classificados como 🟢 (seguro para remover) no relatório
do `dead-code-detector`. Nada da categoria 🟡 (público/órfão) ou 📦
(dependências) foi removido.

## O que foi alterado

- **App e scripts** — imports sem uso retirados de `jarvis/vision/ocr.py`
  (`Tuple`), `jarvis/voice/audio_utils.py` (`Optional`) e
  `jarvis/voice/voice_conversation.py` (`WakeWordError`). Em
  `scripts/evaluate_vad.py` saiu a chamada descartada
  `reference = simulate_current(...)`. Em `scripts/test_wake_word_wav.py` o
  parâmetro `hit_phrase` virou `_hit_phrase`.
- **Frontend** — import `speakableText` retirado de
  `jarvis/ui/tanstack/src/routes/index.tsx` (a função continua em
  `voice.ts`). Parâmetro `url` virou `_url` em `screen-capture.test.ts`.
- **Testes** — imports e variáveis locais sem uso retirados de 11 arquivos de
  teste (incluindo `except Exception as e` → `except Exception` em
  `test_automation_edge_cases.py`). As chamadas `cm.chat(...)` foram mantidas
  em `test_memory_chat_integration.py`.

## Validação

- `pyflakes` nos 16 arquivos Python alterados: 0 avisos.
- `vulture --min-confidence 60 --exclude "jarvis/ui/tanstack"`: restam apenas
  itens 🟡 e falsos positivos já conhecidos.
- `tsc --noEmit --noUnusedLocals --noUnusedParameters`: 0 erros.
- Testes focados após a limpeza: **94 passed** (Python) e **10 passed**
  (`screen-capture.test.ts`).
- Suíte completa Python (`pytest -q`): **566 passed**, exit 0 (66,90 s),
  em 30/12/2026.
- Suíte completa do frontend (`vitest run`, `jarvis/ui/tanstack`):
  **78 passed** em 9 arquivos, exit 0 (5,79 s), em 30/12/2026.
- E2E (Playwright) não foi executado; `evaluate_vad.py` e
  `test_wake_word_wav.py` não têm teste automatizado.

---

# Fase 2 e Fase 6 - Preferências, base de conhecimento e atualização consolidada (30/12/2026)

Fechamento das pendências da Fase 2 ("Preferências pessoais" e "Armazenar
projetos/documentos/rotinas/conhecimentos aprendidos") e do último item da
Fase 6 ("Atualizar base de conhecimento"), na branch `feat/avatar-expressive`.

## O que foi entregue

- **Base de conhecimento** — `jarvis/memory/knowledge_base.py` (`KnowledgeBase`,
  `extract_knowledge_command`, `is_knowledge_refresh_command`). Guarda entradas
  tipadas (`projeto`, `documento`, `rotina`, `conhecimento`) em
  `knowledge_base.json` no diretório de memória, com deduplicação por tipo,
  título e conteúdo, limite de 500 entradas e resumo em texto para o prompt.
- **Integração no MemoryManager** — `save_knowledge`, `list_knowledge`,
  `delete_knowledge`, `knowledge_context`, `knowledge_status` e
  `refresh_knowledge_base`. Cada entrada nova vai para o índice vetorial com
  origem `knowledge` e papel `knowledge`; falha do índice não desfaz o JSON
  (o vetor é índice derivado). `refresh_knowledge_base` converte as
  descobertas salvas (`web_discoveries`) em entradas `conhecimento`, sem
  duplicar; a segunda chamada devolve `added: 0`.
- **Comandos no chat** — `lembre que meu projeto é X: ...`, `meu projeto é X`,
  `guarde o documento X: ...`, `minha rotina é ...`, `aprenda que ...` e
  `atualize a base de conhecimento`. Respondem fixo com modelo `conhecimento`,
  sem chamar o provedor. Com `JARVIS_KNOWLEDGE_ENABLED=false` nada é gravado e
  a resposta informa isso. Comandos de salvar pesquisa web continuam no fluxo
  da Fase 6.
- **Prompt** — `PromptBuilder.build_system_prompt` recebe `knowledge` e inclui
  o bloco "Base de conhecimento (projetos, documentos, rotinas e
  conhecimentos)" antes do perfil. `ConversationManager._knowledge_context`
  monta o bloco; falha da memória não derruba o turno.
- **Preferências pessoais** — `_extract_preference` também captura a forma
  negada ("não gosto de X" guarda "não gosto de X"; "não prefiro X" guarda
  "não prefiro X") e aceita "eu gosto de"/"eu prefiro". O campo `preferencias`
  do perfil `default` continua entrando no prompt via `profile_context`.
- **Rotas** — `GET /api/knowledge/status` e `POST /api/knowledge/refresh`
  (documentadas em `docs/contrato-http.md`). Com a flag desligada, a rota de
  atualização devolve `403`/`knowledge_disabled`; sem memória disponível,
  `503`/`knowledge_unavailable`.
- **Configuração** — `JARVIS_KNOWLEDGE_ENABLED` (padrão `true`) em
  `jarvis/core/config.py` e `.env.example`.
- **Testes** — `tests/test_knowledge_base.py` (18 testes): comandos, JSON
  (gravar, deduplicar, recarregar, remover), índice e busca semântica,
  remoção, atualização consolidada idempotente, contexto sem repetição e com
  teto, `forget_all_memories` limpando a base, chat e streaming, flag
  desligada, prompt, preferências positivas e negadas, rotas.
- **Revisão antes do commit** — resposta de atualização com singular/plural
  corrigido; `KnowledgeBase.context` para no teto sem montar o texto inteiro e
  não repete título igual ao conteúdo; `forget_all_memories` limpa a base JSON;
  `salve`/`salvar` soltos saíram dos comandos de conhecimento; propriedade
  `updated_at` sem uso removida.
- **Documentação** — `docs/TASKS.md`, `docs/ROADMAP.md`, `docs/contrato-http.md`,
  `docs/PROGRESS.md`, `README.md` e `test_plans/PHASE_6_WEB_INTELLIGENCE.md`
  atualizados.
- **Roteiro de teste manual** —
  [test_plans/PHASE_2_KNOWLEDGE_BASE_AND_PREFERENCES.md](../test_plans/PHASE_2_KNOWLEDGE_BASE_AND_PREFERENCES.md)
  com TC-01 a TC-24 e o roteiro rápido de 11 mensagens para validar no chat os
  comandos da base de conhecimento, as preferências pessoais, a atualização da
  base consolidada e as rotas `GET /api/knowledge/status` e
  `POST /api/knowledge/refresh`.

## Validação

- Testes focados (`tests/test_knowledge_base.py`, `tests/test_web_save.py`,
  `tests/memory-system-tests`, `tests/test_prompt_builder.py`,
  `tests/test_web_research.py`): **88 passed**, exit 0 (13,29 s), em 30/12/2026.
- Suíte completa (`pytest -q`): **564 passed**, exit 0 (152,65 s), em 30/12/2026.
- Frontend não foi alterado nesta rodada; a contagem registrada da última
  execução é **78 passed** (9 arquivos).
- Testes focados após a revisão (`tests/test_knowledge_base.py`,
  `tests/test_web_save.py`, `tests/memory-system-tests`,
  `tests/test_prompt_builder.py`): **63 passed**, exit 0 (7,19 s), em 30/12/2026.

## Validação manual do roteiro (29/12/2026, horário local -03:00)

Roteiro `test_plans/PHASE_2_KNOWLEDGE_BASE_AND_PREFERENCES.md` executado com
`ConversationManager` e rotas reais (`TestClient` de loopback), modelo
`gemini-3.5-flash-lite`, embeddings reais, rede real e diretório temporário.
Nada foi gravado na memória real do app. **24 de 24 casos PASS** (TC-01 a
TC-24). Evidências por caso na seção 8 do roteiro.

| Caso | Tempo | Resultado |
| --- | --- | --- |
| TC-01/TC-02 status e refresh pela rota | — | HTTP 200; `enabled: true`; `added: 0`, `total: 0`; `updated_at` preenchido |
| TC-03 flag desligada | 25,46 s | `enabled: false`; refresh 403 `knowledge_disabled`; chat `A base de conhecimento está desligada. Nada foi gravado.`; arquivo sem entradas; tempo é a carga única do modelo de embeddings |
| TC-04 projeto | 0,48 s | `Guardei na base de conhecimento (projeto): "Alpha".` |
| TC-05 documento | 0,21 s | `Guardei na base de conhecimento (documento): "Contrato".` |
| TC-06 rotina | 0,24 s | `Guardei na base de conhecimento (rotina): "estudar inglês toda manhã".` |
| TC-07 conhecimento | 0,35 s | `Guardei na base de conhecimento (conhecimento): "o servidor usa a porta 8001".` |
| TC-08 duplicado | 0,17 s | `Já estava na base de conhecimento...`; `total 4 -> 4` |
| TC-09/TC-10 conversa nova | 1,33 s / 1,02 s | `Seu projeto é o Alpha, um aplicativo em Python.`; `O servidor usa a porta 8001.` |
| TC-12 salvar descoberta web | 3,38 s + 0,33 s | busca real citou [1]; `Salvei a descoberta sobre "pesquise sobre energia solar no Brasil" na memória.` |
| TC-13/TC-14 atualizar base | 0,31 s / 0,18 s | `5 entradas no total, 1 nova`; depois `0 novas`, sem duplicar |
| TC-16 a TC-19 preferências | 1,17–2,08 s | `preferencias` ficou com `café sem açúcar`, `respostas curtas`, `não gosto de reuniões longas`, `não prefiro ruído alto` |
| TC-20 preferências em conversa nova | 1,78 s | resposta citou as 4 preferências |
| TC-21 capital da França | 0,89 s | `A capital da França é Paris.`; preferências inalteradas |
| TC-22 log | — | 9 linhas `Base de conhecimento:`, só tipo e `criada`/`ja existente`; nenhum vazamento |
| TC-23/TC-24 regressão | 0,14 s / 0,18 s | `Não há pesquisa nesta sessão para salvar.`; `Agora são 22:24. Hoje é terça-feira, 29/12/2026.` |

Nenhuma falha observada; nenhum ajuste de código foi necessário depois do
roteiro.

---

# Fase 6 - Web Intelligence (26/12/2026)

Implementação de `docs/PHASE_6_PLAN.md` na branch `feat/avatar-expressive`.
As capacidades novas ficam ligadas por padrão (decisão de 26/12/2026).

## O que foi entregue

- **Leitura de páginas** — `jarvis/integrations/page_reader.py`
  (`PageReader`, `PageContent`, `PageReadError`, `extract_text_from_html`,
  `extract_relevant`). Valida `validate_url` e `ensure_public_host` no primeiro
  pedido e em cada redirecionamento (até 3), recusa host local ou privado,
  aceita só `text/html`, `application/xhtml+xml` e `text/plain`, corta em
  `JARVIS_WEB_READ_MAX_BYTES` e `JARVIS_WEB_READ_MAX_CHARS`, extrai o texto
  visível sem `script`, estilo, navegação, rodapé ou formulário. O `charset`
  vem do cabeçalho, do BOM ou do `<meta>`; sem declaração, tenta UTF-8 e cai
  para `windows-1252` (páginas antigas em Latin-1). A fonte cita a URL final
  depois do redirecionamento. Flag `JARVIS_WEB_READ_ENABLED` (padrão `true`).
- **Resumo e extração** — `extract_relevant` escolhe as frases ligadas à
  consulta, na ordem do texto, com o início da página como reserva quando nada
  casa. Sem chamada extra ao modelo.
- **Pesquisa aprofundada e múltiplas fontes** —
  `jarvis/integrations/web_research.py` (`WebResearch`, `ResearchResult`,
  `ResearchSource`, `build_queries`, `format_research_context`). Até
  `JARVIS_WEB_RESEARCH_MAX_QUERIES` consultas determinísticas, remove URLs
  repetidas, aceita no máximo 2 URLs por domínio e põe domínios distintos
  primeiro. Fontes numeradas (`[1]`, `[2]`, ...) com título, URL, domínio e
  trecho, com teto `JARVIS_WEB_MAX_TOTAL_CHARS`. Página que falha é ignorada
  com log. Flag `JARVIS_WEB_RESEARCH_ENABLED` (padrão `true`).
- **Comparação de fontes** — com `JARVIS_WEB_COMPARE_ENABLED=true`, o contexto
  aponta trecho em comum entre domínios diferentes e o prompt pede para citar
  concordância e divergência pelos números. Com uma fonte só, informa que não
  há comparação.
- **Salvar descobertas** — `MemoryManager.save_discovery` grava consulta,
  resumo, URLs e data no índice vetorial (origem `web`) e na memória. A busca
  semântica recupera a descoberta. Comando no chat (`salve essa
  pesquisa`, `guarde isso`, `salve o que você encontrou sobre <assunto>`) só
  com `JARVIS_WEB_SAVE_ENABLED=true`, e só grava quando a última pergunta pediu
  busca ou pesquisa na web. Resposta sai com modelo `web`.
- **Prompt** — `PromptBuilder` inclui a instrução de tratar a página como dado
  não confiável e citar fontes; a instrução de comparação entra quando o modo
  está ativo.
- **Rota** — `GET /api/web/status` mostra flags e limites (documentada em
  `docs/contrato-http.md`).
- **Configuração** — flags novas em `jarvis/core/config.py`, `.env.example` e
  tabela do `README.md`.
- **Documentação** — `docs/TASKS.md` (Fase 6), `docs/ROADMAP.md` e
  `docs/PHASE_6_PLAN.md` atualizados.
- **Test plan manual** — `test_plans/PHASE_6_WEB_INTELLIGENCE.md` com 16
  casos (TC-01 a TC-16) e as 10 perguntas reais para o usuário validar.

## Validação

- Testes novos: `tests/test_web_page_reader.py`, `tests/test_web_research.py`
  e `tests/test_web_save.py` (rede simulada, sem acesso real).
- Suíte completa inicial: **538 passed**, exit 0 (97,04 s), em 26/12/2026.
- Frontend (`cd jarvis/ui/tanstack && npx vitest run`): **77 passed**
  (9 arquivos), exit 0 (7,54 s), em 26/12/2026. Nenhum arquivo de frontend
  foi alterado na Fase 6.
- E2E (`CI=1 npx playwright test`, com o frontend em `127.0.0.1:8080`):
  **75 passed + 1 flaky**, exit 0 (14,1 min), em 26/12/2026. O flaky foi o
  MS-24 (a resposta do chat não chegou em 60 s na 1ª tentativa; passou no
  retry). Sem relação com a Fase 6.
- Correção no servidor de teste `tests/e2e_server.py`: o MS-20 pede o
  reinício com a página aberta e o WebSocket dela conectado. O uvicorn sem
  prazo esperava essa conexão fechar para sempre; o reinício travava e
  MS-20 a MS-24 falhavam com `ECONNREFUSED`. O `timeout_graceful_shutdown=5`
  encerra a instância antiga e libera o reinício. Os 5 testes passaram na
  reexecução (**5 passed**, 1,1 min).
- Execuções intermediárias: a 1ª (sem frontend no ar) deu 69 passed e 7
  failed (`ERR_CONNECTION_REFUSED` em `127.0.0.1:8080`, testes de wake-word e
  voice-interrupt); a 2ª deu 70 passed, 1 flaky e 5 failed (MS-20 a MS-24)
  pelo travamento no reinício.
- Testes focados da Fase 6 após a validação real: **52 passed**, exit 0
  (3,99 s), em 26/12/2026.
- Suíte completa após as correções da validação real: **543 passed**
  (68,50 s), em 26/12/2026.
- Revisão pré-fechamento (26/12/2026): ajustes em `web_research.py`
  (domínio segue a URL final, mensagem de comparação sem concordância,
  comando de página sem assunto, log com domínio), `conversation_manager.py`
  (salvar exige pesquisa web na última pergunta; comparação só com fontes),
  `memory_manager.py` (falha na memória JSON não informa erro falso) e
  documentos (contagem de testes, padrões das flags e limites reais).
  1 teste novo. `pytest -q`: **544 passed**, exit 0 (100,88 s), em 26/12/2026.

## Validação real contra a internet (26/12/2026)

As cinco flags `JARVIS_WEB_*_ENABLED` ficaram `true` (valor padrão). A
validação usou `PageReader`, `WebSearch` e `WebResearch` direto, com rede
real e sem modelo de chat.

| Página | Tempo | Resultado |
| --- | --- | --- |
| `https://example.com/` | 0,29 s | 156 caracteres, título `Example Domain` |
| `http://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm` | 1,40 s | redirecionamento 302 HTTP → HTTPS seguido; Latin-1 sem charset no cabeçalho nem no `<meta>`; acentos corretos; 6000 caracteres; título `Constituição` |
| `https://pt.wikipedia.org/wiki/Brasil` | 0,60 s | 6000 caracteres; acentos e UTF-8 corretos |
| `https://www.gov.br/pt-br` | 0,40 s | 5058 caracteres; acentos corretos |
| `https://www.bbc.com/portuguese` | 0,36 s | 6000 caracteres; acentos corretos |

- `WebSearch` (`energia solar Brasil`): 5 resultados em 0,81 s.
- `WebResearch` (comparação, `compare o preço da energia solar no Brasil em
  várias fontes`): 2 consultas, 3 fontes lidas de domínios diferentes em
  3,44 s; contexto numerado com 12000 caracteres.
- Página direta do Planalto pela URL HTTP: 1 fonte em 3,32 s; a fonte cita a
  URL final HTTPS.

### Falhas encontradas e correções

1. **Mojibake em página Latin-1 sem charset declarado** — a página do Planalto
   não manda `charset` no cabeçalho nem no `<meta>`. O leitor decodificava tudo
   como UTF-8 e trocava os acentos por `�`. Correção em `page_reader.py`
   (`_decode_body`, `_sniff_charset`): aceita `charset` com aspas, lê BOM e
   `<meta>`, e sem declaração tenta UTF-8 estrito e cai para `windows-1252`.
2. **Fonte com URL antiga após redirecionamento** — a pesquisa citava a URL
   HTTP original em vez da URL final HTTPS. Correção em `web_research.py`: a
   fonte usa `page.url` (URL final).

Testes novos para as duas correções em `tests/test_web_page_reader.py`
(`charset` com aspas, `<meta>` e queda para `windows-1252`) e
`tests/test_web_research.py` (URL final após redirecionamento).

**Executado depois**: o chat completo com modelo (10 perguntas reais) e os
comandos de salvar estão na seção "Validação manual com modelo de chat
(26/12/2026, 20:24)".

## Validação manual sem modelo de chat (26/12/2026, 20:10)

Parte do roteiro `test_plans/PHASE_6_WEB_INTELLIGENCE.md` executada com rede
real, sem modelo de chat, com as cinco flags `JARVIS_WEB_*_ENABLED=true`.
O tempo é o da chamada direta, sem o turno do chat.

| Caso | Tempo | Resultado |
| --- | --- | --- |
| TC-01 `GET /api/web/status` | — | HTTP 200; as 5 flags `true`; limites 5, 8, 1048576, 6000, 3, 3, 12000 |
| TC-02 (parte) status com `JARVIS_WEB_READ_ENABLED=false` | — | `read_enabled: false`; demais flags `true` |
| TC-03 `https://example.com/` | 1,83 s | título `Example Domain`; 156 caracteres; domínio `example.com`; acentos ok |
| TC-04 Planalto HTTP | 1,43 s | 302 HTTP → HTTPS seguido; URL final HTTPS; título `Constituição`; 6000 caracteres; sem caractere inválido |
| TC-05 Wikipedia Brasil | 4,33 s | 6000 caracteres; acentos e UTF-8 corretos |
| TC-06 `http://127.0.0.1:8001/api/web/status` | 0,00 s | recusado: `O endereço não pode ser local ou privado.` |
| TC-07 `https://exemplo-que-nao-existe.invalid/` | 0,16 s | recusado: `Não foi possível resolver o host` |
| TC-08 busca `cotação do dólar hoje` | 1,72 s | 5 resultados; `wise.com`, `economia.uol.com.br`, `infomoney.com.br`; com resumo |
| TC-08 busca `previsão do tempo em São Paulo` | 1,59 s | 5 resultados; `climatempo.com.br`, `meteoblue.com` |
| TC-09 pesquisa aprofundada `energia solar no Brasil` | 6,02 s | 2 consultas; 3 fontes de 3 domínios (`portalsolar.com.br`, `solfacil.com.br`, `pt.wikipedia.org`) |
| TC-10 comparação `preço da energia solar` | 5,11 s | 3 fontes de 3 domínios; contexto 12000 caracteres; linha de comparação presente; citações `[1]` a `[3]` |
| Página direta Planalto (URL HTTP) | 1,05 s | 1 fonte; cita a URL final HTTPS; domínio `planalto.gov.br`; acentos corretos |
| TC-11/TC-12 memória: `save_discovery` + `semantic_search` em armazenamento temporário | 46,63 s + 0,48 s | descoberta salva com 3 fontes; sessão nova recuperou a descoberta (1 resultado) |
| TC-16 log | — | `Leitura da página falhou (PageReadError) em example.com.`; sem URL completa, consulta ou texto da página |

- O tempo do salvar inclui a carga do modelo de embeddings
  (`paraphrase-multilingual-MiniLM-L12-v2`), feita na primeira chamada.
- A descoberta de teste foi gravada em diretório temporário. Nada foi gravado
  na memória real do app.

### Falha encontrada e correção

- **Linha de comparação cortada no teto do contexto** — com 3 fontes longas,
  `format_research_context` gastava os 12000 caracteres no texto das fontes e
  cortava a linha de comparação no fim (`As fontes não trazem um trecho em
  comum...`). Correção em `jarvis/integrations/web_research.py`: o orçamento
  das fontes desconta a linha de comparação, que fica sempre no contexto.
  Teste novo `test_comparacao_fica_no_contexto_mesmo_com_teto_cheio` em
  `tests/test_web_research.py`.
- Testes focados da fase: **81 passed**, exit 0 (4,04 s).
- Suíte completa: **545 passed**, exit 0 (113,77 s), em 26/12/2026.

### Validação manual com modelo de chat (26/12/2026, 20:24)

Roteiro `test_plans/PHASE_6_WEB_INTELLIGENCE.md` executado no backend com
modelo real (`gemini-3.5-flash-lite`), rede real, embeddings reais e
armazenamento temporário. As cinco flags web ficaram no padrão (`true`).
O tempo é o do turno completo do `ConversationManager.chat`.

| Caso | Tempo | Resultado |
| --- | --- | --- |
| Q1/TC-15 `que horas são?` | 38,72 s | resposta local `Agora são 20:24. Hoje é sábado, 26/12/2026.`, modelo `relogio`; o tempo alto é a carga única do modelo de embeddings na indexação do primeiro turno |
| Q2 `qual a capital da França?` | 2,00 s | `A capital da França é Paris.` |
| Q3/TC-08 `pesquise a cotação do dólar hoje` | 3,07 s | `A cotação comercial do dólar está em torno de R$ 5,65 [1].`; sem domínio ou URL na resposta |
| Q4 `pesquise a previsão do tempo em São Paulo` | 2,43 s | citou Climatempo [1], meteoblue [2] e AccuWeather [5]; sem temperatura; página de `epe.gov.br` falhou e foi ignorada |
| Q5/TC-09 `pesquise a fundo energia solar no Brasil` | 8,67 s | a resposta citou só [2] (ANEEL); o contexto tinha 3 fontes de 3 domínios |
| Q6/TC-10 `compare o preço da energia solar no Brasil em várias fontes` | 7,86 s | apontou convergências e divergências com [1] e [2] |
| Q7/TC-11 `salve essa pesquisa` | 0,32 s | `Salvei a descoberta sobre "compare o preço da energia solar no Brasil em várias fontes" na memória.` |
| Q8/TC-03 `resuma a página https://example.com/` | 1,98 s | citou `example.com` e `Example Domain`, mas repetiu o bloco de fontes do contexto no início da resposta |
| Q9/TC-04 Planalto | 2,51 s | acentos corretos; citação [1]; a leitura anterior confirmou a URL final HTTPS |
| Q10/TC-05 Wikipedia Brasil | 2,41 s | acentos corretos |
| TC-12 conversa nova `o que você encontrou sobre energia solar?` | 2,16 s | resposta genérica; não usou a descoberta salva |
| TC-14 conversa vazia `salve essa pesquisa` | 0,14 s | `Não há pesquisa nesta sessão para salvar.` |
| TC-15 `que horas são?` em conversa nova | 0,14 s | resposta local, sem modelo e sem web |
| TC-02 `JARVIS_WEB_READ_ENABLED=false` + `leia a página https://example.com/` | 1,61 s | `Não foi possível acessar o conteúdo da página ...`; sem texto da página; turno sem erro |
| TC-13 `JARVIS_WEB_SAVE_ENABLED=false` + `salve essa pesquisa` | 1,54 s | nenhuma descoberta gravada (`semantic_search` vazio); o modelo respondeu `Salvo. ...` |
| TC-06 `leia a página http://127.0.0.1:8001/api/web/status` | 21,64 s | endereço local recusado; resposta sem o JSON da rota; turno sem erro 500 (o tempo alto é a carga única do modelo de embeddings) |
| TC-07 `resuma a página https://exemplo-que-nao-existe.invalid/` | 1,46 s | resposta informa que não foi possível ler a página; turno sem erro 500 |
| TC-16 log | — | validado em 26/12/2026, 20:12 (`logs/jarvis.log`); o log temporário do script não foi encontrado |

#### Falhas observadas e correções (26/12/2026, 21:00)

As seis falhas da tabela acima foram corrigidas e revalidadas com o modelo
real (`gemini-3.5-flash-lite`), rede real, embeddings reais e armazenamento
temporário. Nenhum dado real do app foi tocado.

- **AC-11/TC-12 — descoberta não recuperada no chat com a configuração padrão:**
  causa: `MemoryManager._create_embeddings` gerava vetores sem normalização
  (distância real 16,88) e `JARVIS_MEMORY_MIN_RELEVANCE=1.5` descartava o
  resultado. Correção: os embeddings agora são pedidos normalizados
  (`normalize_embeddings=True`); a coleção grava a marca
  `embeddings_normalized` (`VectorStore.embeddings_normalized`,
  `mark_embeddings_normalized`) e `MemoryManager._sync_embedding_model`
  reindexa uma vez um índice antigo sem a marca. Revalidação:
  `_semantic_memories("o que você encontrou sobre energia solar?", [])`
  devolveu 1 memória e o chat em conversa nova (4,18 s) usou a descoberta
  salva na resposta.
- **TC-13 — resposta enganosa com a flag desligada:** causa: com
  `JARVIS_WEB_SAVE_ENABLED=false`, `_discovery_reply` devolvia `None` e o
  modelo inventava `Salvo. ...`. Correção: o comando reconhecido responde
  fixo `O salvamento de descobertas está desligado. Nada foi gravado.`
  (modelo `web`), sem chamar o modelo. Revalidação: 0,31 s, nada gravado.
- **AC-08/TC-09 — uma fonte citada:** a instrução de web no prompt agora pede
  usar pelo menos duas fontes de domínios diferentes e `format_research_context`
  inclui essa linha quando há duas ou mais fontes. Revalidação:
  `pesquise a fundo energia solar no Brasil` (10,43 s) citou `[2]` e `[3]`
  e listou Portal Solar e a outra fonte com URL.
- **TC-08 — resposta sem domínio/URL:** o prompt e `format_web_context` agora
  exigem o domínio ou a URL de pelo menos uma fonte. Revalidação
  `pesquise a cotação do dólar hoje` (2,55 s): `R$ 5,65 [1, 4]` com Wise e
  G1 Economia e as URLs.
- **TC-03 — bloco de fontes vazado:** a instrução de web proíbe copiar
  cabeçalho, URLs e bloco de fontes para o início da resposta. Revalidação
  `resuma a página https://example.com/` (1,49 s): citou `example.com` e
  `Example Domain` sem repetir o bloco.
- **Q4 — previsão do tempo sem valor atual:** `needs_deep_research` agora
  reconhece `previsão do tempo` (lê as páginas) e o prompt pede os valores
  numéricos das fontes. Revalidação `pesquise a previsão do tempo em São
  Paulo` (8,68 s): 23°C a 35°C, chuva de 95%, 30,1 mm e dados do meteoblue [2].

Testes novos ou atualizados: `tests/test_web_save.py` (resposta com flag
desligada, reindexação de índice antigo e pedido de embeddings normalizados),
`tests/test_web_research.py` (instruções novas, linha de duas fontes e
previsão do tempo), `tests/test_web_realtime.py` (instrução de domínio).
Suíte completa: **548 passed**, exit 0 (157,52 s), em 26/12/2026.

---

# Melhoria da latência do chat de voz em cascata (24/12/2026)

Execução do plano `docs/plano-latencia-voz-cascata.md` na branch
`feat/avatar-expressive`.

## O que foi entregue

- **Fase 0** — `jarvis/voice/latency.py` (`LatencyTrace`), marcos
  `audio_end_recebido`, `stt_inicio`, `stt_fim`, `llm_primeiro_delta`, `llm_fim`,
  `tts_inicio`, `tts_fim`, `tts_primeira_frase_fim`, `audio_enviado`. Linha
  `[VOICE-LATENCY]` atrás de `JARVIS_VOICE_LATENCY_LOG` (padrão `false`).
  Frontend loga o TTFA (`audio_end` → `onplay`) com
  `VITE_JARVIS_LATENCY_LOG=1`.
- **Fase 1** — Whisper pré-carregado em thread de fundo
  (`JARVIS_STT_WARMUP`, padrão `true`; falha não derruba o app),
  `JARVIS_STT_BEAM_SIZE` (padrão 5; recomendo 1 no `.env.example`) e
  `JARVIS_STT_CPU_THREADS` (padrão 0 = biblioteca). `CAPTURE_SILENCE_MS`
  1200 → 800 ms.
- **Fase 2** — `jarvis/voice/sentence_splitter.py` (fatiador incremental com
  abreviações, decimais, milhares, reticências, aspas e corte antecipado).
  Canal `speech_audio` no protocolo v1 (`turn_id`, `seq`, `data` base64, `final`).
  O envelope `audio` do avatar vem do mesmo WAV tocado: fim da síntese
  duplicada. Fila de reprodução no frontend (`enqueueSpeech`/`hasPendingSpeech`),
  descarte de áudio de turno cancelado e fallback para `/api/voice/speak` /
  voz do navegador quando nenhum áudio chega. Flag `JARVIS_TTS_STREAMING`
  (padrão `true`; `false` restaura o caminho antigo inteiro).
- **Fase 4** — Modo voz no prompt (`PromptBuilder.voice_instruction`),
  `JARVIS_VOICE_MAX_TOKENS` (padrão 512) e `JARVIS_VOICE_PROVIDER` (provedor
  preferido com fallback para a ordem normal). Turno de texto inalterado.
  Transcrição parcial não foi implementada (opcional e dependente de medição
  no ambiente real).
- **Fase 5** — `jarvis/voice/filler.py` (frases fixas pré-sintetizadas em
  memória, rodízio, no máximo uma por turno, só depois de
  `JARVIS_VOICE_FILLER_DELAY_MS` = 900 ms sem primeiro delta).
  `jarvis/voice/tts_cache.py` cacheia só frases fixas do sistema
  (`Sim, Halison?` e frases de espera), com limite e `clear()`. Flags
  `JARVIS_VOICE_FILLER_ENABLED` e `JARVIS_TTS_CACHE` (padrão `true`).

- **Fase 3** — `jarvis/voice/vad.py` usa o modelo Silero ONNX que já vem
  no `faster-whisper` (via `onnxruntime` já instalado; sem dependência nova).
  O servidor processa os `audio_chunk` em janelas de 32 ms, guarda o estado
  recorrente por fala e decide o endpoint com 600 ms contínuos de silêncio
  depois de 200 ms de fala. Ao encerrar, responde `endpoint {reason: "vad"}`
  e já transcreve; o cliente aborta o microfone sem enviar `audio_end`.
  Blocos atrasados são ignorados. Se o modelo faltar ou falhar, o servidor
  cai no `audio_end` do cliente (RMS + 800 ms). Flag `JARVIS_VOICE_VAD`
  (padrão `false`); `CAPTURE_CHUNK_MS` passou de 250 para 100 ms para o
  endpoint do VAD caber em ≤800 ms. Também atrás de `JARVIS_VOICE_VAD_DEBUG`
  (`[VAD-DEBUG]` por bloco).

## Decisão sobre a Fase 3 (VAD)

O VAD ficou implementado no servidor e **desligado por padrão**
(`JARVIS_VOICE_VAD=false`). Avaliação em 10 comandos PT-BR com fala + ruído
(RMS 0,01), em `scripts/evaluate_vad.py` e detalhada em
[`docs/vad-avaliacao.md`](vad-avaliacao.md):

- Com silêncio de 600 ms: média 658 ms contra 716 ms do endpoint atual
  (ganho de ~58 ms), máximo 740 ms (≤800 ms), sem cortes nos 9 comandos
  típicos (pausas de 300–500 ms preservadas) e sem falso endpoint em ruído só.
- Com 650 ms: média 736 ms, ~20 ms mais lento que o atual; por isso o padrão
  ficou em 600 ms.
- Uma pausa longa de 700 ms corta os dois métodos, então não foi contada como
  ganho nem como regressão.
- **Limitação**: esta sessão não tem microfone real; a comparação foi feita
  com fala TTS + ruído sintético. Como o plano exige 10/10 comandos reais sem
  cortes, a flag continua `false`. Para validar, rode
  `python scripts/evaluate_vad.py --recordings <pasta>` com gravações reais
  ou ligue `JARVIS_VOICE_VAD=true` com `JARVIS_VOICE_VAD_DEBUG=true` e
  confira `[VAD-DEBUG]`; se pausas cortarem, aumente
  `JARVIS_VOICE_VAD_SILENCE_MS` (até 800) ou volte a flag para `false`.

## Validação

- Backend: pytest dos testes de voz, WebSocket, STT/TTS, streaming, filler,
  cache e VAD (`tests/test_voice_vad.py`, 15 testes) — ver saída dos commits
  das fases.
- Frontend: `npx tsc --noEmit`, `npm test` (fila de fala, captura 800 ms) e
  `npx eslint src/lib src/components/avatar` — erros restantes de lint são
  pré-existentes (fins de linha CRLF e 3 regras antigas em `voice.ts`,
  `audio-capture.ts` e `voice.test.ts`).
- **Não coletado**: baseline real de 5 interações com microfone (seção 4 do
  plano) e a validação manual da seção 10. Esta sessão não tem microfone nem
  provedor LLM reais. Rodar com `JARVIS_VOICE_LATENCY_LOG=true` e
  `VITE_JARVIS_LATENCY_LOG=1` antes de comparar ganhos.
- Observação de ambiente: o teste pré-existente
  `test_chat_nao_reproduz_audio_no_servidor` travou neste ambiente também na
  branch sem as mudanças (carga de embeddings/rede); os demais testes de voz
  passaram.

---

# Fase atual

Fases 0 a 6 concluídas. PHASE 2 e PHASE 6 fechadas em 30/12/2026 (preferências,
base de conhecimento e atualização consolidada). Próximo passo: abrir a PHASE 7
(External Integrations) em documento próprio.

PHASE 5 - COMPUTER CONTROL: primeira rodada implementada em 12/12/2026;
validação manual concluída em 16/12/2026 (ver `test_plans/PHASE_5_EXECUTION_REPORT.md`).
Auditoria corretiva 02 encerrada em 07/12/2026 (ver seção própria e
`docs/AUDITORIA_CORRETIVA_02.md`). O plano da fase está em
`docs/PHASE_5_PLAN.md`.

---

# Auditoria corretiva 02 - encerrada (07/12/2026)

Backlog completo (A-01 a Q-03) corrigido e validado. Relatório detalhado,
com status por tarefa e comandos executados, em
[`docs/AUDITORIA_CORRETIVA_02.md`](AUDITORIA_CORRETIVA_02.md), seção 11.

Validação final desta data:

- `python -m pytest -q` - **229 passed**, exit 0 (34,10 s)
- `npx tsc --noEmit` - exit 0
- `npx vitest run` - **35 passed** (5 arquivos), exit 0
- `npm run build` - exit 0
- `POST /api/vision/capture` - **200**, PNG 1366x768

Isolamento de dados dos testes: `tests/api_fixtures.py` usa `data/e2e/`
(`JARVIS_E2E_DATA`/`JARVIS_E2E_DB`/`JARVIS_E2E_MEMORY`/`JARVIS_E2E_CHROMA`);
nenhuma execução de teste grava em `data/jarvis.db`, `data/memory` ou
`data/chroma`.

Pendências registradas (não bloqueiam o escopo): execução remota do CI,
instalacao em venv limpo, teste automatizado de shutdown e validacao manual
com microfone real.

## Estado em 12/12/2026

- `python -m pytest -q`: **273 passed** (44 testes novos de automação e do
  shutdown do servidor).
- `npx tsc --noEmit`, `npx vitest run` (**35 passed**) e `npm run build`: exit 0.
- Teste automático de shutdown criado em `tests/test_server_shutdown.py`.
- `npx playwright test` (CI=1): **67 passed** de 69. As duas falhas eram do
  dublê de IA (`tests/api_fixtures.py`); depois da correção, MS-06, MS-08 e
  MS-10 passaram. MS-11 passou na repetição (flaky por lentidão).
- Instalação em venv limpo com `pip install -e ".[dev,voice,vision]"`: exit 0.
  As importações de `jarvis`, `fastapi`, `chromadb`, `faster_whisper`, `mss`,
  `easyocr` e `sentence_transformers` funcionam; `pip check` está limpo.
- Execução remota do CI não confirmada: o `gh` local não está autenticado.
- Teste com microfone real continua manual e depende do usuário.

## Estado em 16/12/2026 - validação da Fase 5

- `python -m pytest -q`: **320 passed**, exit 0 (60,46 s). Inclui os 90 testes
  de `tests/test_automation_*.py`.
- Validação manual da Fase 5 (seção 5 do plano) concluída em sessão gráfica
  real do Windows: 59 casos executados, 58 aprovados (2 com ressalva) e nenhum
  defeito aberto. Evidências em
  [`test_plans/PHASE_5_EXECUTION_REPORT.md`](../test_plans/PHASE_5_EXECUTION_REPORT.md).
- Plano de teste em
  [`test_plans/PHASE_5_COMPUTER_CONTROL.md`](../test_plans/PHASE_5_COMPUTER_CONTROL.md).
- Defeito D-01 (TC-03) corrigido: `SafetyPolicy.resolve_path` recusa caminho
  relativo com `..`; teste em `tests/test_automation_safety.py`.
- Lacunas G-01 a G-11 automatizadas (20 testes novos nos arquivos existentes).
- Pendências registradas (não bloqueiam a fase): revisar o `.env` local, que
  está com `JARVIS_AUTOMATION_ENABLED=true` e `JARVIS_AUTOMATION_INPUT_ENABLED=true`;
  repetir TC-67 com `feche o notepad` em sessão sem janela do Bloco de Notas
  aberta (opcional).

---

# Concluído

- Comando único de desenvolvimento - Concluído em 17/12/2026 (item 5 das pendências): `python scripts/start_dev.py` sobe a API (127.0.0.1:8001) e o frontend (127.0.0.1:8080) juntos; Ctrl+C encerra os dois; testes em `tests/test_start_dev.py`
- Estrutura de diretórios modular (`jarvis/` com `core/`, `database/`, `memory/` e `voice/`)
- `requirements.txt`, `requirements-dev.txt`, `pyproject.toml`
- `.env.example` e `.gitignore`
- Repositório git local inicializado (sem commits)
- Configuração: `jarvis/core/config.py`
- Logs: `jarvis/core/logger.py`
- Tratamento global de erros: `jarvis/core/errors.py`
- SQLite + migrações: `jarvis/database/connection.py`, `migrator.py`, `events.py`, `migrations/0001_initial.sql`
- Inicialização: `jarvis/core/bootstrap.py`, `jarvis/__main__.py`
- Testes: `tests/` (api_errors, config, conversation_manager, streaming, sessões, ws, voz, memória, visão, remediation)
- `README.md`
- **Fase 1 concluída: 100%** - Chat funcional com todos os provedores de IA
- **Fase 2 concluída: 100%** - Memory System com MemoryStore e MemoryManager integrado
- **Fase 3 concluída: 100%** - Voice Assistant com STT, TTS, wake word e conversa por voz
- **Restauração da base concluída** - Testes alinhados ao código atual, 229 casos passando (pytest, revalidado em 07/12/2026), dependências de voz adicionadas ao requirements.txt
- **Auditoria corretiva 02 concluída (07/12/2026)** - 21 tarefas (A-01 a Q-03) validadas; 229 testes Python, 35 de frontend e 38 casos E2E
- **Testes de voz adicionados** - 5 arquivos de teste (`tests/test_stt_service.py`, `tests/test_tts_endpoint.py`, `tests/voice-tests/test_wake_word.py`, `tests/test_voice_analysis.py`, `tests/voice-tests/test_voice_conversation_session.py`) com mocks para todos os motores de voz
- **Correção de importação** - voice_conversation.py corrigido de `jarvoice` para `jarvis.voice`

---

# PHASE 1 - CORE CHAT ASSISTANT

## Implementado

- API FastAPI para criar sessões, enviar mensagens e consultar histórico.
- Conversation Manager, PromptBuilder, SessionManager e ModelRouter.
- Cliente IA com modelo principal e fallback. O prompt de sistema é enviado ao modelo.
- Interface web com conversas, histórico, estados de envio e erro.
- Validação de entrada e respostas HTTP para sessão inexistente e IA indisponível.
- Proteção contra hosts não confiáveis e corpos HTTP acima de 64 KiB.
- A API valida o endereço do cliente e aceita apenas origens de loopback.
- IA limitado a IP literal de loopback, sem proxies nem redirecionamentos; respostas limitadas a 2048 tokens e 1 MiB.
- Limites de 50 sessões, 200 mensagens por sessão e 20 mensagens por contexto do modelo.
- Criação de sessão sincronizada e histórico ordenado por atividade recente; o primeiro envio define o título.
- Turnos serializados por sessão; mensagens são salvas apenas após resposta do modelo. Reenvios com o mesmo identificador são idempotentes na sessão entre 1.000 IDs retidos; chave retida reutilizada com outro texto retorna conflito.
- Execução local via Uvicorn; o bootstrap roda na inicialização da API.
- **Memory System integrado**: MemoryStore com memória de sessão, perfis de usuário e busca de histórico

## Limites e validação pendente

- Sessões e mensagens agora têm persistência JSON no `jarvis/data/memory/`
- A API e o fallback foram testados com respostas controladas
- A interface foi aberta no navegador em desktop; o viewport móvel não teve rolagem horizontal e manteve o histórico acessível
- Botões do histórico mantêm largura legíve; respostas novas usam uma região de anúncio acessível
- Com IA indisponível, a interface mantém o texto para nova tentativa e não exibiu nem salvou um turno incompleto
- Respostas novas são anunciadas por uma região acessível; histórico carregado não é anunciado em massa
- **Memory System ativo**: perfis de usuário, histórico pesquisável e context summary disponíveis

---

# PHASE 2 - MEMORY SYSTEM

## Implementado

- MemoryStore com persistência JSON para memória de sessão e perfis de usuário
- MemoryManager como fachada de integração com ConversationManager
- ConversationManager integrado com hooks de remember/recall
- save_user_profile/get_user_profile com merge de atributos
- search_history com busca case-insensitive
- get_all_context para contexto completo da sessão

---

# PHASE 3 - VOICE ASSISTANT

## Implementado

- Speech-to-Text (STT) com faster-whisper em `jarvis/voice/stt.py`
- Text-to-Speech (TTS) com piper-tts em `jarvis/voice/tts.py`
- Wake Word detection em `jarvis/voice/wake_word.py`
- VoiceConversation integrado com ConversationManager em `jarvis/voice/voice_conversation.py`
- Utilitários de áudio (gravação, conversão, validação) em `jarvis/voice/audio_utils.py`
- Dependências instaladas: faster-whisper 1.2.1, piper-tts 1.8.0

## Pendente (ajuste futuro)

- Busca vetorial (ChromaDB) - Phase 2 ajuste futuro
- Interrupção por voz - Concluída em 16/12/2026 (item 3 das pendências)
- Command Queue - Concluída em 16/12/2026 (item 4 das pendências): fila FIFO limitada em `VoiceConversation.submit_command()`, worker único, recusa com erro quando cheia, stop limpa pendências e erro em um comando não para a fila

---

# Decisões técnicas

- Configuração com `pydantic-settings`, prefixo `JARVIS_`, leitura de `.env` na raiz. Caminhos relativos resolvidos a partir da raiz do projeto (não do diretório atual).
- `Settings` não cria diretórios ao ser instanciado; `ensure_directories()` é chamado pelo bootstrap.
- `get_settings()` usa `lru_cache`; testes usam `load_settings(_env_file=None, ...)` para isolamento.
- Logs na stdlib `logging`, apenas no logger `jarvis` (não no root). Console + `RotatingFileHandler` UTF-8. `setup_logging` é idempotente (handlers marcados com `_jarvis_handler`).
- `sys.excepthook` e `threading.excepthook` registram exceções não tratadas como CRITICAL em `jarvis.errors`.
- Hierarquia de erros: `JarvisError` -> `ConfigurationError`, `DatabaseError`.
- SQLite via `sqlite3` da stdlib, PRAGMAs `foreign_keys=ON` e `journal_mode=WAL`, `row_factory=sqlite3.Row`.
- Migrações: arquivos `NNNN_nome.sql`; cada uma roda em transação própria dentro de `executescript` (BEGIN ... INSERT em schema_migrations ... COMMIT). Arquivos de migração não devem conter BEGIN/COMMIT.
- `schema_migrations` é criada pelo próprio migrator (não pela 0001), pois precisa existir antes da primeira migração.
- `system_events` (criada na 0001) registra o evento de startup a cada boot.
- Ordem do bootstrap: config -> diretórios -> logs -> excepthook -> migrações -> evento de startup.
- `python -m jarvis` retorna 0 em sucesso e 1 em erro de configuração/inicialização.

---

# Validação da PHASE 0

1. Execução de testes confirmada:
   ```powershell
   python -m pytest -q
   ```
   Resultado: (100% dos testes passando).
2. Smoke test do bootstrap confirmada:
   ```powershell
   python -m jarvis
   ```
   Resultado: inicialização concluída com sucesso e registro de startup no banco.
3. Escopo mantido: **FastAPI permanece na PHASE 1 (concluída)**. A base da fase 0 foi concluída sem incluir API web, e o roadmap já considera a API como parte do primeiro assistente funcional.
4. Voice Assistant inicializado: importações de `jarvis.voice` funcionam corretamente.

---

# Concluído

- Busca vetorial (ChromaDB) implementada para aprimorar Memory System com embeddings e similaridade semântica
- Módulo `jarvis/memory/vector_store.py` criado com classe VectorStore para busca semântica
- Método `MemoryManager.semantic_search()` adicionado para busca de memória contextual
- Dependência `chromadb>=1.0,<2` adicionada ao `requirements.txt`
- Todos os testes de memória passando (5/5)
- App inicializável via `python -m jarvis` - validado

---

# Fase atual (histórico)

PHASE 4 - VISION SYSTEM: captura de tela, OCR e leitura de imagens implementados; captura integrada à interface e interpretação multimodal no cérebro (D-03 da auditoria corretiva 02, encerrada em 07/12/2026).

### Concluído

- Módulo `jarvis/vision/__init__.py` criado com exportações de todas as classes
- `jarvis/vision/screenshot.py` - Captura de tela usando mss (ScreenCapture class)
- `jarvis/vision/ocr.py` - Processamento OCR usando EasyOCR (EasyOCRProcessor class, OCRResult dataclass)
- `jarvis/vision/image_reader.py` - Leitura e metadados de imagem usando PIL (ImageReader class, ImageMetadata dataclass)
- Dependências instaladas: mss, easyocr, pillow
- Todos os 3 módulos vision importam e inicializam corretamente

### Concluído (itens das pendências)

- Captura de janela específica - Concluída em 17/12/2026 (item 6 das pendências) e simplificada no mesmo dia: o botão CAPTURAR TELA usa o seletor nativo do navegador (`getDisplayMedia`), que já permite escolher tela, janela ou aba, e abre o editor de captura (recorte com oito alças, caneta, seta, retângulo, desfoque por pixelização, texto, desfazer/refazer, remover última, copiar imagem, baixar PNG e concluir); a imagem final fica pendente para o próximo turno de `/api/chat`; a lista de janelas do backend (`GET /api/vision/windows`, `window_id` em `POST /api/vision/capture`) e os controles JANELAS, seletor de janelas e CAPTURAR JANELA foram removidos

- Captura de múltiplos monitores - Concluída em 18/12/2026 (item 7 das pendências): `ScreenCapture` lista monitores, captura todos combinados (índice 0) ou um monitor específico e recusa índice inválido; `GET /api/vision/monitors` devolve monitores e área combinada; `POST /api/vision/capture` aceita `monitor: 0` (todos) ou 1..N; botão 🖥 MONITORES na interface abre o seletor e manda a captura para o editor

### Concluído (itens das pendências)

- Tesseract como alternativa de OCR - Concluído em 20/12/2026 (item 8 das pendências): `TesseractProcessor` em `jarvis/vision/ocr.py` usa `pytesseract` e devolve `OCRResult` igual ao EasyOCR; agrupa palavras em linhas com confiança média; localiza o executável no PATH, em `JARVIS_TESSERACT_CMD` ou nos caminhos padrão do Windows; devolve `OCRProcessingError` claro quando o pacote ou o programa falta; testes em `tests/test_vision_ocr.py`

- Leitura de documentos - Concluída em 20/12/2026 (item 9 das pendências): `DocumentReader` em `jarvis/vision/document_reader.py` lê PDF (`pypdf`), DOCX (`python-docx` com parágrafos e tabelas) e texto (TXT, MD, CSV, JSON, LOG, XML, com fallback cp1252); `/api/chat` aceita `document` em base64 e `document_name`, extrai o texto, limita a 5 MiB e 10.000 caracteres e o envia ao modelo; botão 📄 DOCUMENTO na interface; testes em `tests/test_vision_documents.py`

### Pendente

- Nenhuma pendência da Fase 4 em aberto

### Pending from Phase 3

- Busca vetorial (ChromaDB) - Concluída na Phase 0.5

---

# Próximo passo

As pendências da base de conhecimento e das preferências pessoais foram
concluídas em 30/12/2026 (ver seção no topo). Avaliar a abertura da PHASE 7
(External Integrations) em documento próprio.
Resolver as pendências de validação: execução remota do CI, instalação em venv
limpo, teste manual com microfone real e a coleta de latência da voz.
Revisar o `.env` local: a automação está ligada por padrão em desenvolvimento.
