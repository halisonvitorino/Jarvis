# Contrato HTTP e WebSocket do JARVIS

Documento de referência do backend local (C-02). O protocolo WebSocket
versionado continua detalhado em [protocolo-ws.md](protocolo-ws.md); este
arquivo cobre o contrato HTTP, a correlação de requisições e as regras de
reconexão.

Base: `http://127.0.0.1:8000` (apenas loopback). Todo erro de negócio devolve
JSON com `detail` ou `error`/`message`; nenhuma resposta expõe stack trace,
texto de exceção interna ou corpo de erro de provedor.

## Endpoints HTTP

| Método | Rota | Corpo | Resposta |
| --- | --- | --- | --- |
| GET | `/` | — | painel estático (`jarvis/ui/static/index.html`) |
| GET | `/api/sessions` | — | `{"sessions": [{session_id, title, created_at, updated_at}]}` |
| POST | `/api/sessions` | `{title?}` | `201`? não: `200 {"session_id", "title"}`; `429` no limite de sessões |
| GET | `/api/sessions/{id}` | — | sessão + `messages[]`; `404` se não existir |
| DELETE | `/api/sessions/{id}` | — | `{"status": "deleted"}` |
| POST | `/api/chat` | `{session_id, message, request_id?, speak?, image?, image_mime?, document?, document_name?}` | `{session_id, title, response, model, spoken}` |
| POST | `/api/voice/speak` | `{text}` (≤ 2000 caracteres) | `audio/wav` (`Cache-Control: no-store`) |
| GET | `/api/vision/monitors` | — | `{available, count, monitors: [{index, left, top, width, height, primary}], combined}` |
| POST | `/api/vision/capture` | `{monitor?, confirm, session_id?}` | `{image, width, height, format}` (PNG em base64); `monitor: 0` = todos os monitores combinados; `400`/`invalid_monitor` para índice inexistente |
| GET | `/api/llm/status?session_id=` | — | `{provider, model, source}`: provedor e modelo ativos na sessão (`source` = `session` ou `default`) |
| GET | `/api/web/status` | — | `{search_enabled, read_enabled, research_enabled, compare_enabled, save_enabled, search_max_results, read_timeout_seconds, read_max_bytes, read_max_chars, research_max_queries, research_max_pages, max_total_chars}` |
| GET | `/api/knowledge/status` | — | `{enabled, total, by_kind, updated_at}`: estado e contagem da base de conhecimento |
| POST | `/api/knowledge/refresh` | — | integra as descobertas web salvas na base curada; `{enabled, added, total, by_kind, updated_at}`; `403`/`knowledge_disabled` com a flag desligada; `503`/`knowledge_unavailable` ou `knowledge_refresh_failed` em falha |
| GET | `/api/voice/wake-word` | — | `{available, listening, phrase}` |
| POST | `/api/voice/wake-word` | `{enabled}` | `{enabled}`; `503`/`wake_word_unavailable` só quando o detector não pôde ser criado |
| GET | `/api/integrations/status` | — | `{github: {enabled, configured}, google_calendar: {enabled, configured}, limits: {timeout_seconds, max_items, max_output_chars}}` (Fase 7, sem segredo) |
| GET | `/api/integrations/github/issues` | `?limit=` (até `JARVIS_EXTERNAL_MAX_ITEMS`) | `{items: [{number, title, repository, url, state, updated_at}], truncated}`; `truncated=true` quando a paginação atinge 10 páginas sem completar o limite |
| GET | `/api/integrations/github/repos/{owner}/{repo}/pulls` | `?limit=` | `{items: [{number, title, url, state, updated_at}]}` |
| GET | `/api/integrations/calendar/events` | `?days=` (1 a 30, padrão 7), `?scope=today`/`?scope=upcoming` | `{items: [{title, start, end, location, link, all_day}], truncated}` |
| DELETE | `/api/test/sessions` | — | só em `JARVIS_ENVIRONMENT=dev`; `404` fora dele |

### Controle do computador (`/api/automation`, F71-05)

Todas as rotas `/api/automation/*` (inclusive `GET /status`, `GET /processes` e
`GET /windows`) exigem o header `X-JARVIS-Automation-Token` com o valor de
`JARVIS_AUTOMATION_TOKEN` (vazio = não configurado no `.env` local; se
preenchido, mínimo de 32 caracteres). O token não é aceito por query string,
corpo JSON ou cookie, não aparece em status, log, erro ou documento e não há
rota para revelá-lo ou gerá-lo. Além do token, a origem precisa ser local:
`Origin` (ou `Referer` quando não há `Origin`) aceita somente
`http(s)://localhost[:porta]`, `http(s)://127.0.0.1[:porta]` e
`http(s)://[::1][:porta]`; `Sec-Fetch-Site: cross-site` é recusado. Cliente
local sem `Origin`/`Referer` continua aceito com token válido.

Ordem de verificação: origem externa → token configurado → token válido →
flag e política da ação. Os erros estáveis são:

| Código | Erro | Situação |
| --- | --- | --- |
| `503` | `automation_token_not_configured` | `JARVIS_AUTOMATION_TOKEN` vazio; nenhuma ação executa e o status não é exposto |
| `401` | `automation_unauthorized` | Header ausente ou token errado |
| `403` | `automation_origin_forbidden` | Origem externa ou `Sec-Fetch-Site: cross-site`, mesmo com token correto |
| `403` | `automation_disabled` | Automação desligada (após autenticar) |
| `403` | `input_disabled` | Mouse/teclado desligados (após autenticar) |
| `409` | `confirmation_required` | Ação destrutiva sem `confirmation_token` válido |

Ações destrutivas HTTP (`POST /api/automation/processes/close`, `POST
/api/automation/files` com `action="delete"` e `create` com `overwrite=true`
em destino existente) não aceitam mais `confirm: true`: schemas de automação
rejeitam campo desconhecido (`422`). Com
`JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=true` (padrão), o fluxo é em duas
etapas:

1. Primeiro pedido autenticado sem token válido → `409` com
   `{"error": "confirmation_required", "message": "...", "confirmation_token": "<token>", "expires_in_seconds": 60}`.
   Nada é executado.
2. Segundo pedido autenticado com o mesmo payload e `confirmation_token` →
   token validado, expiração e uso único conferidos, token consumido antes de
   executar. O servidor chama a função interna com confirmação ligada só nesse
   ponto.

O token de confirmação é aleatório (`secrets.token_urlsafe(32)`), dura 60
segundos, vale um único uso, fica vinculado à rota mais o payload canônico
(sem o próprio token) e existe só em memória (hash no servidor, teto de 128
pendências; reiniciar invalida). Token inválido, expirado, reutilizado ou de
outro payload devolve `409 confirmation_required` com um novo token para o
payload atual, sem revelar se o token existiu. `create` com `overwrite=true` e
destino inexistente não pede confirmação; `create` sem `overwrite` com destino
existente mantém `422 file_error`. Com
`JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=false`, a ação destrutiva autenticada
executa sem token de confirmação; token local e origem continuam obrigatórios.

No chat, a confirmação de ação pendente aceita somente `sim`, `confirmo` ou
`autorizo` (após normalização de caixa, acentos e pontuação), dentro de 120
segundos; palavras fracas não confirmam e a pendência expirada não executa.

`POST /api/automation/processes/open` aceita somente `{"program": "..."}`
(F71-06). O campo `args` foi removido: por ser campo desconhecido, um pedido
com `args` responde `422` sem executar. Abrir programa é só abrir o programa:
o launcher recebe uma lista com um único item, o executável resolvido, sem
argumento vindo de HTTP, chat ou chamador interno. Nome e allowlist aceitam
somente nome simples (apelidos conhecidos, inclusive com espaço, como
`bloco de notas`); `.bat`, `.cmd`, `.ps1`, `.vbs`, `.js`, `.lnk`, `.sh` e
qualquer extensão diferente de `.exe`/`.com`, além de caminho, URL, flag
(`-`/`/`), metacaractere de shell, aspas, crase e caractere de controle, são
recusados com `422 program_not_allowed`. Entradas inválidas da allowlist são
ignoradas e não autorizam nada. No Windows a busca no `PATH` considera só
`.exe` e `.com`; `.bat`/`.cmd` não são encontrados nem lançados.

Fechar processo (`POST /api/automation/processes/close`, F71-08) só fecha
processo cujo nome atual, resolvido pelo sistema operacional para o PID
exato, esteja na allowlist de programas (`422 program_not_allowed` fora dela,
com extensão de script ou nome inválido). PID inexistente ou protegido
(próprio JARVIS, processo pai, PID ≤ 4 no Windows) é recusado sem matar. A
rota pré-valida o alvo antes de emitir `confirmation_token`: alvo inválido
recebe `422` sem confirmação; alvo válido recebe `409
confirmation_required` como antes. O segundo pedido revalida PID e nome
imediatamente antes de fechar; se o processo sumiu ou o PID foi reutilizado
por outro nome, recusa sem matar. No Windows o fechamento usa `taskkill /PID
<pid> /F`, sem `/T` (não mata a árvore); no Unix envia `SIGTERM` somente ao
PID validado. O retorno inclui `{"action": "close", "pid": ..., "program":
"<nome normalizado>"}`. Com confirmação desligada na configuração, a
pré-validação e a revalidação continuam obrigatórias.

No chat, `feche <programa>` resolve o nome pela allowlist/apelido e usa
correspondência exata de nome normalizado (sem substring). Um único PID
pede confirmação com programa e PID; vários PIDs do mesmo programa listam
os PIDs e pedem o PID exato, sem criar pendência. Programa fora da allowlist
não vira alvo. Existe limitação residual teórica de TOCTOU entre a última
consulta e o kill (reuso de PID).

Download (`POST /api/automation/browser` com `action="download"`, F71-07)
não segue redirect automaticamente: cada salto é resolvido, validado e
conferido como host público antes da próxima requisição, com no máximo 5
redirects. Redirect para host local/privado, esquema fora de `http`/`https`,
URL com credencial, `Location` ausente ou downgrade `https -> http` devolve
`422 invalid_request` sem gravar arquivo. O retorno mantém `action`, `path`,
`bytes` e `url`, onde `url` é a URL final efetivamente baixada.

### Integrações externas (Fase 7)

As integrações são somente leitura e desligadas por padrão
(`JARVIS_GITHUB_ENABLED=false`, `JARVIS_GOOGLE_CALENDAR_ENABLED=false`).
Não existe rota de escrita. As rotas herdam o middleware de loopback e o
limite de corpo já existentes.

| Código | Erro | Situação |
| --- | --- | --- |
| `403` | `integration_disabled` | Flag da integração desligada |
| `422` | `invalid_request` | `owner`, `repo`, `calendar_id`, `limit`, `days` ou `scope` inválidos |
| `503` | `integration_not_configured` | Flag ligada, credencial ausente |
| `503` | `integration_unavailable` | Falha do provedor, `401`/`403` ou resposta inválida |
| `503` | `integration_timeout` | Prazo da chamada externa esgotado |
| `429` | `integration_rate_limited` | Provedor limitou as requisições |

Nenhuma resposta, rota ou log expõe token, client secret, refresh token ou
cabeçalho `Authorization`.

### Agenda do Google Calendar (F71-03)

`GET /api/integrations/calendar/events` devolve `{items, truncated}` com os
campos fechados `title`, `start`, `end`, `location`, `link` e `all_day`.
Parâmetros:

- sem parâmetro: próximos 7 dias, janela móvel a partir de agora;
- `?days=1..30`: janela móvel de `days` dias a partir de agora;
- `?scope=upcoming`: equivalente ao padrão e pode combinar com `days`;
- `?scope=today`: restante do dia civil local, de agora até a próxima
  meia-noite local (não é janela de 24 horas);
- `?scope=today` combinado com `days` é rejeitado com
  `422`/`invalid_request`, para não criar semântica ambígua;
- `scope` fora de `today`/`upcoming` é rejeitado com `422`/`invalid_request`.

`truncated=true` quando há pelo menos um evento além de
`JARVIS_EXTERNAL_MAX_ITEMS` ou quando a resposta traz `nextPageToken` não
vazio. O cliente pede `maxResults = limite + 1` e não segue nem expõe
`nextPageToken`; nenhum total é inventado. No chat, o bloco inclui aviso curto
quando `truncated=true`.

### Issues atribuídas do GitHub (F71-02)

`GET /api/integrations/github/issues` pagina `GET /issues` com
`filter=assigned`, `state=open`, `per_page=limit` e `page=1..10`. Pull requests
vindas na resposta são descartadas. A paginação para ao completar o limite,
numa página vazia/curta ou após 10 páginas. `truncated=true` significa que o
limite de páginas foi atingido e pode haver mais issues; nenhum total é
inventado. A resposta mantém os campos fechados
`number`, `title`, `repository`, `url`, `state`, `updated_at`. No chat, o bloco
inclui aviso curto quando `truncated=true`. Erro em qualquer página falha a
consulta inteira, sem resultado parcial. O detector de Wake Word é criado sempre que a voz está disponível. Ele inicia
parado e o `POST /api/voice/wake-word` liga e desliga a escuta; o `GET` devolve
`available: true` mesmo com a escuta desligada. `JARVIS_WAKE_WORD_ENABLED=true`
só faz a escuta começar ligada. O `503` ocorre quando o detector não pôde ser
criado ou alternado, não por falta de configuração.

### Erros estáveis do `/api/chat`

| Código | Situação |
| --- | --- |
| `404` | sessão inexistente |
| `409` | `request_id` reutilizado com outra mensagem (`IdempotencyConflictError`) |
| `413` | corpo, imagem ou documento acima do limite (8 MiB corpo, 5 MiB imagem/documento) |
| `422` | payload inválido (mensagem vazia, imagem fora dos tipos aceitos, documento sem nome, inválido, sem texto ou tipo não suportado) |
| `503` | todos os provedores indisponíveis, TTS indisponível ou nenhum provedor aceita imagem |
| `500` | erro inesperado, com mensagem genérica |

Documento aceito em `document` (base64) com `document_name` contendo a extensão. Formatos: `.pdf`, `.docx`, `.txt`, `.md`, `.csv`, `.json`, `.log` e `.xml`. O servidor extrai até 10.000 caracteres e envia o texto ao modelo com a marca `[Documento: nome]`; o binário não vai para o banco. O texto extraído pode seguir junto com `image`.

`request_id` é a chave de idempotência: repetir a mesma requisição com o mesmo
identificador e a mesma mensagem devolve o turno já concluído, sem chamar o
provedor outra vez. O servidor mantém os 1.000 identificadores concluídos mais
recentes em memória.

## WebSocket

- Endpoint de chat: `/ws/chat`; visualização de áudio: `/ws/voice`.
- Envelope obrigatório: `{"v": 1, "type": "...", ...}`. Versão diferente → erro
  `unsupported_version`, conexão aberta.
- Origem de handshake precisa ser de loopback (`127.0.0.1`, `localhost`, `::1`);
  outra origem fecha com `1008`.
- Limite de mensagem: 64 KiB (UTF-8). Fala máxima: 2 MiB / 60 s.

### Correlação

- O cliente envia `client_id` em `user_text` e em `audio_end`. O servidor o
  devolve no evento `transcript`, permitindo casar a mensagem otimista da UI com
  a confirmação do backend (deduplicação).
- `request_id` é opcional no WebSocket. Quando presente, volta no `transcript`;
  quando ausente, o campo não aparece no envelope.

### Reconexão e retomada

- A sessão é identificada por `session_id`, não pela conexão. Depois de uma
  queda, o cliente reenvia `session_id` em `user_text`/`audio_end` e continua a
  mesma conversa.
- O servidor não guarda estado de turno por socket: um turno interrompido antes
  de `state: idle` não é retomado automaticamente. O cliente deve reenviar com o
  mesmo `request_id` — o turno concluído é devolvido do cache de idempotência.
- `state` segue `thinking` → `speaking` → `idle`. `caption` incremental tem
  `final: false` e o último evento tem `final: true`.
