# Avaliação do Silero VAD (Fase 3 do plano de latência)

Data: 24/12/2026. Script: `scripts/evaluate_vad.py`.

## Escolha: servidor

O Silero VAD roda no servidor, sobre os `audio_chunk` recebidos no `/ws/chat`.

- O modelo ONNX `silero_vad_v6.onnx` já vem no `faster-whisper` instalado e o
  `onnxruntime` já está no ambiente. Nenhuma dependência nova é obrigatória e
  o bundle do frontend não cresce.
- Custo medido: **~0,39 ms por janela de 32 ms** (um thread, CPU), muito
  abaixo do tempo real. A inferência em streaming foi comparada com o modo em
  lote do `faster-whisper` no mesmo WAV e a diferença máxima foi **0,0**.
- O endpoint do navegador (RMS >= 0,02 + 800 ms) continua como fallback se o
  modelo faltar, se a flag estiver desligada ou se a inferência falhar.

## Método da comparação

Conjunto padrão (`python scripts/evaluate_vad.py`): 10 comandos PT-BR montados
com os WAVs de fala de `data/voice/output`, silêncio inicial/final removido,
fala normalizada em RMS 0,05 e ruído branco em RMS 0,01 (cenário de fundo do
plano).

- **Endpoint atual**: blocos de 4096 amostras a 48 kHz (85,3 ms), RMS >= 0,02,
  silêncio de 800 ms (`audio-capture.ts`).
- **Silero VAD**: janelas de 32 ms, limiar 0,5, 200 ms de fala mínima,
  silêncio contínuo de 600 ms e blocos de captura de 100 ms (tempo do
  `endpoint` = fim do bloco em que a regra dispara).
- **Fim real**: fim do último clipe de fala antes do silêncio/ruído final.
- **Corte**: endpoint antes do fim real menos 100 ms (pausa no meio da frase).
- Cenários: 5 comandos simples, 4 com pausa de 300–500 ms no meio e 1
  cenário de estresse com pausa de 700 ms. Também roda um trecho só de ruído.

## Resultados (silêncio de 600 ms)

| Cenário | Fim real | Atual (RMS+800) | VAD Silero | Ganho | Corte? |
| --- | ---: | ---: | ---: | ---: | --- |
| comando 1 (simples) | 1380 ms | +753 ms | +620 ms | +133 ms | — |
| comando 2 (simples) | 1760 ms | +629 ms | +640 ms | -11 ms | — |
| comando 3 (simples) | 2200 ms | +701 ms | +600 ms | +101 ms | — |
| comando 4 (simples) | 1540 ms | +764 ms | +660 ms | +104 ms | — |
| comando 5 (simples) | 1660 ms | +729 ms | +740 ms | -11 ms | — |
| comando 6 (pausa 300 ms) | 3140 ms | +615 ms | +660 ms | -45 ms | — |
| comando 7 (pausa 400 ms) | 4060 ms | +719 ms | +640 ms | +79 ms | — |
| comando 8 (pausa 500 ms) | 3940 ms | +753 ms | +660 ms | +93 ms | — |
| comando 9 (pausa 500 ms) | 3400 ms | +781 ms | +700 ms | +81 ms | — |
| comando 10 (pausa 700 ms) | 4360 ms | -1971 ms | -1960 ms | -11 ms | ambos |
| só ruído (sem fala) | — | — | — | — | ok |

Resumo dos 9 comandos típicos:

- Latência média: **atual 716 ms**, **VAD 658 ms** (ganho médio ~58 ms).
- Máximo do VAD: **740 ms** (≤ 800 ms do critério).
- Cortes: **0** no atual e **0** no VAD; pausas de 300–500 ms não cortam.
- Só ruído: nenhum falso endpoint nos dois métodos.
- Pausa longa de 700 ms: os dois métodos cortam; não entrou como ganho nem
  como regressão.

Com silêncio de 650 ms o VAD ficou em média 736 ms (20 ms mais lento que o
atual), por isso o padrão da flag ficou em 600 ms. O ganho é menor que os
150 ms teóricos porque o RMS atual já perde a fala ~100 ms antes do fim real
e os blocos de 100 ms arredondam o disparo do VAD para cima.

## Decisão

- `JARVIS_VOICE_VAD=false` continua o padrão. Com a flag ligada, o servidor
  encerra a fala, manda `endpoint` e o cliente fecha o microfone sem
  `audio_end`.
- A flag está implementada e testada, mas **não foi ativada por padrão**:
  esta sessão não tem microfone real e o plano exige 10/10 comandos reais
  sem cortes. O ganho sintético (~58 ms) é pequeno diante do risco de cortar
  uma pausa natural maior no microfone real.
- Validação pendente no ambiente do usuário:
  `python scripts/evaluate_vad.py --recordings <pasta com WAVs reais>` ou
  `JARVIS_VOICE_VAD=true` com `JARVIS_VOICE_VAD_DEBUG=true`. Se houver corte,
  aumentar `JARVIS_VOICE_VAD_SILENCE_MS` (até 800) ou manter a flag em
  `false`.
