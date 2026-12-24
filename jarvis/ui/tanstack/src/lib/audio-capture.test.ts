import { describe, expect, it, vi } from "vitest";
import {
  CAPTURE_CHUNK_SAMPLES,
  CAPTURE_RATE,
  CAPTURE_SILENCE_MS,
  WAKE_CHUNK_SAMPLES,
  resample,
  startCapture,
  startWakeCapture,
  type AudioContextLike,
  type CaptureMessage,
  type ScriptProcessorLike,
} from "./audio-capture";
import type { MediaDevicesLike } from "./voice";

type Fonte = { connect: (node: unknown) => void; disconnect: () => void };

class ContextoFalso implements AudioContextLike {
  sampleRate = CAPTURE_RATE;
  destination = {};
  processadores: ScriptProcessorLike[] = [];
  fechado = 0;

  createMediaStreamSource(): Fonte {
    return { connect: vi.fn(), disconnect: vi.fn() };
  }

  createScriptProcessor(): ScriptProcessorLike {
    const processador: ScriptProcessorLike = {
      onaudioprocess: null,
      connect: vi.fn(),
      disconnect: vi.fn(),
    };
    this.processadores.push(processador);
    return processador;
  }

  async close(): Promise<void> {
    this.fechado += 1;
  }

  /** Entrega amostras como o navegador entrega. */
  entregar(samples: number[]): void {
    const processador = this.processadores[0];
    processador?.onaudioprocess?.({
      inputBuffer: { getChannelData: () => Float32Array.from(samples) },
    });
  }
}

function microfone(parar = vi.fn()): MediaDevicesLike {
  return {
    getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: parar }] }),
  };
}

const bloco = (valor: number): number[] =>
  Array.from({ length: CAPTURE_CHUNK_SAMPLES }, () => valor);

describe("resample", () => {
  it("reduz 48 kHz para 16 kHz pelo terço do tamanho", () => {
    const entrada = Float32Array.from([0, 0.5, 1, 0.5, 0, -0.5, -1, -0.5, 0]);

    const saida = resample(entrada, 48000, 16000);

    expect(saida.length).toBe(3);
    expect(Math.abs(saida[0] ?? 0)).toBeLessThan(0.01);
  });

  it("mantém a entrada quando as taxas são iguais", () => {
    const entrada = Float32Array.from([0.1, 0.2]);

    expect(resample(entrada, 16000, 16000)).toBe(entrada);
  });
});

describe("startCapture", () => {
  it("envia audio_start, blocos em ordem e audio_end", async () => {
    const mensagens: CaptureMessage[] = [];
    const contexto = new ContextoFalso();
    const parar = vi.fn();
    const resultado = await startCapture({
      media: microfone(parar),
      sink: (mensagem) => mensagens.push(mensagem),
      context: contexto,
    });

    expect(resultado.ok).toBe(true);
    if (!resultado.ok) return;

    for (let indice = 0; indice < 4; indice += 1) {
      contexto.entregar(bloco(0.5));
    }
    resultado.capture.stop();

    expect(mensagens[0]).toMatchObject({
      type: "audio_start",
      sample_rate: CAPTURE_RATE,
      format: "pcm16",
    });
    const blocos = mensagens.filter((m) => m["type"] === "audio_chunk");
    expect(blocos.map((m) => m["seq"])).toEqual([0, 1, 2, 3]);
    expect(mensagens[mensagens.length - 1]).toEqual({ type: "audio_end" });
    expect(parar).toHaveBeenCalledTimes(1);
    expect(contexto.fechado).toBe(1);
  });

  it("encerra a captura depois da fala e do silêncio", async () => {
    const mensagens: CaptureMessage[] = [];
    const contexto = new ContextoFalso();
    const parar = vi.fn();
    const aviso = vi.fn();
    const resultado = await startCapture({
      media: microfone(parar),
      sink: (mensagem) => mensagens.push(mensagem),
      context: contexto,
      silenceMs: 0,
      onAutoStop: aviso,
    });

    expect(resultado.ok).toBe(true);
    if (!resultado.ok) return;

    contexto.entregar(bloco(0.5));
    contexto.entregar(bloco(0));

    expect(mensagens[mensagens.length - 1]).toEqual({ type: "audio_end" });
    expect(aviso).toHaveBeenCalledTimes(1);
    expect(parar).toHaveBeenCalledTimes(1);
    expect(contexto.fechado).toBe(1);
  });

  it("usa 800 ms de silêncio por padrão", async () => {
    expect(CAPTURE_SILENCE_MS).toBe(800);
    const aviso = vi.fn();
    const contexto = new ContextoFalso();
    const agora = vi.spyOn(Date, "now");
    agora.mockReturnValue(1000);
    const resultado = await startCapture({
      media: microfone(),
      sink: vi.fn(),
      context: contexto,
      onAutoStop: aviso,
    });

    expect(resultado.ok).toBe(true);
    if (!resultado.ok) return;

    contexto.entregar(bloco(0.5));
    agora.mockReturnValue(1799);
    contexto.entregar(bloco(0));
    expect(aviso).not.toHaveBeenCalled();

    agora.mockReturnValue(1800);
    contexto.entregar(bloco(0));
    expect(aviso).toHaveBeenCalledTimes(1);
    agora.mockRestore();
  });

  it("não encerra a captura quando o silêncio vem antes da fala", async () => {
    const contexto = new ContextoFalso();
    const aviso = vi.fn();
    const resultado = await startCapture({
      media: microfone(),
      sink: vi.fn(),
      context: contexto,
      silenceMs: 0,
      onAutoStop: aviso,
    });

    expect(resultado.ok).toBe(true);
    if (!resultado.ok) return;

    contexto.entregar(bloco(0));

    expect(aviso).not.toHaveBeenCalled();
    resultado.capture.stop();
  });

  it("o limite de tempo encerra a captura sem blocos de áudio", async () => {
    vi.useFakeTimers();
    try {
      const mensagens: CaptureMessage[] = [];
      const contexto = new ContextoFalso();
      const aviso = vi.fn();
      const resultado = await startCapture({
        media: microfone(),
        sink: (mensagem) => mensagens.push(mensagem),
        context: contexto,
        maxMs: 1000,
        onAutoStop: aviso,
      });

      expect(resultado.ok).toBe(true);
      if (!resultado.ok) return;

      vi.advanceTimersByTime(1000);

      expect(mensagens[mensagens.length - 1]).toEqual({ type: "audio_end" });
      expect(aviso).toHaveBeenCalledTimes(1);
      expect(contexto.fechado).toBe(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("abort não envia audio_end", async () => {
    const mensagens: CaptureMessage[] = [];
    const contexto = new ContextoFalso();
    const parar = vi.fn();
    const resultado = await startCapture({
      media: microfone(parar),
      sink: (mensagem) => mensagens.push(mensagem),
      context: contexto,
    });

    expect(resultado.ok).toBe(true);
    if (!resultado.ok) return;

    resultado.capture.abort();

    expect(mensagens).toEqual([
      { type: "audio_start", sample_rate: CAPTURE_RATE, format: "pcm16" },
    ]);
    expect(parar).toHaveBeenCalledTimes(1);
    expect(contexto.fechado).toBe(1);
  });

  it("permissão negada não cria a captura", async () => {
    const sink = vi.fn();
    const media: MediaDevicesLike = {
      getUserMedia: vi.fn().mockRejectedValue({ name: "NotAllowedError" }),
    };

    const resultado = await startCapture({ media, sink });

    expect(resultado.ok).toBe(false);
    if (resultado.ok) return;
    expect(resultado.message).toContain("bloqueou o microfone");
    expect(sink).not.toHaveBeenCalled();
  });

  it("pré-escuta envia blocos de amostras para a Wake Word", async () => {
    const mensagens: CaptureMessage[] = [];
    const contexto = new ContextoFalso();
    const parar = vi.fn();
    const resultado = await startWakeCapture({
      media: microfone(parar),
      sink: (mensagem) => mensagens.push(mensagem),
      context: contexto,
    });

    expect(resultado.ok).toBe(true);
    if (!resultado.ok) return;

    contexto.entregar(Array.from({ length: WAKE_CHUNK_SAMPLES + 100 }, () => 0.25));

    expect(mensagens.length).toBe(1);
    expect(mensagens[0]?.["type"]).toBe("audio");
    const audio = mensagens[0]?.["audio"];
    expect(Array.isArray(audio)).toBe(true);
    expect((audio as number[]).length).toBe(WAKE_CHUNK_SAMPLES);
    expect((audio as number[])[0]).toBe(0.25);

    resultado.capture.stop();
    expect(parar).toHaveBeenCalledTimes(1);
    expect(contexto.fechado).toBe(1);
  });

  it("sem AudioContext libera as faixas e avisa", async () => {
    const parar = vi.fn();

    const resultado = await startCapture({
      media: microfone(parar),
      sink: vi.fn(),
    });

    // Em jsdom o construtor global não existe: a captura não abre.
    expect(resultado.ok).toBe(false);
    if (!resultado.ok) expect(resultado.message).toContain("captura áudio");
    expect(parar).toHaveBeenCalledTimes(1);
  });
});
