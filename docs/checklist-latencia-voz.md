# Checklist - coleta de latência do chat de voz

Use este checklist para coletar o "antes" e comparar com o "depois". As linhas
lidas pelo script `scripts/voice_latency_report.py` são:

- servidor (`JARVIS_VOICE_LATENCY_LOG=true`): `[VOICE-LATENCY] stt=...ms
  llm_ttft=...ms llm_total=...ms tts=...ms total=...ms`;
- navegador (`VITE_JARVIS_LATENCY_LOG=1`): `[VOICE-LATENCY] ttfa=...ms`.

Os comandos abaixo são para PowerShell, na raiz do projeto, com o venv ativado.
O log do servidor fica em `logs/jarvis.log`; se `JARVIS_LOG_DIR` for outro,
ajuste o caminho nos comandos.

## 1. Preparar e subir o "antes"

Crie a pasta dos snapshots e suba com os logs ligados e as flags das Fases 1-5
desligadas (comparação aproximada):

```powershell
New-Item -ItemType Directory -Force data/voice-latency | Out-Null
$env:JARVIS_VOICE_LATENCY_LOG = "true"
$env:VITE_JARVIS_LATENCY_LOG = "1"
$env:JARVIS_STT_WARMUP = "false"
$env:JARVIS_TTS_STREAMING = "false"
$env:JARVIS_VOICE_FILLER_ENABLED = "false"
$env:JARVIS_TTS_CACHE = "false"
$env:JARVIS_VOICE_VAD = "false"
python scripts/start_dev.py
```

Esse "antes" não volta o silêncio do microfone para 1200 ms (hoje é 800 ms)
nem desliga o modo voz do prompt. O baseline exato anterior às Fases 1-5 é o
commit `a389e0f`; para usá-lo, rode um checkout nesse commit com as mesmas
variáveis de log, copie o console do frontend dele e passe ao script o
`logs/jarvis.log` desse checkout. Com `JARVIS_STT_WARMUP=false`, a primeira
fala inclui a carga do Whisper; isso faz parte do "antes".

Abra `http://127.0.0.1:8080`, abra o DevTools (F12) -> Console e filtre por
`VOICE-LATENCY`.

## 2. Interações reais (5 por coleta)

Reinicie o servidor antes da coleta e faça os 5 comandos abaixo, falando de
forma natural no microfone (botão **FALAR** ou Wake Word):

- [ ] 1. "que horas são?"
- [ ] 2. "quanto é doze vezes oito?"
- [ ] 3. "qual é a previsão do tempo para amanhã?"
- [ ] 4. "me explique em poucas palavras como funciona a fotossíntese"
- [ ] 5. Uma pergunta com uma pausa natural no meio da frase (ex.: "me diz ...
  qual é a capital do Brasil?")

Anote data/hora, flags usadas e algum turno que falhou ou teve transcrição
errada.

- [ ] Cada turno gerou uma linha `[VOICE-LATENCY]` no `logs/jarvis.log`.
- [ ] Cada turno gerou uma linha `[VOICE-LATENCY] ttfa=...ms` no console.

## 3. Copiar o TTFA e calcular o snapshot do "antes"

Copie as 5 linhas `[VOICE-LATENCY] ttfa=...ms` do console e cole no arquivo
abaixo (salve e feche o Bloco de Notas):

```powershell
notepad data/voice-latency/ttfa-antes.txt
```

Pare o servidor com Ctrl+C e rode:

```powershell
python scripts/voice_latency_report.py logs/jarvis.log data/voice-latency/ttfa-antes.txt --last 5 --label antes --save antes
```

`--last 5` usa as 5 últimas linhas de cada tipo (turnos e TTFA), então linhas
antigas do log não entram. O snapshot fica em
`data/voice-latency/antes.json`.

- [ ] A saída mostra `turnos do servidor: 5` e `TTFA do navegador: 5`.
- [ ] A tabela mostra N=5 nas etapas esperadas.
- [ ] O snapshot foi salvo em `data/voice-latency/antes.json`.

Salve o snapshot logo depois de coletar: o log rotaciona em 5 MiB e linhas
antigas podem sair.

## 4. Subir o "depois" e repetir

Ainda na mesma janela do PowerShell, ligue as flags padrão atuais e suba de
novo:

```powershell
$env:JARVIS_VOICE_LATENCY_LOG = "true"
$env:VITE_JARVIS_LATENCY_LOG = "1"
$env:JARVIS_STT_WARMUP = "true"
$env:JARVIS_TTS_STREAMING = "true"
$env:JARVIS_VOICE_FILLER_ENABLED = "true"
$env:JARVIS_TTS_CACHE = "true"
$env:JARVIS_VOICE_VAD = "false"
python scripts/start_dev.py
```

Repita os 5 comandos da seção 2 e copie o TTFA para o novo arquivo:

```powershell
notepad data/voice-latency/ttfa-depois.txt
```

Pare o servidor com Ctrl+C e rode:

```powershell
python scripts/voice_latency_report.py logs/jarvis.log data/voice-latency/ttfa-depois.txt --last 5 --label depois --save depois --compare antes
```

A comparação mostra `dif = depois - antes`: valor negativo significa mais
rápido. Para gerar texto pronto para colar no `docs/PROGRESS.md`, acrescente
`--markdown`:

```powershell
python scripts/voice_latency_report.py logs/jarvis.log data/voice-latency/ttfa-depois.txt --last 5 --label depois --compare antes --markdown
```

- [ ] `turnos do servidor: 5` e `TTFA do navegador: 5` na saída.
- [ ] p50 e p95 de `total` e `ttfa` registrados no `docs/PROGRESS.md`.
- [ ] p50 e p95 de `stt`, `llm_ttft`, `llm_total` e `tts` registrados.
- [ ] Meta do plano conferida: TTFA p50 <= 1500 ms e p95 <= 2500 ms (com
  provedor rápido; anote se o provedor estava lento).

## 5. Validação manual das fases (seção 10 do plano)

- [ ] Primeira fala após subir o servidor transcreve e responde.
- [ ] Wake Word "mike" falada uma vez ativa e responde.
- [ ] Comando curto responde sem espera longa.
- [ ] Resposta longa começa a falar antes de o LLM terminar; avatar em
  `speaking` sincronizado com o áudio.
- [ ] Interromper no meio da fala para rápido e não toca frase atrasada.
- [ ] Pausa natural no meio do comando não corta a fala.
- [ ] Falha do Piper cai para a voz do navegador.
- [ ] Turno só-texto e legenda em streaming continuam iguais.

## 6. Validar o VAD no microfone real (opcional, Fase 3)

Pare o servidor, suba com o VAD ligado e faça 10 comandos reais variados
(curtos, longos e com pausa natural no meio):

```powershell
$env:JARVIS_VOICE_VAD = "true"
$env:JARVIS_VOICE_VAD_DEBUG = "true"
python scripts/start_dev.py
```

- [ ] Nenhum comando foi cortado antes de terminar.
- [ ] Compare `total` do log com a coleta sem VAD.
- [ ] Se houver corte, aumente `JARVIS_VOICE_VAD_SILENCE_MS` (até 800) ou
  volte `JARVIS_VOICE_VAD` para `false` e registre em
  `docs/vad-avaliacao.md`.

Com o VAD ligado o cliente não envia `audio_end`, então o console não grava
`ttfa=...ms`. Use `total` do servidor nessa comparação.
