/**
 * Captura real do microfone para o backend (D-004).
 *
 * Usa `getUserMedia` e `AudioContext`, sem `SpeechRecognition`. O áudio é
 * convertido para PCM 16 bits mono em 16 kHz e enviado em blocos de 100 ms.
 *
 * O áudio não fica em disco e as faixas são liberadas no fim da captura.
 */

import { micErrorMessage, type MediaDevicesLike } from "./voice";

/** Taxa de amostragem enviada ao backend. */
export const CAPTURE_RATE = 16000;
/**
 * Duração de cada bloco enviado, em milissegundos.
 *
 * 100 ms limita o atraso extra do endpoint por VAD no servidor (Fase 3) e
 * deixa o endpoint atual do navegador sem atraso adicional.
 */
export const CAPTURE_CHUNK_MS = 100;
/** Quantidade de amostras por bloco. */
export const CAPTURE_CHUNK_SAMPLES = (CAPTURE_RATE * CAPTURE_CHUNK_MS) / 1000;
/**
 * Tempo de silêncio que encerra a fala, em milissegundos.
 *
 * Trade-off: 800 ms corta a latência em 400 ms, mas uma pausa natural maior
 * que isso no meio da frase encerra o comando. Não baixar de 700 ms sem VAD.
 */
export const CAPTURE_SILENCE_MS = 800;
/** Nível de RMS que conta como fala. */
export const CAPTURE_SPEECH_RMS = 0.02;
/** Limite de uma fala, em milissegundos. Fica abaixo do limite do servidor. */
export const CAPTURE_MAX_MS = 25000;
/** Duração de cada bloco de pré-escuta da Wake Word, em milissegundos. */
export const WAKE_CHUNK_MS = 200;
/** Quantidade de amostras por bloco de pré-escuta (16 kHz). */
export const WAKE_CHUNK_SAMPLES = (CAPTURE_RATE * WAKE_CHUNK_MS) / 1000;

/** Mensagem enviada ao WebSocket durante a captura. */
export type CaptureMessage = Record<string, unknown>;
/** Destino das mensagens de captura (o WebSocket do chat). */
export type CaptureSink = (message: CaptureMessage) => void;

/** Nó de áudio que entrega as amostras do microfone. */
export type ScriptProcessorLike = {
  onaudioprocess:
    | ((event: { inputBuffer: { getChannelData: (channel: number) => Float32Array } }) => void)
    | null;
  connect: (node: unknown) => void;
  disconnect: () => void;
};

/** Contexto de áudio reduzido ao que a captura usa. */
export type AudioContextLike = {
  sampleRate: number;
  destination: unknown;
  createMediaStreamSource: (stream: unknown) => {
    connect: (node: unknown) => void;
    disconnect?: () => void;
  };
  createScriptProcessor: (size: number, input: number, output: number) => ScriptProcessorLike;
  close?: () => Promise<void>;
};

/** Opções da captura. Os dublês dos testes passam o contexto pronto. */
export type CaptureOptions = {
  media?: MediaDevicesLike;
  sink: CaptureSink;
  context?: AudioContextLike;
  contextCtor?: new () => AudioContextLike;
  /** Silêncio, depois da fala, que encerra a captura. */
  silenceMs?: number;
  /** Nível de RMS que conta como fala. */
  speechRms?: number;
  /** Limite de duração da captura. */
  maxMs?: number;
  /** Aviso de que a captura parou sozinha. */
  onAutoStop?: () => void;
};

/** Captura em andamento. */
export type Capture = {
  /** Encerra a fala e envia `audio_end`. */
  stop: () => void;
  /** Fecha o microfone sem enviar `audio_end`. */
  abort: () => void;
};

/** Resultado de `startCapture`. */
export type StartCaptureResult = { ok: true; capture: Capture } | { ok: false; message: string };

/** Opções da pré-escuta da Wake Word. */
export type WakeCaptureOptions = {
  media?: MediaDevicesLike;
  sink: CaptureSink;
  context?: AudioContextLike;
  contextCtor?: new () => AudioContextLike;
};

/**
 * Nível RMS das amostras (0 a 1).
 *
 * A captura usa o nível para achar o fim da fala.
 */
function level(samples: Float32Array): number {
  let sum = 0;
  for (let index = 0; index < samples.length; index += 1) {
    const value = samples[index] ?? 0;
    sum += value * value;
  }
  return samples.length ? Math.sqrt(sum / samples.length) : 0;
}

/** Converte amostras float em PCM 16 bits mono. */
function toPcm16(samples: Float32Array): Int16Array {
  const pcm = new Int16Array(samples.length);
  for (let index = 0; index < samples.length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index] ?? 0));
    pcm[index] = Math.round(value * 32767);
  }
  return pcm;
}

/** Converte PCM 16 bits em base64 (sem `btoa` sobre bytes crus). */
function toBase64(pcm: Int16Array): string {
  let binary = "";
  const bytes = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength);
  for (let index = 0; index < bytes.length; index += 1) {
    binary += String.fromCharCode(bytes[index] ?? 0);
  }
  return btoa(binary);
}

/**
 * Reamostra por interpolação linear para a taxa da captura.
 *
 * O `AudioContext` entrega a taxa do aparelho (44,1 ou 48 kHz).
 */
export function resample(samples: Float32Array, from: number, to: number): Float32Array {
  if (from === to || samples.length === 0) return samples;
  const size = Math.max(1, Math.round((samples.length * to) / from));
  const out = new Float32Array(size);
  const step = (samples.length - 1) / Math.max(1, size - 1);
  for (let index = 0; index < size; index += 1) {
    const position = index * step;
    const left = Math.floor(position);
    const right = Math.min(samples.length - 1, left + 1);
    const weight = position - left;
    const a = samples[left] ?? 0;
    const b = samples[right] ?? 0;
    out[index] = a + (b - a) * weight;
  }
  return out;
}

type AudioOpenOptions = {
  media?: MediaDevicesLike;
  context?: AudioContextLike;
  contextCtor?: new () => AudioContextLike;
};

type OpenAudioResult =
  | {
      ok: true;
      stream: Awaited<ReturnType<MediaDevicesLike["getUserMedia"]>>;
      context: AudioContextLike;
    }
  | { ok: false; message: string };

/** Abre o microfone e cria o `AudioContext`; devolve erro claro se falhar. */
async function openAudio(options: AudioOpenOptions): Promise<OpenAudioResult> {
  const { media } = options;
  if (!media?.getUserMedia) {
    return { ok: false, message: micErrorMessage(undefined) };
  }

  let stream: Awaited<ReturnType<MediaDevicesLike["getUserMedia"]>>;
  try {
    stream = await media.getUserMedia({ audio: true });
  } catch (error) {
    return { ok: false, message: micErrorMessage(error as { name?: string }) };
  }

  const Ctor =
    options.contextCtor ??
    (typeof window === "undefined"
      ? undefined
      : ((window as unknown as { AudioContext?: new () => AudioContextLike }).AudioContext ??
        (window as unknown as { webkitAudioContext?: new () => AudioContextLike })
          .webkitAudioContext));

  let context: AudioContextLike;
  try {
    context = options.context ?? (Ctor ? new Ctor() : (undefined as never));
    if (!context) throw new Error("sem AudioContext");
  } catch {
    stream.getTracks().forEach((track) => track.stop());
    return {
      ok: false,
      message: "Este navegador não captura áudio. Use o campo de texto.",
    };
  }

  return { ok: true, stream, context };
}

/** Liga o microfone ao processador de áudio. */
function connectProcessor(
  context: AudioContextLike,
  stream: Awaited<ReturnType<MediaDevicesLike["getUserMedia"]>>,
  flush: (samples: Float32Array) => void,
): {
  source: { connect: (node: unknown) => void; disconnect?: () => void };
  processor: ScriptProcessorLike;
} | null {
  try {
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(4096, 1, 1);
    processor.onaudioprocess = (event) => {
      flush(event.inputBuffer.getChannelData(0));
    };
    source.connect(processor);
    processor.connect(context.destination);
    return { source, processor };
  } catch {
    stream.getTracks().forEach((track) => track.stop());
    void context.close?.();
    return null;
  }
}

/**
 * Abre o microfone e começa a enviar blocos.
 *
 * A captura para sozinha no silêncio depois da fala ou no limite de tempo.
 *
 * Devolve `{ ok: false, message }` quando o microfone não abre ou quando o
 * navegador não tem `AudioContext`. Nunca cria a captura sem permissão.
 */
export async function startCapture(options: CaptureOptions): Promise<StartCaptureResult> {
  const { sink } = options;
  const opened = await openAudio(options);
  if (!opened.ok) return opened;
  const { stream, context } = opened;

  const silenceMs = options.silenceMs ?? CAPTURE_SILENCE_MS;
  const speechRms = options.speechRms ?? CAPTURE_SPEECH_RMS;
  const maxMs = options.maxMs ?? CAPTURE_MAX_MS;
  let deadline: ReturnType<typeof setTimeout> | undefined;
  let pending: number[] = [];
  let seq = 0;
  let stopped = false;
  let lastVoiceAt: number | null = null;
  let source: { connect: (node: unknown) => void; disconnect?: () => void } | null = null;
  let processor: ScriptProcessorLike | null = null;

  const emit = () => {
    if (!pending.length) return;
    const pcm = toPcm16(Float32Array.from(pending));
    pending = [];
    sink({ type: "audio_chunk", seq, data: toBase64(pcm) });
    seq += 1;
  };

  const end = (notify: boolean) => {
    if (stopped) return;
    stopped = true;
    if (deadline !== undefined) clearTimeout(deadline);
    if (notify) {
      emit();
      sink({ type: "audio_end" });
    }
    processor?.disconnect();
    source?.disconnect?.();
    stream.getTracks().forEach((track) => track.stop());
    void context.close?.();
  };

  const flush = (samples: Float32Array) => {
    if (stopped || samples.length === 0) return;
    const resampled = resample(samples, context.sampleRate, CAPTURE_RATE);
    if (level(resampled) >= speechRms) lastVoiceAt = Date.now();
    for (let index = 0; index < resampled.length; index += 1) {
      pending.push(resampled[index] ?? 0);
    }
    while (pending.length >= CAPTURE_CHUNK_SAMPLES) {
      const bloco = pending.slice(0, CAPTURE_CHUNK_SAMPLES);
      pending = pending.slice(CAPTURE_CHUNK_SAMPLES);
      sink({
        type: "audio_chunk",
        seq,
        data: toBase64(toPcm16(Float32Array.from(bloco))),
      });
      seq += 1;
    }
    // O silêncio depois da fala fecha a fala e o servidor transcreve.
    if (lastVoiceAt !== null && Date.now() - lastVoiceAt >= silenceMs) {
      end(true);
      options.onAutoStop?.();
    }
  };

  const wired = connectProcessor(context, stream, flush);
  if (!wired) {
    return { ok: false, message: "Falha ao abrir o áudio do microfone." };
  }
  source = wired.source;
  processor = wired.processor;

  sink({
    type: "audio_start",
    sample_rate: CAPTURE_RATE,
    format: "pcm16",
  });

  // O prazo fecha a captura mesmo sem blocos de áudio (microfone mudo ou
  // desligado no meio da fala).
  deadline = setTimeout(() => {
    end(true);
    options.onAutoStop?.();
  }, maxMs);

  return {
    ok: true,
    capture: { stop: () => end(true), abort: () => end(false) },
  };
}

/**
 * Abre o microfone e envia blocos de amostras float para a Wake Word.
 *
 * O áudio só vai para a memória do servidor; nada fica em disco. A captura
 * termina quando `stop` ou `abort` é chamado.
 */
export async function startWakeCapture(options: WakeCaptureOptions): Promise<StartCaptureResult> {
  const { sink } = options;
  const opened = await openAudio(options);
  if (!opened.ok) return opened;
  const { stream, context } = opened;

  let pending: number[] = [];
  let stopped = false;
  let wired: ReturnType<typeof connectProcessor> = null;

  const end = () => {
    if (stopped) return;
    stopped = true;
    wired?.processor.disconnect();
    wired?.source?.disconnect?.();
    stream.getTracks().forEach((track) => track.stop());
    void context.close?.();
  };

  const flush = (samples: Float32Array) => {
    if (stopped || samples.length === 0) return;
    const resampled = resample(samples, context.sampleRate, CAPTURE_RATE);
    for (let index = 0; index < resampled.length; index += 1) {
      pending.push(resampled[index] ?? 0);
    }
    while (pending.length >= WAKE_CHUNK_SAMPLES) {
      const bloco = pending.slice(0, WAKE_CHUNK_SAMPLES);
      pending = pending.slice(WAKE_CHUNK_SAMPLES);
      sink({
        type: "audio",
        audio: Array.from(bloco, (value) => Math.round(value * 10000) / 10000),
      });
    }
  };

  wired = connectProcessor(context, stream, flush);
  if (!wired) {
    return { ok: false, message: "Falha ao abrir o áudio do microfone." };
  }

  return {
    ok: true,
    capture: { stop: end, abort: end },
  };
}
