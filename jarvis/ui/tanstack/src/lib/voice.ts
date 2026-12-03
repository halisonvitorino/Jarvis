/**
 * Voz do navegador: fala (TTS) e reconhecimento (STT).
 *
 * Usa apenas APIs nativas do browser (`speechSynthesis` e `SpeechRecognition`),
 * sem modelo nem dependência nova. Ambas são opcionais: numa máquina sem suporte
 * as funções devolvem `false`/`null` e a conversa continua funcionando por texto.
 */

/** Idioma usado na fala e no reconhecimento. */
export const VOICE_LANG = "pt-BR";

/** Resultado individual de reconhecimento (subconjunto da API nativa). */
export type RecognitionResultLike = {
  isFinal: boolean;
  readonly 0: { transcript: string };
};

/** Evento `result` do reconhecimento (subconjunto da API nativa). */
export type RecognitionEventLike = {
  resultIndex: number;
  readonly results: ArrayLike<RecognitionResultLike>;
};

/** Instância de reconhecimento de fala. */
export type RecognitionLike = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((event: RecognitionEventLike) => void) | null;
  onerror: ((event: unknown) => void) | null;
  onend: (() => void) | null;
};

/** Fala pronta para ser sintetizada. */
export type UtteranceLike = {
  lang: string;
  rate: number;
  pitch: number;
};

/** Janela do browser com as APIs de voz (injetável nos testes). */
export type VoiceWindowLike = {
  SpeechRecognition?: new () => RecognitionLike;
  webkitSpeechRecognition?: new () => RecognitionLike;
  speechSynthesis?: {
    speak: (utterance: UtteranceLike) => void;
    cancel: () => void;
  };
  SpeechSynthesisUtterance?: new (text: string) => UtteranceLike;
};

type RecognitionCtor = new () => RecognitionLike;

function recognitionCtor(win: VoiceWindowLike | undefined): RecognitionCtor | null {
  if (!win) return null;
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

/** O navegador consegue transcrever fala? */
export function isRecognitionSupported(win: VoiceWindowLike | undefined): boolean {
  return recognitionCtor(win) !== null;
}

/** O navegador consegue falar em voz alta? */
export function isSpeechSupported(win: VoiceWindowLike | undefined): boolean {
  return Boolean(win?.speechSynthesis && win?.SpeechSynthesisUtterance);
}

/**
 * Cria um reconhecedor já configurado para uma fala curta em português.
 *
 * Devolve `null` quando o navegador não suporta a API.
 */
export function createRecognition(
  win: VoiceWindowLike | undefined,
): RecognitionLike | null {
  const Ctor = recognitionCtor(win);
  if (!Ctor) return null;
  const recognition = new Ctor();
  recognition.lang = VOICE_LANG;
  recognition.continuous = false;
  recognition.interimResults = true;
  return recognition;
}

/**
 * Texto do evento `result`: junta os trechos finais e, se ainda não houver
 * nenhum, usa o parcial (para mostrar enquanto a pessoa fala).
 */
export function transcriptFrom(event: RecognitionEventLike): string {
  let final = "";
  let interim = "";
  for (let i = event.resultIndex; i < event.results.length; i += 1) {
    const result = event.results[i];
    if (!result) continue;
    const text = result[0]?.transcript ?? "";
    if (result.isFinal) final += text;
    else interim += text;
  }
  return (final || interim).trim();
}

/**
 * Fala o texto no navegador. Devolve `false` quando não há suporte ou o texto
 * está vazio. A fala anterior é cancelada para não sobrepor respostas.
 */
export function speakText(
  win: VoiceWindowLike | undefined,
  text: string,
  options: { pitch?: number; rate?: number } = {},
): boolean {
  const content = text.trim();
  const synthesis = win?.speechSynthesis;
  const Utterance = win?.SpeechSynthesisUtterance;
  if (!content || !synthesis || !Utterance) return false;

  const utterance = new Utterance(content);
  utterance.lang = VOICE_LANG;
  utterance.rate = options.rate ?? 1;
  utterance.pitch = options.pitch ?? 1;
  synthesis.cancel();
  synthesis.speak(utterance);
  return true;
}

/** Interrompe qualquer fala em andamento. */
export function stopSpeaking(win: VoiceWindowLike | undefined): void {
  win?.speechSynthesis?.cancel();
}
