/**
 * Voz do navegador: fala (TTS) e reconhecimento (STT).
 *
 * Usa apenas APIs nativas do browser (`speechSynthesis` e `SpeechRecognition`),
 * sem modelo nem dependência nova. Ambas são opcionais: numa máquina sem suporte
 * as funções devolvem `false`/`null` e a conversa continua funcionando por texto.
 */

/** Idioma usado na fala e no reconhecimento. */
export const VOICE_LANG = "pt-BR";

/** Microfone entregue pelo navegador, reduzido ao que a interface usa. */
export type MediaStreamLike = { getTracks: () => Array<{ stop: () => void }> };

/** Parte de `navigator.mediaDevices` usada pela interface. */
export type MediaDevicesLike = {
  getUserMedia: (constraints: { audio: boolean }) => Promise<MediaStreamLike>;
};

/** Resultado do pedido de acesso ao microfone. */
export type MicAccess = { ok: true } | { ok: false; message: string };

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
  onerror: ((event: { error?: string }) => void) | null;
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
 * Mensagem para o erro do `getUserMedia`, em português.
 *
 * O motivo vem do campo `name` do erro do navegador.
 */
export function micErrorMessage(error: { name?: string } | undefined): string {
  switch (error?.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "O navegador bloqueou o microfone. Permita o microfone no cadeado do endereço e tente de novo.";
    case "NotFoundError":
    case "DevicesNotFoundError":
      return "Nenhum microfone encontrado. Conecte um microfone e tente de novo.";
    case "NotReadableError":
    case "TrackStartError":
      return "O microfone está em uso por outro programa. Feche o outro programa e tente de novo.";
    case "TimeoutError":
      return "O navegador não respondeu ao pedido de microfone. Verifique a permissão no cadeado do endereço e tente de novo.";
    default:
      return "Não foi possível abrir o microfone. Verifique o aparelho e tente de novo.";
  }
}

/**
 * Mensagem para o erro do reconhecimento de fala, em português.
 *
 * Devolve texto vazio quando a pessoa parou o reconhecimento.
 */
export function recognitionErrorMessage(code: string | undefined): string {
  switch (code) {
    case "not-allowed":
      return "O navegador bloqueou o microfone. Permita o microfone no cadeado do endereço e tente de novo.";
    case "service-not-allowed":
      return "O serviço de fala do navegador não está disponível. Verifique a conexão e tente de novo.";
    case "no-speech":
      return "Não ouvi nenhuma fala. Tente de novo.";
    case "audio-capture":
      return "Nenhum microfone encontrado. Conecte um microfone e tente de novo.";
    case "network":
      return "O reconhecimento de fala precisa de rede. Verifique a conexão e tente de novo.";
    case "aborted":
      return "";
    default:
      return "O reconhecimento de fala falhou. Tente de novo.";
  }
}

/**
 * Pede o microfone ao navegador antes do reconhecimento.
 *
 * O pedido mostra o aviso de permissão uma vez. Depois que a pessoa permite,
 * o navegador guarda a escolha para o endereço. O fluxo de áudio é fechado no
 * fim, porque o reconhecimento de fala abre o próprio fluxo.
 */
export async function ensureMicrophoneAccess(
  media: MediaDevicesLike | undefined,
  timeoutMs = 8000,
): Promise<MicAccess> {
  if (!media?.getUserMedia) {
    return { ok: false, message: "Este navegador não entrega o microfone. Use o campo de texto." };
  }
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject({ name: "TimeoutError" }), timeoutMs);
    });
    const stream = await Promise.race([media.getUserMedia({ audio: true }), timeout]);
    stream.getTracks().forEach((track) => track.stop());
    return { ok: true };
  } catch (error) {
    return { ok: false, message: micErrorMessage(error as { name?: string }) };
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

/**
 * Cria um reconhecedor já configurado para uma fala curta em português.
 *
 * Devolve `null` quando o navegador não suporta a API.
 */
export function createRecognition(
  win: VoiceWindowLike | undefined,
  continuous = false,
): RecognitionLike | null {
  const Ctor = recognitionCtor(win);
  if (!Ctor) return null;
  const recognition = new Ctor();
  recognition.lang = VOICE_LANG;
  recognition.continuous = continuous;
  recognition.interimResults = true;
  return recognition;
}

/** Reconhecedor contínuo para a Wake Word no navegador (ou `null` sem API). */
export function createWakeRecognition(win: VoiceWindowLike | undefined): RecognitionLike | null {
  return createRecognition(win, true);
}

/** Texto em minúsculas, sem acentos e sem pontuação, para comparar falas. */
export function normalizeSpeech(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

/** O texto reconhecido contém a palavra de ativação como palavra inteira? */
export function containsWakePhrase(text: string, phrase: string): boolean {
  const said = normalizeSpeech(text);
  const target = normalizeSpeech(phrase);
  if (!said || !target) return false;
  return ` ${said} `.includes(` ${target} `);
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

/** Símbolos que a voz do navegador lê como palavras ("barra", "asterisco"). */
const SPEECH_SYMBOLS = /[^\p{L}\p{N}\s.,?!:;'"()%\-]/gu;

/**
 * Remove a formatação Markdown e os símbolos antes da fala.
 *
 * O navegador fala o nome de alguns símbolos. Por exemplo, ele fala "barra"
 * para `/` e "asterisco" para `*`. Esta função devolve só o texto falado.
 */
export function speakableText(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, "Veja o código na tela.")
    .replace(/<\/?[a-zA-Z][^>]*>/g, " ")
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^#{1,6}\s*/gm, "")
    .replace(/^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/gm, " ")
    .replace(/\s*\|\s*/g, " ")
    .replace(/^\s*([-*_])(?:\s*\1){2,}\s*$/gm, " ")
    .replace(/^\s*>\s?/gm, "")
    .replace(/^\s*(?:[-*+•]|\d+[.)])\s+/gm, "")
    .replace(/\s*(?:-{1,2}>|={1,2}>|[←↑→↓↔])\s*/g, " ")
    .replace(/[*_~]+/g, " ")
    .replace(SPEECH_SYMBOLS, " ")
    .replace(/(?:\.\s*){2,}/g, ". ")
    .replace(/\s+/g, " ")
    .trim();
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
  const content = speakableText(text);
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

/** Elemento de áudio do navegador reduzido ao que a interface usa. */
export type AudioLike = {
  src: string;
  play: () => Promise<void> | void;
  pause: () => void;
  onplay: (() => void) | null;
  onended: (() => void) | null;
  onerror?: (() => void) | null;
};

/** Janela com o construtor `Audio` (injetável nos testes). */
export type AudioWindowLike = VoiceWindowLike & {
  Audio?: new (src: string) => AudioLike;
};

/** Eventos de reprodução usados para o estado da esfera. */
export type SpeechHandlers = { onPlay?: () => void; onEnded?: () => void };

let currentAudio: AudioLike | null = null;
let currentDiscard: (() => void) | null = null;

/** Item da fila de fala em streaming (uma frase do servidor). */
export type QueuedSpeech = {
  url: string;
  turnId?: string;
  onPlay?: () => void;
  onEnded?: () => void;
  /** Chamado quando o item é descartado sem tocar (fila limpa). */
  onDiscard?: () => void;
};

let queuedSpeech: QueuedSpeech[] = [];
let playingQueuedSpeech = false;

/** Há fala enfileirada ou tocando na fila de streaming? */
export function hasPendingSpeech(): boolean {
  return playingQueuedSpeech || queuedSpeech.length > 0;
}

/**
 * Enfileira um WAV para tocar em ordem (TTS por frases em streaming).
 *
 * Devolve `false` quando o navegador não tem o construtor `Audio` ou a URL
 * está vazia. A fila toca um item por vez; `onended` puxa o próximo.
 */
export function enqueueSpeech(win: AudioWindowLike | undefined, item: QueuedSpeech): boolean {
  if (!win?.Audio || !item.url) return false;
  queuedSpeech.push(item);
  if (!playingQueuedSpeech) playNextQueued(win);
  return true;
}

function playNextQueued(win: AudioWindowLike | undefined): void {
  const AudioCtor = win?.Audio;
  const item = queuedSpeech.shift();
  if (!AudioCtor || !item) {
    playingQueuedSpeech = false;
    return;
  }
  playingQueuedSpeech = true;
  const audio = new AudioCtor(item.url);
  currentAudio = audio;
  currentDiscard = item.onDiscard ?? null;
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    if (currentAudio === audio) currentAudio = null;
    currentDiscard = null;
    if (queuedSpeech.length === 0) {
      playingQueuedSpeech = false;
      item.onEnded?.();
      return;
    }
    item.onEnded?.();
    playNextQueued(win);
  };
  audio.onplay = () => item.onPlay?.();
  audio.onended = () => finish();
  audio.onerror = () => finish();
  const started = audio.play();
  if (started && typeof started.then === "function") {
    started.catch(() => {
      // Falha ao tocar: pula para a próxima frase em vez de travar a fila.
      finish();
    });
  }
}

/**
 * Toca o WAV recebido do servidor com um `HTMLAudioElement`.
 *
 * Devolve `false` quando o navegador não tem o construtor `Audio` ou a URL
 * está vazia. A fala anterior (e a fila inteira) é interrompida antes da nova.
 */
export function playSpeech(
  win: AudioWindowLike | undefined,
  url: string,
  handlers: SpeechHandlers = {},
): boolean {
  const AudioCtor = win?.Audio;
  if (!AudioCtor || !url) return false;

  stopSpeaking(win);
  const audio = new AudioCtor(url);
  currentAudio = audio;
  currentDiscard = null;
  audio.onplay = () => handlers.onPlay?.();
  audio.onended = () => {
    if (currentAudio === audio) currentAudio = null;
    handlers.onEnded?.();
  };
  const started = audio.play();
  if (started && typeof started.then === "function") {
    started.catch(() => {
      // Sem permissão de áudio ou falha de reprodução: encerra como se a fala
      // tivesse terminado, para o fluxo seguinte (ex.: abrir o microfone) seguir.
      if (currentAudio === audio) currentAudio = null;
      handlers.onEnded?.();
    });
  }
  return true;
}

/** Interrompe qualquer fala em andamento (voz do navegador ou WAV) e limpa a fila. */
export function stopSpeaking(win: VoiceWindowLike | undefined): void {
  win?.speechSynthesis?.cancel();
  const audio = currentAudio;
  currentAudio = null;
  audio?.pause();
  const discardCurrent = currentDiscard;
  currentDiscard = null;
  discardCurrent?.();
  const pending = queuedSpeech;
  queuedSpeech = [];
  playingQueuedSpeech = false;
  for (const item of pending) item.onDiscard?.();
}
