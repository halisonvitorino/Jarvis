# Protocolo WebSocket do JARVIS — v1

**Versão:** 1 (`v: 1` em toda mensagem)
**Endpoints:** `/ws/chat` (conversa) e `/ws/voice` (análise de áudio)
**Implementação:** `jarvis/ui/routes_ws.py` e `jarvis/ui/ws_protocol.py`
**Cliente:** `jarvis/ui/tanstack/src/routes/index.tsx` (+ `src/lib/api.ts`)

## 1. Handshake e segurança

1. O cliente abre o WebSocket para `ws://<host>:<porta>/ws/<endpoint>`.
2. O servidor **só aceita** handshake cujo `Origin` seja loopback
   (`http://127.0.0.1:*` ou `http://localhost:*`). Sem `Origin` ou com origem
   externa a conexão é fechada com código **1008**.
3. Após `accept()`, o servidor envia imediatamente `hello`.

## 2. Envelope

Toda mensagem, nos dois sentidos, é um objeto JSON:

```json
{ "v": 1, "type": "<tipo>", ...campos }
```

| Campo  | Tipo   | Obrigatório | Descrição                                        |
| ------ | ------ | ----------- | ------------------------------------------------ |
| `v`    | int    | sim         | Versão do protocolo. Hoje sempre `1`.            |
| `type` | string | sim         | Tipo da mensagem (tabelas abaixo).               |
| demais | —      | depende     | Campos específicos do `type`.                    |

Mensagens fora desse envelope (JSON inválido, envelope não-objeto, `v` ausente
ou diferente de `1`, `type` ausente) geram um evento `error` e **não fecham a
conexão**.

## 3. Mensagens do cliente → servidor

| `type`      | Campos                                                            | Endpoint    |
| ----------- | ----------------------------------------------------------------- | ----------- |
| `user_text` | `text` (string, obrigatório), `session_id` (string, opcional), `client_id` (string, opcional) | `/ws/chat`  |
| `audio`     | `audio` (array de amostras float `-1..1`)                          | `/ws/voice` |
| `ping`      | —                                                                  | ambos       |

- `session_id` é usado **apenas na primeira** mensagem da conexão. Se ausente,
  o servidor cria uma sessão nova. Se presente e inexistente, responde
  `error`/`session_not_found` e a conexão continua aberta (C-008).
- `client_id` é gerado pelo cliente (UUID). O servidor o devolve no `transcript`
  correspondente, permitindo que a UI deduplique a mensagem otimista (C-007).
- `text` vazio gera `error`/`invalid_message`.

## 4. Mensagens do servidor → cliente

| `type`       | Campos                                                                                   | Endpoint    |
| ------------ | ---------------------------------------------------------------------------------------- | ----------- |
| `hello`      | `protocol` (int)                                                                          | ambos       |
| `state`      | `value`: `idle` \| `listening` \| `thinking` \| `speaking`; `session_id` no `thinking`     | `/ws/chat`  |
| `transcript` | `text`, `client_id` (eco, pode ser `null`)                                                | `/ws/chat`  |
| `caption`    | `text` (acumulado), `final` (bool)                                                        | `/ws/chat`  |
| `audio`      | `rms` (0..1), `bands` (array 0..1), `pitch` (Hz, opcional); em `/ws/voice` também `speaking`, `thinking` | ambos |
| `error`      | `code`, `message`                                                                         | ambos       |
| `pong`       | —                                                                                         | ambos       |

### 4.1 Streaming de resposta (C-006)

O turno segue esta ordem exata em `/ws/chat`:

```
state   { value: "thinking" }
transcript { text, client_id }
caption { text: "<delta 1>",              final: false }
caption { text: "<delta 1><delta 2>",     final: false }
...
caption { text: "<resposta completa>",    final: true  }
state   { value: "speaking" }
audio   { rms, bands, pitch }  (0..N quadros enquanto "fala")
state   { value: "idle" }
audio   { rms: 0, bands: [] }
```

`caption` com `final: false` é atualização incremental (o cliente substitui o
texto exibido). `caption` com `final: true` fecha o turno e é o único que vira
mensagem no histórico do cliente. Provedores sem suporte a SSE entregam a
resposta inteira em um único delta (mesmo envelope).

### 4.2 Códigos de erro

| `code`                 | Quando                                                      | Fecha a conexão? |
| ---------------------- | ----------------------------------------------------------- | ---------------- |
| `invalid_json`         | Texto recebido não é JSON                                   | não              |
| `invalid_envelope`     | JSON não-objeto, ou `type` ausente/inválido                 | não              |
| `unsupported_version`  | `v` diferente de `1`                                        | não              |
| `unknown_type`         | `type` válido no protocolo, mas não no endpoint             | não              |
| `invalid_message`      | `user_text` com `text` vazio                                | não              |
| `session_not_found`    | `session_id` enviado não existe                             | não              |
| `session_limit`        | Limite de sessões atingido ao criar uma sessão nova          | não              |
| `message_too_large`     | Mensagem maior que 64 KiB (mesmo limite do corpo HTTP)       | não              |
| `provider_unavailable` | Todos os provedores de IA falharam durante o turno          | não              |

Somente falha de `Origin` (close 1008) e desconexão do cliente encerram o
socket.

## 5. Exemplo mínimo

```jsonc
// cliente -> servidor
{ "v": 1, "type": "user_text", "text": "olá", "session_id": "abc", "client_id": "c-1" }

// servidor -> cliente
{ "v": 1, "type": "hello", "protocol": 1 }
{ "v": 1, "type": "state", "value": "thinking", "session_id": "abc" }
{ "v": 1, "type": "transcript", "text": "olá", "client_id": "c-1" }
{ "v": 1, "type": "caption", "text": "Olá", "final": false }
{ "v": 1, "type": "caption", "text": "Olá! Como posso ajudar?", "final": true }
{ "v": 1, "type": "state", "value": "speaking" }
{ "v": 1, "type": "state", "value": "idle" }
```

## 6. Compatibilidade

A versão é explícita no envelope para permitir evolução sem quebrar clientes.
O servidor aceita hoje apenas `v: 1` (`SUPPORTED_VERSIONS` em
`ws_protocol.py`). Outro valor gera `error`/`unsupported_version`, e a mensagem
do erro lista as versões aceitas (`v=1`). Ao introduzir a v2, basta acrescentá-la
à lista: clientes antigos continuam aceitos e a mensagem de erro passa a
anunciar as duas, sem fechar a conexão e sem quebrar cliente existente.
