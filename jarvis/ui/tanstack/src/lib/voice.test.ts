import { describe, expect, it, vi } from "vitest";
import {
  VOICE_LANG,
  createRecognition,
  isRecognitionSupported,
  isSpeechSupported,
  speakText,
  stopSpeaking,
  transcriptFrom,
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

describe("stopSpeaking", () => {
  it("cancela a fala sem exigir suporte", () => {
    const cancel = vi.fn();
    stopSpeaking({ speechSynthesis: { speak: vi.fn(), cancel } });
    stopSpeaking(undefined);

    expect(cancel).toHaveBeenCalledTimes(1);
  });
});
