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
| POST | `/api/vision/elements` | `{image (base64), image_mime?, html_elements?}` | `{width, height, count, elements: [{kind, text, x, y, width, height, confidence}]}`; `kind` = `text`, `box`, `button`, `input`, `link`, `heading`, `select` ou `textarea`; `422`/`imagem_invalida` para imagem ilegível; `503`/`elements_unavailable` sem Tesseract |
| GET | `/api/llm/status?session_id=` | — | `{provider, model, source}`: provedor e modelo ativos na sessão (`source` = `session` ou `default`) |
| GET | `/api/voice/wake-word` | — | `{available, listening, phrase}` |
| POST | `/api/voice/wake-word` | `{enabled}` | `{enabled}`; `503`/`wake_word_unavailable` só quando o detector não pôde ser criado |
| DELETE | `/api/test/sessions` | — | só em `JARVIS_ENVIRONMENT=dev`; `404` fora dele |

O detector de Wake Word é criado sempre que a voz está disponível. Ele inicia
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

`POST /api/vision/elements` aceita `image/png`, `image/jpeg` e `image/webp` de até 5 MiB (base64, como em `/api/chat`). Linhas de texto usam OCR do Tesseract com posição; molduras retangulares (botões, campos, painéis) usam OpenCV. O texto dentro de uma moldura fica no elemento `box` (`confidence` é a média do texto ou `null` sem texto). `html_elements` (opcional, até 400 itens, cada um com `kind`, `text`, `x`, `y`, `width`, `height` em pixels da imagem) são elementos da página HTML lidos pela interface; eles têm prioridade e as linhas/molduras que se sobrepõem a eles são descartadas. A rota não grava imagem em disco.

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
