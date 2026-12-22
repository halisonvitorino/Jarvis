import { describe, expect, it, vi } from "vitest";
import {
  VOICE_LANG,
  containsWakePhrase,
  createRecognition,
  createWakeRecognition,
  ensureMicrophoneAccess,
  isRecognitionSupported,
  isSpeechSupported,
  micErrorMessage,
  playSpeech,
  recognitionErrorMessage,
  speakText,
  stopSpeaking,
  transcriptFrom,
  type AudioWindowLike,
  type MediaDevicesLike,
  type RecognitionEventLike,
  type RecognitionLike,
  type UtteranceLike,
  type VoiceWindowLike,
} from "./voice";

function fakeRecognition(): RecognitionLike {
  return {
    lang: "",
    continuous: true,
    interimResults: false,
    start: vi.fn(),
    stop: vi.fn(),
    abort: vi.fn(),
    onresult: null,
    onerror: null,
    onend: null,
  };
}

/** Construtor falso no formato que o navegador expõe (`new Recognition()`). */
function recognitionCtor(instance: RecognitionLike): new () => RecognitionLike {
  return class {
    lang = instance.lang;
    continuous = instance.continuous;
    interimResults = instance.interimResults;
    onresult = instance.onresult;
    onerror = instance.onerror;
    onend = instance.onend;
    start = instance.start;
    stop = instance.stop;
    abort = instance.abort;
  };
}

describe("createRecognition", () => {
  it("devolve null quando o navegador não tem a API", () => {
    expect(createRecognition({})).toBeNull();
    expect(createRecognition(undefined)).toBeNull();
    expect(isRecognitionSupported({})).toBe(false);
  });

  it("configura o reconhecedor para português e fala curta", () => {
    const instance = fakeRecognition();
    const win: VoiceWindowLike = { SpeechRecognition: recognitionCtor(instance) };

    const created = createRecognition(win);

    expect(created).not.toBeNull();
    expect(created).not.toBe(instance);
    expect(created?.lang).toBe(VOICE_LANG);
    expect(created?.continuous).toBe(false);
    expect(created?.interimResults).toBe(true);
  });

  it("aceita o prefixo webkit", () => {
    const instance = fakeRecognition();
    const win: VoiceWindowLike = { webkitSpeechRecognition: recognitionCtor(instance) };

    expect(createRecognition(win)).not.toBeNull();
  });
});

describe("createWakeRecognition", () => {
  it("devolve null quando o navegador não tem a API", () => {
    expect(createWakeRecognition({})).toBeNull();
    expect(createWakeRecognition(undefined)).toBeNull();
  });

  it("configura o reconhecedor contínuo para a Wake Word", () => {
    const instance = fakeRecognition();
    const win: VoiceWindowLike = { webkitSpeechRecognition: recognitionCtor(instance) };

    const created = createWakeRecognition(win);

    expect(created).not.toBeNull();
    expect(created?.lang).toBe(VOICE_LANG);
    expect(created?.continuous).toBe(true);
    expect(created?.interimResults).toBe(true);
  });
});

describe("containsWakePhrase", () => {
  it("aceita a palavra com acento, maiúsculas e pontuação", () => {
    expect(containsWakePhrase("Jarvis", "jarvis")).toBe(true);
    expect(containsWakePhrase("ei, Járvis!", "jarvis")).toBe(true);
    expect(containsWakePhrase("JARVIS, que horas são", "jarvis")).toBe(true);
  });

  it("exige a palavra inteira", () => {
    expect(containsWakePhrase("jardins", "jarvis")).toBe(false);
    expect(containsWakePhrase("", "jarvis")).toBe(false);
    expect(containsWakePhrase("jarvis", "")).toBe(false);
  });
});

describe("transcriptFrom", () => {
  it("prefere o trecho final e junta os resultados novos", () => {
    const event: RecognitionEventLike = {
      resultIndex: 0,
      results: [
        { isFinal: true, 0: { transcript: "bom dia" } },
        { isFinal: true, 0: { transcript: " jarvis" } },
      ],
    };

    expect(transcriptFrom(event)).toBe("bom dia jarvis");
  });

  it("usa o parcial enquanto a pessoa fala", () => {
    const event: RecognitionEventLike = {
      resultIndex: 0,
      results: [{ isFinal: false, 0: { transcript: "  abrir o painel " } }],
    };

    expect(transcriptFrom(event)).toBe("abrir o painel");
  });

  it("ignora resultados anteriores ao resultIndex", () => {
    const event: RecognitionEventLike = {
      resultIndex: 1,
      results: [
        { isFinal: true, 0: { transcript: "antigo" } },
        { isFinal: true, 0: { transcript: "novo" } },
      ],
    };

    expect(transcriptFrom(event)).toBe("novo");
  });
});

describe("speakText", () => {
  it("devolve false sem suporte ou sem texto", () => {
    expect(speakText({}, "olá")).toBe(false);
    expect(isSpeechSupported({})).toBe(false);
    class Utterance implements UtteranceLike {
      lang = "";
      rate = 1;
      pitch = 1;
      constructor(public text: string) {}
    }

    expect(
      speakText(
        {
          speechSynthesis: { speak: vi.fn(), cancel: vi.fn() },
          SpeechSynthesisUtterance: Utterance,
        },
        "   ",
      ),
    ).toBe(false);
  });

  it("cancela a fala anterior e envia a nova em português", () => {
    const speak = vi.fn();
    const cancel = vi.fn();
    let created: UtteranceLike | undefined;

    class Utterance implements UtteranceLike {
      lang = "";
      rate = 1;
      pitch = 1;
      constructor(public text: string) {
        created = this;
      }
    }

    const win: VoiceWindowLike = {
      speechSynthesis: { speak, cancel },
      SpeechSynthesisUtterance: Utterance,
    };

    expect(speakText(win, " Sistemas operacionais ", { pitch: 0.7 })).toBe(true);
    expect(cancel).toHaveBeenCalledTimes(1);
    expect(speak).toHaveBeenCalledTimes(1);
    expect(created?.lang).toBe(VOICE_LANG);
    expect(created?.pitch).toBe(0.7);
    expect(speak.mock.calls[0]?.[0]).toBe(created);
    expect((created as unknown as { text: string }).text).toBe("Sistemas operacionais");
  });
});

describe("ensureMicrophoneAccess", () => {
  it("devolve ok e fecha as faixas quando o navegador entrega o microfone", async () => {
    const stop = vi.fn();
    const media: MediaDevicesLike = {
      getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop }, { stop }] }),
    };

    await expect(ensureMicrophoneAccess(media)).resolves.toEqual({ ok: true });
    expect(media.getUserMedia).toHaveBeenCalledWith({ audio: true });
    expect(stop).toHaveBeenCalledTimes(2);
  });

  it("explica o motivo quando a permissão está bloqueada", async () => {
    const media: MediaDevicesLike = {
      getUserMedia: vi.fn().mockRejectedValue({ name: "NotAllowedError" }),
    };

    const result = await ensureMicrophoneAccess(media);

    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.message).toContain("bloqueou o microfone");
  });

  it("desiste quando o navegador não responde ao pedido", async () => {
    const media: MediaDevicesLike = {
      getUserMedia: vi.fn().mockReturnValue(new Promise(() => {})),
    };

    const result = await ensureMicrophoneAccess(media, 20);

    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.message).toContain("não respondeu ao pedido");
  });

  it("avisa quando o navegador não tem a API de microfone", async () => {
    const result = await ensureMicrophoneAccess(undefined);

    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.message).toContain("não entrega o microfone");
  });
});

describe("micErrorMessage", () => {
  it("traduz os erros conhecidos do getUserMedia", () => {
    expect(micErrorMessage({ name: "NotAllowedError" })).toContain("bloqueou o microfone");
    expect(micErrorMessage({ name: "NotFoundError" })).toContain("Nenhum microfone");
    expect(micErrorMessage({ name: "NotReadableError" })).toContain("em uso por outro programa");
    expect(micErrorMessage({ name: "ErroDesconhecido" })).toContain("Verifique o aparelho");
    expect(micErrorMessage(undefined)).toContain("Verifique o aparelho");
  });
});

describe("recognitionErrorMessage", () => {
  it("traduz os erros do reconhecimento", () => {
    expect(recognitionErrorMessage("not-allowed")).toContain("bloqueou o microfone");
    expect(recognitionErrorMessage("no-speech")).toContain("Não ouvi nenhuma fala");
    expect(recognitionErrorMessage("audio-capture")).toContain("Nenhum microfone");
    expect(recognitionErrorMessage("network")).toContain("precisa de rede");
    expect(recognitionErrorMessage("service-not-allowed")).toContain("serviço de fala");
  });

  it("não mostra aviso quando a pessoa para o reconhecimento", () => {
    expect(recognitionErrorMessage("aborted")).toBe("");
  });
});

describe("stopSpeaking", () => {
  it("cancela a fala sem exigir suporte", () => {
    const cancel = vi.fn();
    stopSpeaking({ speechSynthesis: { speak: vi.fn(), cancel } });
    stopSpeaking(undefined);

    expect(cancel).toHaveBeenCalledTimes(1);
  });
});

describe("playSpeech", () => {
  it("chama onEnded quando play() rejeita", async () => {
    const onPlay = vi.fn();
    const onEnded = vi.fn();

    class BlockedAudio {
      onplay: (() => void) | null = null;
      onended: (() => void) | null = null;
      constructor(public src: string) {}
      play() {
        return Promise.reject(new Error("NotAllowedError"));
      }
      pause() {}
    }

    const win: AudioWindowLike = { Audio: BlockedAudio };

    expect(playSpeech(win, "blob:voz", { onPlay, onEnded })).toBe(true);
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(onPlay).not.toHaveBeenCalled();
    expect(onEnded).toHaveBeenCalledTimes(1);
  });
});
