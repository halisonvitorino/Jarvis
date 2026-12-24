# Plano de implementação — Redução de latência da cascata de voz do JARVIS

> Documento de trabalho para execução por agente de IA ou desenvolvedor.
> Escrito em 2026-12-24 a partir da leitura do código da branch
> `feat/avatar-expressive` (head `9fed31e`).
> Siga as fases **na ordem**. Não pule a Fase 0 (medição): sem baseline,
> nenhum ganho pode ser comprovado.

---

## 1. Contexto e problema

O JARVIS conversa por voz em cascata:

```
microfone (navegador) → Whisper (STT) → LLM (streaming) → Piper (TTS) → alto-falante
```

A latência percebida pelo usuário é o tempo entre **ele parar de falar** e
**ouvir a primeira palavra da resposta**. Hoje esse tempo é a soma de quatro
esperas em fila, sem sobreposição:

| # | Etapa | Onde está no código | Custo conhecido |
|---|-------|--------------------|-----------------|
| 1 | Espera de silêncio para encerrar a fala | `jarvis/ui/tanstack/src/lib/audio-capture.ts`, `CAPTURE_SILENCE_MS = 1200` | **1.200 ms fixos** em toda interação |
| 2 | Transcrição da fala inteira | `jarvis/voice/stt.py`, faster-whisper `base`, int8, `beam_size` padrão (5), modelo com carga preguiçosa | variável; primeira fala após subir o servidor paga a carga do modelo |
| 3 | Geração do LLM | `jarvis/brain/conversation_manager.py` (`chat_stream`), repassado por `_relay_stream` em `jarvis/ui/routes_ws.py` | já faz streaming para a legenda (`caption`), mas **ninguém consome o stream para falar** |
| 4 | Síntese de voz da resposta inteira | `_run_turn` espera o stream acabar, envia `caption final`, e só então o frontend chama `POST /api/voice/speak` com o texto completo (`say()` em `jarvis/ui/tanstack/src/routes/index.tsx`) | proporcional ao tamanho da resposta |

### Defeito adicional encontrado (corrigir na Fase 2)

O Piper sintetiza a **mesma resposta duas vezes**:

1. No servidor, `_emit_speech_audio` (`routes_ws.py`) chama
   `tts.synthesize_bytes(response_text)` só para calcular o envelope
   RMS/bandas que anima o avatar — o WAV gerado é descartado.
2. No frontend, `say()` faz `POST /api/voice/speak` com o texto completo e
   o servidor sintetiza de novo para devolver o WAV que é tocado.

Além do desperdício de CPU, os dois caminhos podem dessincronizar o estado
`speaking` do avatar com o áudio real.

### Fatos do ambiente do usuário (não presumir hardware melhor)

- Windows, CPU modesta, **sem GPU capaz** de rodar modelo speech-to-speech
  (PersonaPlex e afins estão fora de cogitação).
- Idioma: português brasileiro. Qualquer solução só-inglês está descartada.
- Palavra de ativação atual: "mike" (configurada no `.env` local).
- Diagnóstico de 2026-12-24: fala do usuário em RMS 0,03–0,07; ruído
  ambiente em 0,007–0,012; Whisper transcreve corretamente na maioria das
  janelas. Wake Word já ajustada (1 janela ativa, tolerância de 4 s).

---

## 2. Objetivos e metas mensuráveis

Medir sempre **tempo até a primeira palavra audível** (TTFA — *time to first
audio*), do `audio_end` até o evento `onplay` do primeiro áudio no frontend.

Metas após todas as fases (resposta curta, provedor LLM remoto rápido):

- TTFA p50 ≤ **1.500 ms**; p95 ≤ **2.500 ms** (excluindo tempo de geração
  quando o provedor estiver lento — registrar separadamente).
- Nenhuma regressão funcional: interrupção por voz, Wake Word pausada
  durante a fala, fallback para voz do navegador e estados do avatar
  (`idle/listening/thinking/speaking`) continuam funcionando.
- Nenhuma dependência nova obrigatória; tudo atrás de flag com padrão seguro.

Fora de escopo: trocar o modelo de STT/TTS, modelo speech-to-speech,
mudança de provedor LLM, redesenho da UI.

---

## 3. Regras gerais de execução

1. Trabalhar na branch `feat/avatar-expressive` (ou branch nova a partir
   dela, se o usuário pedir). Commits pequenos, um por fase, mensagem em
   português no padrão do repo (`feat(voice): ...`, `fix(voice): ...`).
2. **Respeitar a arquitetura existente.** Não reescrever `routes_ws.py` nem
   `index.tsx` (este último tem ~1.500 linhas; mexer só nos trechos
   necessários, sem reformatar o arquivo — **não rodar prettier nele**).
3. Toda mudança de comportamento atrás de flag em `jarvis/core/config.py`
   (prefixo `JARVIS_`), documentada em `.env.example` e na tabela do
   `README.md`, seguindo o padrão das flags `JARVIS_WAKE_WORD_*`.
4. Protocolo WebSocket é versionado (`jarvis/ui/ws_protocol.py`,
   `docs/protocolo-ws.md`). Qualquer mensagem nova exige: tipo registrado
   em `SERVER_MESSAGE_TYPES`, documentação em `docs/protocolo-ws.md` e
   `docs/contrato-http.md` quando aplicável, e compatibilidade com cliente
   antigo (campo novo opcional, nunca remoção).
5. Segurança da Fase 5 não pode regredir: nada de abrir rota nova sem
   passar pelos middlewares existentes; áudio continua sem ir para disco
   (exceto cache de frases da Fase 5, se implementado, só com frases fixas
   do próprio sistema, nunca fala do usuário).
6. Testes existentes precisam continuar passando:
   - Backend: `pytest tests/voice-tests/ tests/test_ws_states.py` (ajustar
     caminhos conforme o repo) e a suíte completa antes do push final.
   - Frontend: `cd jarvis/ui/tanstack && npx tsc --noEmit && npm test &&
     npx eslint src/lib src/components/avatar` (o lint de
     `src/routes/index.tsx` tem erros pré-existentes; não "corrigir" junto).
7. Ao final de cada fase: rodar os testes da fase, registrar os números de
   latência antes/depois no commit ou em `docs/PROGRESS.md`, e só então
   seguir. Se uma fase não trouxer ganho medido, reverter a fase, não
   empilhar a próxima por cima.

---

## 4. Fase 0 — Instrumentação de latência (obrigatória, primeira)

**Objetivo:** saber onde o tempo vai, por turno, antes de otimizar.

### Implementação

1. Criar `jarvis/voice/latency.py` com um coletor simples por turno:
   dicionário de marcos com `time.monotonic()`, método `mark(nome)` e
   `report()` que devolve os intervalos em ms.
2. Marcos mínimos, nesta ordem:
   - `audio_end_recebido` (servidor, em `routes_ws.py` ao fechar a fala)
   - `stt_inicio`, `stt_fim` (em torno de `_transcribe`)
   - `llm_primeiro_delta` (primeiro evento `delta` em `_relay_stream`)
   - `llm_fim` (evento `done`)
   - `tts_inicio`, `tts_fim` (em torno de cada síntese; na Fase 2 vira
     `tts_primeira_frase_fim`)
   - `audio_enviado` (quando o primeiro áudio sai para o cliente)
3. Logar uma linha por turno, atrás da flag `JARVIS_VOICE_LATENCY_LOG`
   (padrão `false`):
   `[VOICE-LATENCY] stt=420ms llm_ttft=610ms llm_total=2100ms tts=380ms total=...`
4. No frontend, registrar (console, atrás de `VITE_JARVIS_LATENCY_LOG=1`)
   o instante do `audio_end` enviado e do `onplay` do primeiro áudio, para
   fechar o TTFA real incluindo rede local e reprodução.

### Testes

- Unitário do coletor: ordem dos marcos, intervalos calculados, marco
  ausente não quebra o relatório.
- Integração: turno de voz simulado (STT/TTS falsos) gera a linha de log
  com todos os marcos quando a flag está ligada, e nenhuma quando desligada.

### Critério de aceite

- Com a flag ligada, 5 interações reais produzem 5 linhas completas.
- Baseline registrado (p50/p95 de cada etapa) em `docs/PROGRESS.md` ou no
  corpo do commit. **Sem baseline, não avançar.**

---

## 5. Fase 1 — Ganhos rápidos de configuração e carga

**Objetivo:** cortar custo fixo sem mudar arquitetura.

### Implementação

1. **Pré-carregar o Whisper na subida do servidor**, em thread de fundo,
   quando a voz estiver habilitada — mesmo espírito de
   `warm_up_embeddings`. Hoje a carga preguiçosa faz a primeira fala
   transcrever vazio ou esperar. Flag `JARVIS_STT_WARMUP` (padrão `true`
   quando voz ligada). Falha de carga não pode derrubar o servidor: logar
   e seguir (voz é opcional, padrão já usado em `_create_wake_word`).
2. **`beam_size` configurável** no STT: `JARVIS_STT_BEAM_SIZE` (padrão
   manter o atual; recomendar `1` para comandos curtos no `.env.example`
   com comentário). Passar para `model.transcribe(...)` nos dois métodos
   (`transcribe` e `transcribe_from_bytes`). Atenção: a Wake Word usa o
   mesmo STT; validar que `beam_size=1` não degrada a detecção de "mike"
   (teste manual da seção 10).
3. **`cpu_threads` configurável**: `JARVIS_STT_CPU_THREADS` (padrão `0` =
   padrão da biblioteca), repassado ao `WhisperModel`.
4. **Silêncio de fim de fala menor e configurável no frontend:**
   `CAPTURE_SILENCE_MS` de 1200 → 800, exposto como constante nomeada com
   comentário do trade-off (cortar pausa natural x latência). Não baixar
   de 700 nesta fase; a Fase 3 trata endpoint direito com VAD.

### Testes

- Unitário: config nova é lida e repassada (mock do `WhisperModel`
  capturando kwargs).
- Unitário frontend: constante nova é usada pelo `startCapture`
  (teste existente de `audio-capture.test.ts` ajustado).
- Manual: primeira fala após subir o servidor transcreve (não volta
  vazia); Wake Word continua ativando com "mike" falado uma vez.

### Critério de aceite

- Primeira interação sem custo de carga do modelo (marco `stt` da Fase 0
  comparável às seguintes).
- TTFA p50 cai pelo menos ~300 ms só com o silêncio menor, sem aumento de
  cortes de fala percebidos no teste manual.

---

## 6. Fase 2 — TTS por frases em streaming (maior ganho)

**Objetivo:** a primeira frase da resposta é sintetizada e tocada enquanto
o LLM ainda gera o resto. Eliminar a síntese duplicada.

### Desenho

1. **Fatiador de frases** `jarvis/voice/sentence_splitter.py`:
   - Entrada incremental: recebe deltas de texto, emite frases completas.
   - Corta em `.`, `!`, `?`, `…` seguidos de espaço/fim, com proteções:
     abreviações (`Sr.`, `Dra.`, `etc.`), números decimais (`3.14`,
     `1.000`), reticências, aspas e parênteses de fechamento.
   - Primeira frase pode sair mais cedo: se o buffer passar de ~120
     caracteres sem pontuação final, corta na última vírgula/ponto e
     vírgula — o objetivo é começar a falar logo.
   - `flush()` no fim do stream emite o resto.
   - Reutilizar a limpeza de texto falável existente (`clean_text_for_tts`
     no backend; `speakableText` no frontend é o espelho — manter os dois
     coerentes ou centralizar no backend e simplificar o frontend).
2. **Pipeline no servidor** (`routes_ws.py`):
   - `_relay_stream` ganha um callback opcional `on_sentence(texto)`
     chamado a cada frase completa do acumulador.
   - Cada frase entra numa fila; um worker sintetiza com o Piper
     (`synthesize_bytes`) **na ordem**, sem bloquear o consumo do stream.
   - Cada áudio pronto é enviado ao cliente como mensagem nova do
     protocolo, ex.: `{"type": "speech_audio", "seq": n, "data": "<base64
     WAV>", "final": false}` — registrar em `ws_protocol.py` e documentar.
     Alternativa aceitável: endpoint HTTP por frase com URL temporária em
     memória; preferir WebSocket para não criar rota nova.
   - O envelope RMS/bandas do avatar é calculado **do mesmo WAV** que vai
     ser tocado, no servidor, e enviado junto ou imediatamente antes de
     cada frase — fim da síntese duplicada. Remover a chamada de síntese
     de `_emit_speech_audio` que só calculava envelope; o estado
     `speaking` passa a acompanhar a fila de frases (começa no primeiro
     áudio, termina quando a fila esvazia e o stream acabou).
   - **Interrupção:** o `cancel` existente precisa esvaziar a fila de
     frases, parar a síntese em andamento na próxima frase e avisar o
     cliente para descartar áudios com `seq` do turno cancelado (incluir
     `turn_id` nas mensagens para o cliente ignorar resíduo).
   - **Wake Word pausada** durante todo o período em que houver áudio na
     fila ou tocando (`set_assistant_speaking`), como hoje.
   - **Fallback:** se o Piper falhar numa frase, logar, pular a frase e
     seguir; se falhar em todas, o cliente cai para a voz do navegador
     com o texto completo (comportamento atual preservado). Flag
     `JARVIS_TTS_STREAMING` (padrão `true` após validado; `false` volta ao
     caminho antigo inteiro, sem meio-termo).
3. **Frontend** (`voice.ts` + trecho mínimo em `index.tsx`):
   - Fila de reprodução: recebe `speech_audio`, enfileira e toca em ordem
     com `playSpeech`; `onended` puxa o próximo da fila.
   - `stopSpeaking` limpa a fila inteira, não só o áudio atual.
   - O `say()` atual (POST `/api/voice/speak` com texto completo) vira
     apenas fallback e caminho da Wake Word ("Sim, Halison?"), que já é
     frase única e curta.
   - Estados: `speaking` no primeiro `onplay`; `idle` só quando a fila
     esvazia **e** o turno terminou.

### Testes

- Unitários do fatiador: frases simples, abreviações, decimais,
  reticências, delta cortando no meio da palavra, flush final, texto sem
  pontuação longa (corte por tamanho), markdown/código removidos antes.
- Integração backend com TTS falso: stream de deltas conhecido gera
  frases na ordem, áudios com `seq` crescente, envelope presente,
  `cancel` no meio esvazia a fila e não envia frase nova.
- Frontend: fila toca em ordem, `stopSpeaking` limpa tudo, áudio de turno
  cancelado é ignorado, fallback quando não chega áudio nenhum.
- Regressão: turno só-texto (sem voz) inalterado; Wake Word continua
  respondendo "Sim, Halison?".

### Critério de aceite

- Resposta de 3+ frases: primeira palavra audível **antes** de o LLM
  terminar de gerar (verificável nos marcos da Fase 0:
  `tts_primeira_frase_fim` < `llm_fim`).
- Nenhuma síntese duplicada: log/contador mostra 1 síntese por frase.
- Interromper no meio para a fala em < 500 ms e não toca frase atrasada.

---

## 7. Fase 3 — Endpoint de fala com VAD

**Objetivo:** encerrar a fala do usuário mais cedo e sem cortar pausas
naturais, substituindo o limiar de volume + tempo fixo.

### Implementação

1. Avaliar **Silero VAD** (modelo pequeno, CPU) no frontend via WASM ou no
   servidor sobre os blocos já recebidos. Preferir servidor se o custo por
   bloco for baixo, para não adicionar dependência pesada ao bundle;
   medir antes de decidir e registrar a decisão.
2. Regra de endpoint: probabilidade de fala abaixo do limiar por
   **600–800 ms** contínuos **e** fala mínima detectada antes — só então
   `audio_end`. Pausa curta no meio da frase não encerra.
3. Manter o caminho atual como fallback atrás de flag
   (`JARVIS_VOICE_VAD`, padrão `false` até validar no ambiente real do
   usuário, que tem ruído ambiente RMS 0,007–0,012).
4. Expor no log de diagnóstico (mesmo espírito do `[WAKE-DEBUG]`):
   decisão de endpoint com tempo de silêncio acumulado, atrás de flag.

### Testes

- Unitário da máquina de estados do endpoint com sequências sintéticas de
  probabilidade: fala contínua, pausa curta, pausa longa, só ruído,
  fala que começa e para.
- Manual no ambiente real: 10 comandos naturais sem corte prematuro;
  comparar TTFA com a Fase 1.

### Critério de aceite

- Silêncio de endpoint efetivo ≤ 800 ms sem cortes percebidos em 10/10
  comandos de teste.
- Se o VAD não superar o método atual no ambiente do usuário, manter
  desligado e documentar — não forçar.

---

## 8. Fase 4 — Modo voz no LLM e transcrição antecipada

**Objetivo:** menos texto para gerar e falar; começar a pensar antes.

### Implementação

1. **Prompt de modo voz:** quando o turno vem por voz, instruir resposta
   curta e falável (frases curtas, sem markdown, sem listas longas),
   mantendo a opção de detalhar se o usuário pedir. Não alterar o prompt
   do modo texto.
2. **Teto de tokens menor no turno de voz**, configurável
   (`JARVIS_VOICE_MAX_TOKENS`), respeitado pelos provedores que aceitam o
   parâmetro; quem não aceita, ignora sem erro.
3. **Roteamento por latência no modo voz:** preferir o provedor/modelo
   configurado como rápido para voz (`JARVIS_VOICE_PROVIDER`), com
   fallback para a ordem normal em caso de falha — sem quebrar o
   `model_router` existente.
4. **Transcrição parcial (opcional, só se as fases anteriores não
   bastarem):** transcrever janelas parciais enquanto o usuário fala e,
   no `audio_end`, transcrever só o trecho final, reaproveitando o
   parcial estável. Exige cuidado com CPU competindo com a Wake Word;
   medir impacto antes de manter.

### Testes

- Unitário: turno de voz monta prompt/teto certos; turno de texto
  inalterado.
- Integração: provedor de voz indisponível cai para o próximo sem erro
  para o usuário.
- Manual: respostas faladas soam naturais e mais curtas; pedir "detalha
  isso" volta a gerar resposta longa.

### Critério de aceite

- `llm_total` e tempo total de fala caem nas respostas típicas sem perda
  percebida de qualidade (avaliação do usuário).

---

## 9. Fase 5 — Frases de espera e cache (polimento)

**Objetivo:** esconder latência inevitável atrás de resposta imediata.

### Implementação

1. Conjunto pequeno de frases fixas de espera ("Hum, deixa eu ver.",
   "Um instante.") pré-sintetizadas na subida do servidor e guardadas em
   memória (não em disco, ou em disco só com as frases do sistema).
2. Se o primeiro delta do LLM não chegar em ~900 ms, tocar uma frase de
   espera (no máximo uma por turno, variando entre elas) enquanto o
   pipeline continua. Nunca tocar se a resposta já começou.
3. Cache de síntese por hash do texto para frases repetidas do sistema
   (saudação da Wake Word, confirmações), com limite de tamanho e
   invalidação simples. Nunca cachear fala do usuário.

### Testes

- Unitário: frase de espera só dispara após o prazo e uma vez por turno;
  cancelamento impede o disparo.
- Manual: pergunta lenta gera espera natural; pergunta rápida não gera
  espera nenhuma.

### Critério de aceite

- Nenhum turno com silêncio > ~1,2 s sem nenhum retorno audível, salvo
  falha de provedor (que já tem mensagem de erro própria).

---

## 10. Validação final (todas as fases)

### Automatizada

```powershell
# Backend
pytest tests/voice-tests/ -q
pytest -q   # suíte completa antes do push final

# Frontend
cd jarvis/ui/tanstack
npx tsc --noEmit
npm test
npx eslint src/lib src/components/avatar
npm run build
cd ../../..
python scripts/publish_ui_static.py
```

### Manual (ambiente real do usuário, nesta ordem)

1. Subir o servidor; **primeira** fala já transcreve e responde.
2. Wake Word: falar "mike" uma vez, posição normal → ativa e responde.
3. Comando curto ("que horas são?") → resposta falada sem espera longa.
4. Pergunta de resposta longa → começa a falar antes de terminar de gerar;
   avatar em `speaking` sincronizado com o áudio.
5. Interromper no meio da fala → para rápido, não toca frase atrasada,
   volta a ouvir.
6. Pausa no meio da frase do usuário → não corta o comando.
7. Desligar o Piper (ou simular falha) → cai para a voz do navegador.
8. Turno só-texto continua igual; legenda em streaming intacta.
9. Comparar `[VOICE-LATENCY]` com o baseline da Fase 0 e registrar.

### Rollback

Cada fase tem flag própria; desligar a flag volta ao comportamento
anterior sem redeploy de código. Se algo regredir em uso real, desligar a
flag da fase, registrar o motivo e corrigir com calma — não empilhar
correção sobre comportamento quebrado.

---

## 11. Ordem de execução resumida

1. **Fase 0** — medir (baseline obrigatório).
2. **Fase 1** — warmup do Whisper, `beam_size`/`cpu_threads`, silêncio
   1200 → 800 ms.
3. **Fase 2** — TTS por frases em streaming + fim da síntese duplicada.
4. **Fase 3** — VAD para endpoint (só mantém se ganhar no ambiente real).
5. **Fase 4** — modo voz no LLM; transcrição parcial só se precisar.
6. **Fase 5** — frases de espera e cache de frases do sistema.
7. Validação final completa + números antes/depois registrados.

Não inverter a ordem: a Fase 2 depende dos marcos da Fase 0 para provar
ganho, e as Fases 3–5 só fazem sentido com o pipeline da Fase 2 estável.
