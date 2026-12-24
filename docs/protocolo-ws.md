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

| Campo  | Tipo   | Obrigatório | Descrição                          |
| ------ | ------ | ----------- | ---------------------------------- |
| `v`    | int    | sim         | Versão do protocolo. Hoje `1`.      |
| `type` | string | sim         | Tipo da mensagem.                  |
| demais | —      | depende     | Campos específicos do `type`.      |

Mensagem fora deste envelope gera um evento `error` e **não fecha a conexão**.

## 3. Mensagens do cliente → servidor

| `type`        | Campos                                                                   | Endpoint    |
| ------------- | ------------------------------------------------------------------------ | ----------- |
| `user_text`   | `text`, `session_id` (opcional), `client_id` (opcional)                    | `/ws/chat`  |
| `audio`       | `audio` (array de amostras float `-1..1`)                                  | `/ws/voice` |
| `audio_start` | `sample_rate`, `format` (`wav` ou `pcm16`), `session_id` (opcional)          | `/ws/chat`  |
| `audio_chunk` | `seq` (inteiro), `data` (base64 do PCM 16 bits mono)                        | `/ws/chat`  |
| `audio_end`   | `session_id` (opcional)                                                    | `/ws/chat`  |
| `ping`        | —                                                                        | ambos       |

- `session_id` é usado **apenas na primeira** mensagem do turno. Se ausente,
  o servidor cria uma sessão nova. Se presente e inexistente, responde
  `error`/`session_not_found` e a conexão continua aberta (C-008).
- `client_id` é gerado pelo cliente. O servidor o devolve no `transcript`
  correspondente (C-007).
- `text` vazio gera `error`/`invalid_message`.

### 3.1 Canal de áudio do microfone (D-001/D-004)

O cliente envia uma fala em três partes:

1. `audio_start` informa `sample_rate` e `format`.
2. Cada `audio_chunk` leva `seq` **em ordem** (o primeiro define a ordem e o
   próximo vale `seq + 1`) e `data` em base64.
3. `audio_end` fecha a fala e pede a transcrição.

Limites:

- `MAX_UTTERANCE_BYTES` = **2 MiB** por fala.
- `MAX_UTTERANCE_SECONDS` = **60 s** por fala.
- Taxa de amostragem aceita: 8.000 a 96.000 Hz.
- Formato aceito: `wav` ou `pcm16`.

O servidor grava o áudio em diretório temporário e apaga no fim do pedido.
Nenhum arquivo de áudio vai para `data/`.

## 4. Mensagens do servidor → cliente

| `type`       | Campos                                                                                       | Endpoint    |
| ------------ | -------------------------------------------------------------------------------------------- | ----------- |
| `hello`      | `protocol` (int)                                                                              | ambos       |
| `state`      | `value`: `idle` \| `listening` \| `thinking` \| `speaking`; `session_id` no `thinking`; `turn_id` (opcional) e `stream_tts: true` no `thinking` quando o TTS em streaming está ativo | `/ws/chat`  |
| `transcript` | `text`, `client_id` (eco)                                                                      | `/ws/chat`  |
| `caption`    | `text` (acumulado), `final` (bool)                                                              | `/ws/chat`  |
| `audio`       | `rms` (0..1), `bands` (array 0..1), `pitch` (Hz, opcional); em `/ws/voice` também `speaking`, `thinking` | ambos |
| `speech_audio` | `turn_id`, `seq` (int), `data` (base64 de WAV), `final` (bool; hoje sempre `false`)             | `/ws/chat`  |
| `endpoint`   | `reason`: hoje `vad` (fim da fala detectado no servidor)                                      | `/ws/chat`  |
| `wake`        | `phrase` (palavra detectada)                                                                  | `/ws/voice` |
| `error`       | `code`, `message`                                                                              | ambos       |
| `pong`        | —                                                                                              | ambos       |

### 4.1 Streaming de resposta (C-006)

O turno segue esta ordem em `/ws/chat`:

```
state      { value: "thinking", session_id, turn_id, stream_tts: true }
transcript { text, client_id }
caption    { text: "<delta 1>",          final: false }
caption    { text: "<delta 1><delta 2>", final: false }
...
speech_audio { turn_id, seq: 0, data: "<WAV base64>", final: false }   (frase 1)
state      { value: "speaking", turn_id }
audio      { rms, bands }     (quadros reais do mesmo WAV da frase)
...
caption    { text: "<resposta completa>", final: true }
state      { value: "idle", turn_id }
audio      { rms: 0, bands: [] }
```

`caption` com `final: false` é atualização incremental. `caption` com
`final: true` fecha o turno. Com `JARVIS_TTS_STREAMING=true` (padrão), as
frases são sintetizadas em ordem e `speech_audio`/`audio` podem chegar antes
do `caption` final; `seq` cresce por turno e `turn_id` identifica o turno.
O cliente ignora `speech_audio` de turnos cancelados e limpa a fila no
`stopSpeaking`. Com a flag desligada, o servidor não envia `speech_audio` nem
`stream_tts` e segue a ordem antiga (`caption` final, `speaking`, quadros
`audio`, `idle`).

### 4.2 Fala do turno no navegador (D-003)

O servidor **não** toca áudio. Com o TTS em streaming, cada `speech_audio`
traz o WAV de uma frase; o cliente enfileira e toca em ordem. O envelope
`audio` vem do mesmo WAV (nenhuma síntese é repetida). Sem `speech_audio`,
quando o turno termina em `idle`, o cliente usa `POST /api/voice/speak`
como fallback e, se falhar, a voz do navegador. A resposta da Wake Word
("Sim, Halison?") continua por `POST /api/voice/speak`.

Sem áudio, o envelope tem `rms: 0` e `bands: []`. A esfera fica em repouso.

### 4.3 Interrupção por voz

Enquanto o JARVIS fala (`state: speaking` e quadros `audio`), uma entrada nova
corta a fala do turno atual:

- `audio_start` no `/ws/chat` interrompe a fala e responde `state: listening`.
- `user_text` no `/ws/chat` interrompe a fala e segue com `state: thinking` e
  `transcript` do texto novo.

O turno interrompido para de enviar quadros `audio` e **não** envia `state:
idle` nem `audio` de repouso. O estado de fala do detector de Wake Word
(`set_assistant_speaking`) volta a `false` na hora. Durante a fala a
pré-escuta da Wake Word fica pausada (o detector continua ligado); tocar em
FALAR cala o áudio e abre a captura do comando novo; um texto novo enviado
também cala o áudio.

### 4.4 Fim da fala pelo servidor (`JARVIS_VOICE_VAD`, Fase 3)

Com `JARVIS_VOICE_VAD=true`, o servidor processa cada `audio_chunk` com o
Silero VAD (janelas de 32 ms). Quando há fala suficiente e depois 600 ms
contínuos abaixo do limiar (faixa 600–800 ms), o servidor encerra a fala:

```
endpoint  { reason: "vad" }
transcript / state / caption / speech_audio ... (turno normal)
```

O `endpoint` é enviado **antes** de a transcrição terminar e o servidor já
começou a transcrever o áudio recebido; o cliente deve fechar o microfone
com `abort` (sem enviar `audio_end`). Eventuais `audio_chunk`/`audio_end`
atrasados são ignorados até o próximo `audio_start`. O cliente antigo ignora
o `endpoint` e continua encerrando por RMS + 800 ms com `audio_end`, que o
servidor aceita como caminho normal. Sem a flag, ou se o VAD falhar, o
protocolo fica exatamente como antes. A flag fica desligada por padrão até a
validação no microfone real (ver `docs/vad-avaliacao.md`).

### 4.5 Códigos de erro

| `code`                 | Quando                                                      | Fecha a conexão? |
| ---------------------- | ----------------------------------------------------------- | ---------------- |
| `invalid_json`         | Texto recebido não é JSON                                   | não              |
| `invalid_envelope`     | JSON não-objeto, ou `type` ausente/inválido                  | não              |
| `unsupported_version`  | `v` diferente de `1`                                        | não              |
| `unknown_type`         | `type` válido no protocolo, mas não no endpoint              | não              |
| `invalid_message`      | `user_text` com `text` vazio                                 | não              |
| `session_not_found`    | `session_id` enviado não existe                              | não              |
| `session_limit`        | Limite de sessões atingido ao criar uma sessão nova           | não              |
| `message_too_large`     | Mensagem maior que 64 KiB                                     | não              |
| `invalid_state`        | `audio_chunk` ou `audio_end` sem `audio_start`                 | não              |
| `invalid_sequence`     | `seq` fora de ordem                                          | não              |
| `invalid_audio`        | Base64 inválido, taxa ou formato inválido                      | não              |
| `audio_too_large`      | Fala acima de 2 MiB ou de 60 s                                 | não              |
| `stt_loading`          | O modelo de fala ainda carrega                                 | não              |
| `stt_unavailable`      | O pacote de fala não está instalado                           | não              |
| `stt_timeout`          | A transcrição passou do prazo                                 | não              |
| `stt_error`            | Falha interna na transcrição                                  | não              |
| `provider_unavailable` | Todos os provedores de IA falharam durante o turno              | não              |
| `wake_busy`            | Outra conexão `/ws/voice` já é dona da Wake Word                 | sim              |

Somente falha de `Origin` (close 1008), `wake_busy` e desconexão do cliente
encerram o socket.

## 5. Rotas HTTP de voz e visão

| Rota                     | Corpo                                          | Resposta                                  |
| ------------------------ | ---------------------------------------------- | ----------------------------------------- |
| `POST /api/voice/speak`  | `{"text": "..."}` (até 2.000 caracteres)        | `audio/wav` com `Cache-Control: no-store`  |
| `GET /api/vision/monitors` | — | `{"available", "count", "monitors", "combined"}` |
| `POST /api/vision/capture` | `{"monitor": 1, "confirm": true}` | `{"image", "width", "height", "format"}` |
| `POST /api/chat`          | `session_id`, `message`, `image` (base64), `image_mime`, `document` (base64), `document_name` | resposta do turno |

- `/api/voice/speak` devolve `503`/`tts_unavailable` sem o Piper.
- `/api/vision/capture` exige `confirm: true`. Sem confirmação, `400`.
- Captura desligada nas configurações devolve `403`/`capture_disabled`.
- Duas capturas em menos de 2 s devolvem `429`.
- A captura passa do limite de 5 MiB? O servidor reduz a imagem.
- `/api/chat` com imagem aceita `image/png`, `image/jpeg` e `image/webp`.
- Tipo de imagem inválido devolve `422`. Imagem acima de 5 MiB devolve `413`.
- Sem provedor com visão, `/api/chat` devolve `503`/`vision_unsupported`.
- O histórico guarda a mensagem com a marca `[imagem]`. O binário não fica.
- `/api/chat` com `document` e `document_name` lê PDF, DOCX, TXT, MD, CSV, JSON, LOG ou XML (até 5 MiB; até 10.000 caracteres no prompt). O texto entra com a marca `[Documento: nome]`. Extensão inválida ou documento sem texto devolve `422`; acima de 5 MiB devolve `413`.

## 6. Exemplo mínimo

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
{ "v": 1, "type": "audio", "rms": 0.4, "bands": [0.1, 0.2, 0.3, 0.2, 0.1, 0.05, 0.0, 0.0] }
{ "v": 1, "type": "state", "value": "idle" }
{ "v": 1, "type": "audio", "rms": 0, "bands": [] }
```

## 7. Compatibilidade

O servidor aceita hoje apenas `v: 1` (`SUPPORTED_VERSIONS` em
`ws_protocol.py`). Outro valor gera `error`/`unsupported_version`. A mensagem
lista as versões aceitas (`v=1`). Para uma v2, acrescente o valor à lista.

## 8. Correlação, captura e Wake Word

O contrato HTTP completo está em [contrato-http.md](contrato-http.md).

### Correlação de mensagens

- `client_id` (cliente → servidor) identifica a mensagem otimista da UI e volta
  no evento `transcript`, para deduplicação.
- `request_id` é opcional. Quando enviado, volta no `transcript`; quando
  ausente, o campo não aparece no envelope. O mesmo `request_id` reenviado com
  a mesma mensagem devolve o turno concluído sem chamar o provedor de novo.

### Reconexão

A conversa é identificada por `session_id`, não pelo socket. Depois de uma
queda, o cliente reconecta e reenvia `session_id`; o servidor continua a mesma
sessão. Um turno interrompido antes de `state: idle` não é retomado sozinho:
reenvie com o mesmo `request_id` (C-02).

### Erros estáveis

`provider_unavailable` traz mensagem fixa
(`O provedor de IA está indisponível. Tente de novo.`). Detalhes e texto de
terceiros ficam no log do servidor, nunca no envelope (N4/D-04).

### Captura de tela e Wake Word

- A interface captura a tela pelo seletor nativo do navegador
  (`getDisplayMedia`), abre o editor e envia a imagem final no turno seguinte
  de `/api/chat` (D-03). Nada é gravado em disco. O botão 🖥 MONITORES usa
  `GET /api/vision/monitors` e `POST /api/vision/capture` para escolher um
  monitor do servidor ou todos combinados (`monitor: 0`). Índice inexistente
  devolve `400`/`invalid_monitor`.
- `GET /api/voice/wake-word` informa `available`/`listening`; o `POST`
  correspondente liga e desliga a escuta (D-02). O detector é criado sempre na
  inicialização; `JARVIS_WAKE_WORD_ENABLED=true` só faz a escuta começar
  ligada. O `listening` segue o botão WAKE WORD: a pausa durante o TTS e a
  captura do comando não desligam o detector. Durante o TTS o detector é
  pausado (`set_assistant_speaking`) para o próprio áudio não disparar a
  palavra.
- A Wake Word usa como fonte única o detector do servidor. O cliente captura o
  microfone e envia blocos `audio` a `/ws/voice`. O servidor junta as amostras
  em memória (janela de 1,5 s, avanço de 0,75 s), descarta janelas com RMS
  abaixo de `JARVIS_WAKE_WORD_RMS` (padrão `0.01`), transcreve cada janela e
  compara com a palavra de ativação como palavra inteira. Duas janelas
  seguidas acionam o detector (cooldown de 3 s). Ao acionar, o servidor envia
  `{ "v": 1, "type": "wake", "phrase": "jarvis" }` no mesmo socket, e a
  interface abre a captura do comando em `/ws/chat`. Nada é gravado em disco.
  Sem `audio` recebido, o detector não dispara.
- Apenas uma conexão `/ws/voice` por vez é dona da Wake Word. Uma segunda
  recebe `hello` seguido de `error` com `code: "wake_busy"` e a conexão fecha;
  a interface mostra "A Wake Word já está em uso em outra aba". Ao fechar a
  dona, a próxima conexão pode assumir.
