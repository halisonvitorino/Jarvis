/**
 * Captura real do microfone para o backend (D-004).
 *
 * Usa `getUserMedia` e `AudioContext`, sem `SpeechRecognition`. O áudio é
 * convertido para PCM 16 bits mono em 16 kHz e enviado em blocos de 250 ms.
 *
 * O áudio não fica em disco e as faixas são liberadas no fim da captura.
 */

import { micErrorMessage, type MediaDevicesLike } from "./voice";

/** Taxa de amostragem enviada ao backend. */
export const CAPTURE_RATE = 16000;
/** Duração de cada bloco enviado, em milissegundos. */
export const CAPTURE_CHUNK_MS = 250;
/** Quantidade de amostras por bloco. */
export const CAPTURE_CHUNK_SAMPLES = (CAPTURE_RATE * CAPTURE_CHUNK_MS) / 1000;

/** Mensagem enviada ao WebSocket durante a captura. */
export type CaptureMessage = Record<string, unknown>;
/** Destino das mensagens de captura (o WebSocket do chat). */
export type CaptureSink = (message: CaptureMessage) => void;

/** Nó de áudio que entrega as amostras do microfone. */
export type ScriptProcessorLike = {
  onaudioprocess:
    | ((event: {
        inputBuffer: { getChannelData: (channel: number) => Float32Array };
      }) => void)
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
  createScriptProcessor: (
    size: number,
    input: number,
    output: number,
  ) => ScriptProcessorLike;
  close?: () => Promise<void>;
};

/** Opções da captura. Os dublês dos testes passam o contexto pronto. */
export type CaptureOptions = {
  media?: MediaDevicesLike;
  sink: CaptureSink;
  context?: AudioContextLike;
  contextCtor?: new () => AudioContextLike;
  chunkSamples?: number;
};

/** Captura em andamento. */
export type Capture = { stop: () => void; flush: (samples: Float32Array) => void };

/** Resultado de `startCapture`. */
export type StartCaptureResult =
  | { ok: true; capture: Capture }
  | { ok: false; message: string };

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
export function resample(
  samples: Float32Array,
  from: number,
  to: number,
): Float32Array {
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

/**
 * Abre o microfone e começa a enviar blocos.
 *
 * Devolve `{ ok: false, message }` quando o microfone não abre ou quando o
 * navegador não tem `AudioContext`. Nunca cria a captura sem permissão.
 */
export async function startCapture(
  options: CaptureOptions,
): Promise<StartCaptureResult> {
  const { media, sink } = options;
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
      : ((window as unknown as { AudioContext?: new () => AudioContextLike })
          .AudioContext ??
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

  const chunkSamples = options.chunkSamples ?? CAPTURE_CHUNK_SAMPLES;
  let pending: number[] = [];
  let seq = 0;
  let stopped = false;
  let source: { connect: (node: unknown) => void; disconnect?: () => void } | null =
    null;
  let processor: ScriptProcessorLike | null = null;

  const emit = () => {
    if (!pending.length) return;
    const pcm = toPcm16(Float32Array.from(pending));
    pending = [];
    sink({ type: "audio_chunk", seq, data: toBase64(pcm) });
    seq += 1;
  };

  const flush = (samples: Float32Array) => {
    if (stopped || samples.length === 0) return;
    const resampled = resample(samples, context.sampleRate, CAPTURE_RATE);
    for (let index = 0; index < resampled.length; index += 1) {
      pending.push(resampled[index] ?? 0);
    }
    while (pending.length >= chunkSamples) {
      const bloco = pending.slice(0, chunkSamples);
      pending = pending.slice(chunkSamples);
      sink({
        type: "audio_chunk",
        seq,
        data: toBase64(toPcm16(Float32Array.from(bloco))),
      });
      seq += 1;
    }
  };

  try {
    source = context.createMediaStreamSource(stream);
    processor = context.createScriptProcessor(4096, 1, 1);
    processor.onaudioprocess = (event) => {
      flush(event.inputBuffer.getChannelData(0));
    };
    source.connect(processor);
    processor.connect(context.destination);
  } catch {
    stream.getTracks().forEach((track) => track.stop());
    void context.close?.();
    return { ok: false, message: "Falha ao abrir o áudio do microfone." };
  }

  sink({
    type: "audio_start",
    sample_rate: CAPTURE_RATE,
    format: "pcm16",
  });

  const stop = () => {
    if (stopped) return;
    stopped = true;
    emit();
    sink({ type: "audio_end" });
    processor?.disconnect();
    source?.disconnect?.();
    stream.getTracks().forEach((track) => track.stop());
    void context.close?.();
  };

  return { ok: true, capture: { stop, flush } };
}
