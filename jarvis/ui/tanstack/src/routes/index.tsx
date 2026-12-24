import { createFileRoute } from "@tanstack/react-router";
import { type ChangeEvent, useEffect, useRef, useState, useCallback } from "react";
import type { OrbInput } from "@/components/orb";
import { API_BASE, PROTOCOL_VERSION, WS_URL } from "@/lib/api";
import {
  startCapture,
  startWakeCapture,
  type Capture,
  type CaptureMessage,
} from "@/lib/audio-capture";
import {
  createRecognition,
  enqueueSpeech,
  ensureMicrophoneAccess,
  hasPendingSpeech,
  playSpeech,
  recognitionErrorMessage,
  speakableText,
  speakText,
  stopSpeaking,
  transcriptFrom,
  type AudioWindowLike,
  type MediaDevicesLike,
  type RecognitionLike,
  type VoiceWindowLike,
} from "@/lib/voice";
import { captureMonitorFrame } from "@/lib/screen-capture";
import {
  ScreenCaptureEditor,
  type NewCaptureResult,
} from "@/components/screen-capture-editor";
import {
  DOCUMENT_ACCEPT,
  fileToBase64,
  formatDocumentSize,
  validateDocument,
} from "@/lib/document-upload";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "JARVIS — Painel de controle" },
      {
        name: "description",
        content: "Painel futurista do JARVIS com esfera reativa à voz e histórico de conversas.",
      },
      { property: "og:title", content: "JARVIS — Painel de controle" },
      {
        property: "og:description",
        content: "Painel futurista do JARVIS com esfera reativa à voz e histórico de conversas.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: Index,
});

type Msg = { role: "user" | "jarvis"; text: string; at: number; clientId?: string };
type Conn = "off" | "connecting" | "reconnecting" | "on";
type Conv = { id: string; title: string; at: number; msgs: Msg[] };
type Session = { session_id: string; title: string; created_at: string; updated_at: string };

const STATES = ["idle", "listening", "thinking", "speaking"] as const;
const LABEL: Record<string, string> = {
  idle: "Em espera",
  listening: "Ouvindo",
  thinking: "Pensando",
  speaking: "Falando",
};
const PHRASES = [
  "Bom dia, senhor.",
  "Todos os sistemas estão operacionais.",
  "A previsão indica céu limpo hoje.",
  "Posso ajudar com mais alguma coisa?",
];
const VOICES = [
  { id: "grave", label: "Grave", pitch: 90, center: 1 },
  { id: "medio", label: "Médio", pitch: 170, center: 3.5 },
  { id: "agudo", label: "Agudo", pitch: 280, center: 6.5 },
] as const;
/** Tom do TTS do navegador por perfil de voz (0.1 a 2). */
const TTS_PITCH: Record<string, number> = { grave: 0.7, medio: 1, agudo: 1.35 };
/** Resposta falada quando a Wake Word é ouvida. */
const WAKE_REPLY = "Sim, Halison?";
/** Alternativa de transcrição do navegador: só com `VITE_JARVIS_BROWSER_STT=1`. */
const BROWSER_STT =
  (import.meta.env as Record<string, string | undefined>)["VITE_JARVIS_BROWSER_STT"] === "1";
/** Log de latência da fala no console: só com `VITE_JARVIS_LATENCY_LOG=1`. */
const LATENCY_LOG =
  (import.meta.env as Record<string, string | undefined>)["VITE_JARVIS_LATENCY_LOG"] === "1";
const newConv = (): Conv => ({
  id: crypto.randomUUID(),
  title: "Nova conversa",
  at: Date.now(),
  msgs: [],
});
const hhmm = (t: number) =>
  new Date(t).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { credentials: "omit" });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    credentials: "omit",
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function apiDelete(path: string): Promise<void> {
  const res = await fetch(`${API_BASE}${path}`, { method: "DELETE", credentials: "omit" });
  if (!res.ok) throw new Error(await res.text());
}

type EditorState = { id: number; image: string; width: number; height: number };

function Index() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const data = useRef<OrbInput>({ rms: 0, bands: [], state: "idle" });
  const wsRef = useRef<WebSocket | null>(null);
  const [state, setState] = useState("idle");
  const [conn, setConn] = useState<Conn>("connecting");
  const [voice, setVoice] = useState<(typeof VOICES)[number]["id"]>("medio");
  const [convs, setConvs] = useState<Conv[]>([]);
  const [activeId, setActiveId] = useState("");
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [now, setNow] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [sim, setSim] = useState(false);
  const [sound, setSound] = useState(true);
  // D-03: captura de tela com consentimento explícito antes de qualquer envio.
  const [shot, setShot] = useState<{
    image: string;
    label: string;
    width: number;
    height: number;
  } | null>(null);
  const [shotBusy, setShotBusy] = useState(false);
  // Editor de captura: recorte, anotações e envio posterior ao chat.
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [captureNotice, setCaptureNotice] = useState("");
  // Provedor e modelo de IA ativos na sessão (mostrados no rodapé).
  const [llm, setLlm] = useState<{ provider: string; model: string } | null>(null);
  // Item 9: documento pendente para o próximo turno (PDF, DOCX ou texto).
  const [doc, setDoc] = useState<{
    name: string;
    data: string;
    size: number;
  } | null>(null);
  const docInputRef = useRef<HTMLInputElement>(null);
  // D-02: Wake Word controlada pela interface, não só pela configuração.
  const [wake, setWake] = useState<"off" | "on" | "unavailable">("off");
  const [serverWake, setServerWake] = useState(false);
  // Em true enquanto a resposta falada da Wake Word toca e a captura abre.
  const [ack, setAck] = useState(false);
  const ackRef = useRef(false);
  // Em true enquanto o JARVIS fala: a Wake Word fica pausada para o próprio
  // TTS não ativar o assistente (mesmo comportamento do detector do servidor).
  const [speaking, setSpeaking] = useState(false);
  const speakingRef = useRef(false);
  // Identifica a fala atual: uma fala antiga não limpa o estado de uma nova.
  const speechSeq = useRef(0);
  const [mic, setMic] = useState<"off" | "on" | "unsupported">("off");
  const simSpeak = useRef(0);
  const recRef = useRef<RecognitionLike | null>(null);
  const captureRef = useRef<Capture | null>(null);
  // Instante do `audio_end` enviado, para medir o tempo até o primeiro áudio.
  const audioEndAtRef = useRef<number | null>(null);
  // Phase 2: TTS por frases. O cliente segue o turno e ignora áudio cancelado.
  const streamTtsRef = useRef(false);
  const activeTurnRef = useRef<string | null>(null);
  const cancelledTurnsRef = useRef<Set<string>>(new Set());
  const pendingFinalRef = useRef<{ turnId: string | null; text: string } | null>(null);
  const turnHadAudioRef = useRef(false);
  const turnEndedRef = useRef(false);
  const wakeOpeningRef = useRef(false);
  const wakeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const toggleMicRef = useRef<() => Promise<void>>(async () => {});
  const activeRef = useRef("");
  activeRef.current = activeId;
  const soundRef = useRef(sound);
  soundRef.current = sound;
  const voiceRef = useRef<string>(voice);
  voiceRef.current = voice;
  const endRef = useRef<HTMLDivElement>(null);

  const setSt = (s: string) => {
    data.current.state = s;
    setState(s);
  };

  // A confirmação de conclusão some sozinha depois de alguns segundos.
  useEffect(() => {
    if (!captureNotice) return;
    const timer = setTimeout(() => setCaptureNotice(""), 5000);
    return () => clearTimeout(timer);
  }, [captureNotice]);

  // Load sessions from backend
  useEffect(() => {
    let alive = true;
    apiGet<{ sessions: Session[] }>("/api/sessions")
      .then(({ sessions }) => {
        if (!alive) return;
        const list: Conv[] = sessions.map((s) => ({
          id: s.session_id,
          title: s.title,
          at: new Date(s.updated_at).getTime(),
          msgs: [],
        }));
        if (!list.length) list.push(newConv());
        setConvs(list);
        setActiveId(list[0]!.id);
      })
      .catch(() => {
        if (!alive) return;
        const list = [newConv()];
        setConvs(list);
        setActiveId(list[0]!.id);
      });
    setNow(Date.now());
    const i = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      alive = false;
      clearInterval(i);
    };
  }, []);

  // Load messages when switching sessions
  useEffect(() => {
    if (!activeId) return;
    let alive = true;
    apiGet<{ messages: { role: string; content: string; created_at: string }[] }>(
      `/api/sessions/${activeId}`,
    )
      .then(({ messages }) => {
        if (!alive) return;
        setConvs((cs) =>
          cs.map((c) =>
            c.id !== activeId
              ? c
              : {
                  ...c,
                  msgs: messages.map((m) => ({
                    role: m.role as "user" | "jarvis",
                    text: m.content,
                    at: new Date(m.created_at).getTime(),
                  })),
                },
          ),
        );
      })
      .catch(() => {
        /* ignore */
      });
  }, [activeId]);

  const addMsg = useCallback((role: Msg["role"], t: string, clientId?: string) => {
    if (!t.trim()) return;
    setConvs((cs) =>
      cs.map((c) => {
        if (c.id !== activeRef.current) return c;
        // C-007: o eco do servidor carrega o mesmo client_id da mensagem
        // otimista, então ela já apareceu — não duplica.
        if (clientId && c.msgs.some((m) => m.clientId === clientId)) return c;
        return {
          ...c,
          at: Date.now(),
          title: c.title === "Nova conversa" && role === "user" ? t.slice(0, 40) : c.title,
          msgs: [
            ...c.msgs,
            { role, text: t, at: Date.now(), ...(clientId ? { clientId } : {}) },
          ],
        };
      }),
    );
  }, []);

  useEffect(() => {
    let dispose: (() => void) | undefined;
    let alive = true;
    const startOrb = () => {
      import("@/components/orb").then(({ createOrb }) => {
        if (alive && canvasRef.current)
          dispose = createOrb(canvasRef.current, () => data.current);
      });
    };
    // Feature flag do avatar expressivo (VITE_JARVIS_AVATAR=0 volta ao orb).
    // Mesmo contrato OrbInput; se o avatar falhar, cai para o orb.
    import("@/components/avatar/avatar-mapping").then(({ avatarEnabled }) => {
      if (!alive || !avatarEnabled()) {
        if (alive) startOrb();
        return;
      }
      import("@/components/avatar/avatar")
        .then(({ createAvatar }) => {
          if (alive && canvasRef.current)
            dispose = createAvatar(canvasRef.current, () => data.current);
        })
        .catch(() => {
          if (alive) startOrb();
        });
    });
    return () => {
      alive = false;
      dispose?.();
    };
  }, []);

  // WebSocket with auto-reconnect
  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout>;
    let stop = false;
    const open = () => {
      setConn("connecting");
      try {
        ws = new WebSocket(WS_URL);
        wsRef.current = ws;
      } catch {
        timer = setTimeout(open, 1500);
        return;
      }
      ws.onopen = () => {
        setConn("on");
      };
      ws.onerror = () => {
        setConn("off");
      };
      ws.onclose = () => {
        // Sem socket, a captura fica sem destino: o microfone fecha agora.
        captureRef.current?.abort();
        captureRef.current = null;
        setMic("off");
        setConn("reconnecting");
        if (!stop) timer = setTimeout(open, 1500);
      };
      ws.onmessage = (e) => {
        try {
          const m = JSON.parse(e.data);
          if (m.v !== PROTOCOL_VERSION) return;
          if (m.type === "state") {
            if (m.value === "thinking") {
              streamTtsRef.current = m.stream_tts === true;
            }
            if (typeof m.turn_id === "string" && m.turn_id !== activeTurnRef.current) {
              activeTurnRef.current = m.turn_id;
              turnHadAudioRef.current = false;
              turnEndedRef.current = false;
              pendingFinalRef.current = null;
            }
            // D-003: o estado `speaking` segue play/ended do elemento de áudio.
            if (m.value !== "speaking") {
              if (m.value === "idle" && streamTtsRef.current) {
                turnEndedRef.current = true;
                if (hasPendingSpeech()) {
                  // A fila ainda toca: o idle chega no fim do último áudio.
                } else {
                  finishStreamTurn();
                }
              } else {
                setSt(m.value);
              }
            }
          } else if (m.type === "speech_audio") {
            if (!streamTtsRef.current) return;
            const turnId = typeof m.turn_id === "string" ? m.turn_id : null;
            if (turnId && cancelledTurnsRef.current.has(turnId)) return;
            if (turnId && activeTurnRef.current && turnId !== activeTurnRef.current) return;
            let bytes: Uint8Array;
            try {
              const raw = atob(String(m.data ?? ""));
              bytes = new Uint8Array(raw.length);
              for (let index = 0; index < raw.length; index += 1) {
                bytes[index] = raw.charCodeAt(index);
              }
            } catch {
              return;
            }
            const url = URL.createObjectURL(
              new Blob([bytes as unknown as BlobPart], { type: "audio/wav" }),
            );
            turnHadAudioRef.current = true;
            let revoked = false;
            const revoke = () => {
              if (revoked) return;
              revoked = true;
              URL.revokeObjectURL(url);
            };
            enqueueSpeech(window as unknown as AudioWindowLike, {
              url,
              ...(turnId ? { turnId } : {}),
              onPlay: () => {
                speakingRef.current = true;
                setSpeaking(true);
                setSt("speaking");
                logTtfa();
              },
              onEnded: () => {
                revoke();
                if (turnEndedRef.current && !hasPendingSpeech()) {
                  finishStreamTurn();
                }
              },
              onDiscard: revoke,
            });
          } else if (m.type === "endpoint") {
            // Fase 3: o servidor detectou o fim da fala com VAD e já vai
            // transcrever. Fecha o microfone sem enviar audio_end.
            if (captureRef.current) {
              captureRef.current.abort();
              captureRef.current = null;
              setMic("off");
              setSt("thinking");
            }
          } else if (m.type === "error") {
            // Um erro da fala fecha o microfone, sem enviar audio_end de novo.
            captureRef.current?.abort();
            captureRef.current = null;
            setError(m.message ?? "Erro no protocolo do servidor.");
            setSt("idle");
            setMic("off");
            if (m.code === "stt_unavailable" && BROWSER_STT) {
              void startBrowserMic();
            }
          } else if (m.type === "audio") {
            data.current.rms = m.rms ?? 0;
            data.current.bands = m.bands ?? [];
            if (typeof m.pitch === "number" && Number.isFinite(m.pitch) && m.pitch > 0)
              data.current.pitch = m.pitch;
            else delete data.current.pitch;
          } else if (m.type === "caption") {
            if (m.final !== false) {
              addMsg("jarvis", m.text ?? "");
              if (streamTtsRef.current) {
                pendingFinalRef.current = {
                  turnId: activeTurnRef.current,
                  text: m.text ?? "",
                };
              } else {
                say(m.text ?? "");
              }
            }
          } else if (m.type === "transcript") {
            addMsg("user", m.text ?? "", m.client_id);
          }
        } catch {
          /* ignore */
        }
      };
    };
    open();
    return () => {
      stop = true;
      clearTimeout(timer);
      ws?.close();
      wsRef.current = null;
    };
  }, []);

  // D-02: estado inicial da Wake Word vindo do servidor.
  useEffect(() => {
    let alive = true;
    apiGet<{ available: boolean; listening: boolean; phrase?: string }>(
      "/api/voice/wake-word",
    )
      .then((status) => {
        if (!alive) return;
        const available = Boolean(status.available);
        setServerWake(available);
        setWake(available ? (status.listening ? "on" : "off") : "unavailable");
      })
      .catch(() => {
        /* rota ausente: mantém desligada */
      });
    return () => {
      alive = false;
    };
  }, []);

  // A escuta fica ativa só em espera. Durante a fala do JARVIS ela pausa,
  // como no detector do servidor, para o próprio TTS não ativar a Wake Word.
  const wakeListening =
    wake === "on" &&
    mic !== "on" &&
    state === "idle" &&
    !sim &&
    !ack &&
    !speaking;

  // Caminho único da Wake Word: o microfone envia janelas de pré-escuta ao
  // servidor (/ws/voice) e o detector do projeto aciona. Ao receber `wake`,
  // responde em voz e abre a captura do comando (o mesmo fluxo de FALAR).
  useEffect(() => {
    if (!wakeListening) return;
    if (!serverWake) {
      setWake("off");
      setError("A Wake Word não está disponível neste servidor.");
      return;
    }
    const media = (navigator as unknown as { mediaDevices?: MediaDevicesLike })
      .mediaDevices;
    if (!media) {
      setWake("unavailable");
      setError("Este navegador não entrega o microfone. Use o campo de texto.");
      return;
    }
    const voiceUrl = WS_URL.replace(/\/ws\/chat\/?$/, "/ws/voice");
    let stopped = false;
    let capture: Capture | null = null;
    let socket: WebSocket | null = null;
    const stopLocal = () => {
      stopped = true;
      const active = capture;
      capture = null;
      active?.abort();
      socket?.close();
    };
    try {
      socket = new WebSocket(voiceUrl);
    } catch {
      setError("Não foi possível conectar à escuta da Wake Word no servidor.");
      setWake("off");
      return;
    }
    socket.onmessage = (event) => {
      let m: { v?: number; type?: string; code?: string };
      try {
        m = JSON.parse(String(event.data));
      } catch {
        return;
      }
      if (m?.v !== PROTOCOL_VERSION) return;
      if (m.type === "error" && m.code === "wake_busy") {
        stopLocal();
        setError("A Wake Word já está em uso em outra aba.");
        setWake("off");
        return;
      }
      if (m.type !== "wake") return;
      stopLocal();
      setError("");
      announceWake();
    };
    socket.onerror = () => {
      if (stopped) return;
      setError("Não foi possível conectar à escuta da Wake Word no servidor.");
      stopLocal();
      setWake("off");
    };
    socket.onclose = () => {
      if (stopped) return;
      setError("A escuta da Wake Word no servidor caiu. Ligue de novo.");
      stopLocal();
      setWake("off");
    };
    socket.onopen = () => {
      if (stopped) return;
      void startWakeCapture({
        media,
        sink: (message) => {
          if (socket?.readyState !== WebSocket.OPEN) return;
          try {
            socket.send(JSON.stringify({ v: PROTOCOL_VERSION, ...message }));
          } catch {
            /* o socket fechou no meio do envio */
          }
        },
      }).then((result) => {
        if (stopped) {
          if (result.ok) result.capture.abort();
          return;
        }
        if (!result.ok) {
          setError(result.message);
          stopLocal();
          setWake("off");
          return;
        }
        capture = result.capture;
      });
    };
    return stopLocal;
  }, [wakeListening, serverWake]);

  /**
   * Resposta à Wake Word: fala "Sim, Halison?" e, no fim da fala, abre a
   * captura do comando. Sem voz disponível, abre a captura na hora.
   */
  function finishWake() {
    if (!ackRef.current || wakeOpeningRef.current) return;
    wakeOpeningRef.current = true;
    if (wakeTimerRef.current !== null) {
      clearTimeout(wakeTimerRef.current);
      wakeTimerRef.current = null;
    }
    void toggleMicRef.current().finally(() => {
      wakeOpeningRef.current = false;
      ackRef.current = false;
      setAck(false);
    });
  }

  function announceWake() {
    if (ackRef.current) return;
    // Interrompe a fala em andamento antes de responder e abrir a captura.
    stopSpeech();
    ackRef.current = true;
    setAck(true);
    addMsg("jarvis", WAKE_REPLY);
    // Se a fala falhar ou não terminar, o microfone abre mesmo assim.
    if (wakeTimerRef.current !== null) clearTimeout(wakeTimerRef.current);
    wakeTimerRef.current = setTimeout(finishWake, 8000);
    say(WAKE_REPLY, finishWake);
  }

  // Simulation
  useEffect(() => {
    if (!sim) return;
    let raf = 0;
    const t0 = performance.now();
    const tick = () => {
      const t = (performance.now() - t0) / 1000;
      const d = data.current;
      if (d.state === "speaking" && performance.now() < simSpeak.current) {
        const env = Math.max(0, Math.sin(t * 9) * 0.5 + Math.sin(t * 23) * 0.3 + 0.35);
        const profile = VOICES.find((item) => item.id === voice) ?? VOICES[1];
        d.rms = Math.min(1, env * (0.6 + Math.random() * 0.4));
        d.pitch = profile.pitch * (1 + Math.sin(t * 3.1) * 0.06);
        d.bands = Array.from({ length: 8 }, (_, i) => {
          const w = Math.exp(-Math.pow(i - profile.center, 2) / 4);
          return Math.min(1, d.rms * w * (0.75 + Math.random() * 0.35));
        });
      } else {
        if (d.state === "speaking") {
          setSt("idle");
        }
        d.rms = 0;
        d.bands = [];
        delete d.pitch;
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [sim, voice]);

  /** Loga o tempo até o primeiro áudio audível (audio_end → onplay). */
  function logTtfa() {
    if (!LATENCY_LOG) return;
    const started = audioEndAtRef.current;
    if (started === null) return;
    audioEndAtRef.current = null;
    console.info(`[VOICE-LATENCY] ttfa=${Math.round(performance.now() - started)}ms`);
  }

  /**
   * Fala no navegador: pede o WAV ao servidor e toca com `HTMLAudioElement`.
   *
   * Sem o servidor, usa a voz do navegador como alternativa. `onDone` roda
   * quando a fala termina (ou na hora, se não houver voz).
   */
  function say(t: string, onDone?: () => void) {
    if (!soundRef.current || !t.trim()) {
      onDone?.();
      return;
    }
    // Pausa a Wake Word enquanto o JARVIS fala (WAV ou voz do navegador).
    const seq = ++speechSeq.current;
    speakingRef.current = true;
    setSpeaking(true);
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      if (speechSeq.current === seq) {
        speakingRef.current = false;
        setSpeaking(false);
      }
      onDone?.();
    };
    const fallback = () => {
      let spoke = false;
      try {
        spoke = speakText(window as unknown as VoiceWindowLike, t, {
          pitch: TTS_PITCH[voiceRef.current] ?? 1,
        });
      } catch {
        spoke = false;
      }
      if (!spoke) {
        finish();
        return;
      }
      logTtfa();
      // A API reduzida não expõe `onend`: estima a duração da fala.
      setTimeout(finish, 900 + t.length * 70);
    };
    void fetch(`${API_BASE}/api/voice/speak`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: t.slice(0, 2000) }),
      credentials: "omit",
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`TTS ${res.status}`);
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const tocando = playSpeech(window as unknown as AudioWindowLike, url, {
          onPlay: () => {
            setSt("speaking");
            logTtfa();
          },
          onEnded: () => {
            URL.revokeObjectURL(url);
            setSt("idle");
            finish();
          },
        });
        if (!tocando) throw new Error("sem Audio");
      })
      .catch(() => fallback());
  }

  /** Fecha o turno em streaming: cai na voz do navegador se nada tocou. */
  function finishStreamTurn() {
    const pending = pendingFinalRef.current;
    if (!turnHadAudioRef.current && pending && soundRef.current && pending.text.trim()) {
      pendingFinalRef.current = null;
      say(pending.text);
      return;
    }
    pendingFinalRef.current = null;
    speakingRef.current = false;
    setSpeaking(false);
    setSt("idle");
  }

  /** Interrompe a fala, libera a Wake Word e invalida o fim de falas antigas. */
  function stopSpeech() {
    stopSpeaking(window as unknown as VoiceWindowLike);
    const turn = activeTurnRef.current;
    if (turn) {
      cancelledTurnsRef.current.add(turn);
      if (cancelledTurnsRef.current.size > 20) {
        const first = cancelledTurnsRef.current.values().next().value;
        if (first) cancelledTurnsRef.current.delete(first);
      }
    }
    pendingFinalRef.current = null;
    turnHadAudioRef.current = false;
    turnEndedRef.current = false;
    speechSeq.current += 1;
    speakingRef.current = false;
    setSpeaking(false);
  }

  const speak = (p = PHRASES[Math.floor(Math.random() * PHRASES.length)] ?? "") => {
    setSt("speaking");
    addMsg("jarvis", p);
    say(p);
    simSpeak.current = performance.now() + 1500 + p.length * 60;
  };

  /**
   * Captura o monitor principal no servidor e abre direto o editor de captura,
   * sem o seletor de compartilhamento do navegador.
   */
  async function captureFromBrowser() {
    if (shotBusy) return;
    setShotBusy(true);
    setError("");
    setCaptureNotice("");
    try {
      const result = await captureMonitorFrame(API_BASE, 1);
      if (!result.ok) {
        setError(result.message);
        return;
      }
      setEditor({
        id: Date.now(),
        image: result.image,
        width: result.width,
        height: result.height,
      });
    } finally {
      setShotBusy(false);
    }
  }

  /** Nova captura pedida no editor: troca a imagem atual só quando der certo. */
  async function newCaptureFromEditor(): Promise<NewCaptureResult> {
    const result = await captureMonitorFrame(API_BASE, 1);
    if (!result.ok) return { ok: false, message: result.message };
    setEditor((current) => ({
      id: (current?.id ?? 0) + 1,
      image: result.image,
      width: result.width,
      height: result.height,
    }));
    return { ok: true };
  }

  /** Lê o documento escolhido e o deixa pendente para o próximo turno. */
  async function pickDocument(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const check = validateDocument(file.name, file.size);
    if (!check.ok) {
      setError(check.message);
      return;
    }
    try {
      const data = await fileToBase64(file);
      setDoc({ name: file.name, data, size: file.size });
      setError("");
      setCaptureNotice(`Documento pronto · ${file.name}`);
    } catch {
      setError("Não foi possível ler o documento.");
    }
  }

  /** Conclui o editor: a imagem final fica pendente para o próximo turno do chat. */
  function finishEditor(result: { image: string; width: number; height: number }) {
    const base64 = result.image.includes(",")
      ? result.image.slice(result.image.indexOf(",") + 1)
      : result.image;
    setShot({
      image: base64,
      label: `${result.width}×${result.height}`,
      width: result.width,
      height: result.height,
    });
    setEditor(null);
    setError("");
    setCaptureNotice("Captura concluída. A imagem final está pronta para análise.");
  }

  /** Liga/desliga a Wake Word no detector do servidor. */
  async function toggleWake() {
    const next = wake !== "on";
    if (next) {
      const access = await ensureMicrophoneAccess(
        (navigator as unknown as { mediaDevices?: MediaDevicesLike }).mediaDevices,
      );
      if (!access.ok) {
        setError(access.message);
        return;
      }
      if (!serverWake) {
        setWake("unavailable");
        setError("A Wake Word não está disponível neste servidor.");
        return;
      }
      try {
        await apiPost("/api/voice/wake-word", { enabled: true });
      } catch {
        setWake("unavailable");
        setError("A Wake Word não está disponível neste servidor.");
        return;
      }
      setWake("on");
      setError("");
      return;
    }
    setWake("off");
    try {
      await apiPost("/api/voice/wake-word", { enabled: false });
    } catch {
      /* servidor ausente: o botão já ficou desligado */
    }
  }

  const send = async (raw?: string) => {
    const t = (raw ?? text).trim();
    if (!t) return;
    if (!activeId) return;
    const clientId = crypto.randomUUID();
    // Um comando novo interrompe a fala em andamento.
    stopSpeech();
    addMsg("user", t, clientId);
    setText("");
    setError("");
    if (sim) {
      setSt("thinking");
      setTimeout(() => speak(), 900);
    } else if (shot || doc) {
      // Com imagem ou documento pendente, o turno vai por HTTP: o WebSocket é só texto.
      setSt("thinking");
      try {
        const body: {
          session_id: string;
          message: string;
          request_id: string;
          image?: string;
          image_mime?: string;
          document?: string;
          document_name?: string;
        } = {
          session_id: activeId,
          message: t,
          request_id: clientId,
        };
        if (shot) {
          body.image = shot.image;
          body.image_mime = "image/png";
        }
        if (doc) {
          body.document = doc.data;
          body.document_name = doc.name;
        }
        const res = await apiPost<{ response: string }>("/api/chat", body);
        setShot(null);
        setDoc(null);
        addMsg("jarvis", res.response);
        say(res.response);
      } catch (e) {
        setError(
          e instanceof Error
            ? e.message
            : doc
              ? "Falha ao ler o documento."
              : "Falha ao analisar a imagem.",
        );
        setText(t);
      } finally {
        setSt("idle");
      }
    } else if (wsRef.current?.readyState === WebSocket.OPEN) {
      setSt("thinking");
      wsRef.current.send(
        JSON.stringify({
          v: PROTOCOL_VERSION,
          type: "user_text",
          text: t,
          session_id: activeId,
          client_id: clientId,
        }),
      );
    } else {
      // Offline: mantém o texto para reenvio e avisa na UI (C-009).
      setError("Sem conexão com o backend. Verifique o serviço local.");
      setText(t);
      setSt("idle");
    }
  };

  const sendRef = useRef(send);
  sendRef.current = send;

  /**
   * Alterna o microfone: captura o áudio real e envia ao backend (D-004).
   *
   * O segundo toque encerra a captura. O silêncio depois da fala também
   * encerra a captura e o servidor transcreve.
   */
  const finishCapture = () => {
    captureRef.current = null;
    setMic("off");
    setSt("thinking");
  };

  const toggleMic = async () => {
    const atual = captureRef.current;
    if (atual) {
      atual.stop();
      finishCapture();
      return;
    }
    const media = (navigator as unknown as { mediaDevices?: MediaDevicesLike })
      .mediaDevices;
    if (!media) {
      setMic("unsupported");
      setError("Este navegador não entrega o microfone. Use o campo de texto.");
      return;
    }
    // Interrupção por voz: falar durante a resposta cala o JARVIS na hora.
    // O ``audio_start`` enviado pela captura cancela a fala no servidor.
    stopSpeech();
    // O destino dos blocos é o WebSocket do chat. Sem socket, a captura não
    // abre: o texto fica no campo até a conexão voltar.
    const sink = (message: CaptureMessage) => {
      const socket = wsRef.current;
      if (socket?.readyState !== WebSocket.OPEN) return;
      if (message["type"] === "audio_end") audioEndAtRef.current = performance.now();
      if (message["type"] === "audio_start") audioEndAtRef.current = null;
      try {
        socket.send(JSON.stringify({ v: PROTOCOL_VERSION, ...message }));
      } catch {
        // O socket fechou no meio da fala. O evento de fechamento para a captura.
      }
    };
    const result = await startCapture({
      media,
      sink,
      onAutoStop: finishCapture,
    });
    if (!result.ok) {
      setMic("off");
      setSt("idle");
      setError(result.message);
      return;
    }
    captureRef.current = result.capture;
    setError("");
    setMic("on");
    setSt("listening");
  };

  /**
   * Alternativa de transcrição do navegador (D-004).
   *
   * Roda apenas com `VITE_JARVIS_BROWSER_STT=1` e depois de `stt_unavailable`.
   */
  toggleMicRef.current = toggleMic;

  async function startBrowserMic() {
    const recognition = createRecognition(window as unknown as VoiceWindowLike);
    if (!recognition) {
      setMic("unsupported");
      setError("Este navegador não transcreve fala. Use o campo de texto.");
      return;
    }
    const access = await ensureMicrophoneAccess(
      (navigator as unknown as { mediaDevices?: MediaDevicesLike }).mediaDevices,
    );
    if (!access.ok) {
      setMic("off");
      setSt("idle");
      setError(access.message);
      return;
    }
    recognition.onresult = (event) => {
      const said = transcriptFrom(event);
      if (said) setText(said);
      const last = event.results[event.results.length - 1];
      if (last?.isFinal && said) void sendRef.current(said);
    };
    recognition.onerror = (event) => {
      setMic("off");
      setSt("idle");
      const message = recognitionErrorMessage(event?.error);
      if (message) setError(message);
    };
    recognition.onend = () => setMic("off");
    recRef.current = recognition;
    setError("");
    setMic("on");
    setSt("listening");
    try {
      recognition.start();
    } catch {
      setMic("off");
      setSt("idle");
    }
  }

  // Provedor e modelo de IA ativos na sessão atual (rodapé da barra lateral).
  useEffect(() => {
    if (!activeId) return;
    let alive = true;
    const load = () => {
      apiGet<{ provider: string; model: string }>(
        `/api/llm/status?session_id=${encodeURIComponent(activeId)}`,
      )
        .then((res) => {
          if (alive) setLlm({ provider: res.provider, model: res.model });
        })
        .catch(() => {
          if (alive) setLlm(null);
        });
    };
    load();
    const timer = setInterval(load, 5000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [activeId, state]);

  const active = convs.find((c) => c.id === activeId);
  const shown = convs
    .filter((c) => c.title.toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => b.at - a.at);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [active?.msgs.length]);

  const createConv = async () => {
    const res = await apiPost<{ session_id: string; title: string }>("/api/sessions", {
      title: "Nova conversa",
    });
    const c: Conv = { id: res.session_id, title: res.title, at: Date.now(), msgs: [] };
    setConvs((cs) => [c, ...cs]);
    setActiveId(c.id);
  };

  const removeConv = async (id: string) => {
    await apiDelete(`/api/sessions/${id}`);
    setConvs((cs) => {
      const rest = cs.filter((c) => c.id !== id);
      const list = rest.length ? rest : [newConv()];
      if (id === activeId) setActiveId(list[0]!.id);
      return list;
    });
  };

  const status = sim
    ? "SIMULAÇÃO"
    : conn === "on"
      ? "CONECTADO"
      : conn === "reconnecting"
        ? "RECONECTANDO…"
        : conn === "connecting"
          ? "CONECTANDO…"
          : "OFFLINE";

  return (
    <main className="hud-grid flex h-screen w-full overflow-hidden bg-background font-mono text-foreground">
      {/* Sidebar */}
      <aside className="z-10 flex w-72 shrink-0 flex-col border-r border-border bg-card/40 backdrop-blur-md max-md:hidden">
        <div className="border-b border-border p-5">
          <p className="text-lg tracking-[0.5em] text-primary">J.A.R.V.I.S</p>
          <p className="mt-1 text-[10px] tracking-[0.3em] text-muted-foreground">
            SISTEMA DE ASSISTÊNCIA
          </p>
        </div>
        <div className="space-y-2 p-4">
          <button
            onClick={createConv}
            className="hud-corners w-full border border-primary/50 bg-primary/10 px-3 py-2 text-xs tracking-[0.2em] text-primary hover:bg-primary/20"
          >
            + NOVA CONVERSA
          </button>
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar no histórico…"
            className="w-full rounded-md border border-input bg-background/50 px-3 py-2 text-xs outline-none focus:border-primary"
          />
        </div>
        <p className="px-5 pb-2 text-[10px] tracking-[0.3em] text-muted-foreground">
          HISTÓRICO · {convs.length}
        </p>
        <nav className="flex-1 space-y-1 overflow-y-auto px-3 pb-4">
          {shown.map((c) => (
            <div
              key={c.id}
              className={`group relative rounded-md border px-3 py-2 text-xs transition ${c.id === activeId ? "border-primary/60 bg-primary/10" : "border-transparent hover:border-border hover:bg-secondary/40"}`}
            >
              <button onClick={() => setActiveId(c.id)} className="block w-full text-left">
                <span className="block truncate pr-5">{c.title}</span>
                <span className="text-[10px] text-muted-foreground">
                  {c.msgs.length} msgs · {hhmm(c.at)}
                </span>
              </button>
              <button
                onClick={() => removeConv(c.id)}
                aria-label="Apagar conversa"
                className="absolute right-2 top-2 hidden text-muted-foreground hover:text-destructive group-hover:block"
              >
                ×
              </button>
            </div>
          ))}
        </nav>
        <div className="space-y-1 border-t border-border p-4 text-[10px] tracking-[0.2em] text-muted-foreground">
          <div className="flex justify-between">
            <span>LINK</span>
            <span className={conn === "on" ? "text-primary" : "text-accent"}>{status}</span>
          </div>
          <div className="flex justify-between">
            <span>NÚCLEO</span>
            <span>{LABEL[state]?.toUpperCase()}</span>
          </div>
          <div className="flex justify-between">
            <span>HORA</span>
            <span>{now ? new Date(now).toLocaleTimeString("pt-BR") : "--:--:--"}</span>
          </div>
          <div
            className="flex justify-between gap-2"
            title={llm ? `${llm.provider} · ${llm.model}` : undefined}
          >
            <span>LLM</span>
            <span className="max-w-[170px] truncate text-right text-primary">
              {llm ? `${llm.provider} · ${llm.model}` : "—"}
            </span>
          </div>
        </div>
      </aside>

      {/* Center */}
      <section className="relative flex min-w-0 flex-1 flex-col">
        <header className="z-10 flex items-center justify-between border-b border-border px-6 py-3 text-[10px] tracking-[0.3em] text-muted-foreground">
          <div className="flex items-center gap-3">
            <span
              className={`h-2 w-2 rounded-full ${conn === "on" ? "bg-primary" : conn === "off" ? "bg-destructive" : "bg-accent"} ${conn === "on" ? "" : "animate-pulse"}`}
            />
            <span role="status" aria-live="polite">
              {status}
            </span>
          </div>
          <span className="truncate px-4">{active?.title.toUpperCase()}</span>
          <span>v2.0</span>
        </header>

        {/* Barra de estado de conexão e processamento (C-009) */}
        <div className="z-10 flex items-center justify-between gap-4 border-b border-border bg-card/20 px-6 py-1.5 text-[10px] tracking-[0.25em] text-muted-foreground">
          <span>
            CONEXÃO:{" "}
            <span className={conn === "on" ? "text-primary" : conn === "off" ? "text-destructive" : "text-accent"}>
              {sim ? "LOCAL" : status}
            </span>
          </span>
          <span aria-live="polite">
            NÚCLEO: <span className="text-primary">{state === "thinking" ? "PROCESSANDO…" : (LABEL[state] ?? state).toUpperCase()}</span>
          </span>
        </div>

        {error && (
          <div
            role="alert"
            className="z-10 flex items-center justify-between border-b border-destructive/40 bg-destructive/10 px-6 py-2 text-xs text-destructive"
          >
            <span>{error}</span>
            <button onClick={() => setError("")} aria-label="Fechar aviso" className="px-2">
              ×
            </button>
          </div>
        )}

        <div className="relative flex-1">
          <div className="pointer-events-none absolute inset-0 orb-glow" />
          <div className="pointer-events-none absolute left-1/2 top-1/2 aspect-square w-[min(70vh,80%)] -translate-x-1/2 -translate-y-1/2 rounded-full border border-primary/15 hud-spin" />
          <div className="pointer-events-none absolute left-1/2 top-1/2 aspect-square w-[min(80vh,90%)] -translate-x-1/2 -translate-y-1/2 rounded-full border border-dashed border-accent/20 hud-spin-rev" />
          <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
          <div className="absolute inset-x-0 bottom-6 text-center">
            <p className="text-xs uppercase tracking-[0.4em] text-primary">
              {LABEL[state] ?? state}
            </p>
          </div>
        </div>

        <div className="z-10 space-y-2 border-t border-border bg-card/40 p-4 backdrop-blur-md">
          {(shot || doc || captureNotice) && (
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              {doc && (
                <>
                  <span className="text-primary">
                    📄 {doc.name} · {formatDocumentSize(doc.size)}
                  </span>
                  <button
                    onClick={() => setDoc(null)}
                    aria-label="Descartar documento"
                    className="rounded border border-border px-2 py-0.5 hover:bg-secondary"
                  >
                    ×
                  </button>
                </>
              )}
              {shot && (
                <>
                  <img
                    src={`data:image/png;base64,${shot.image}`}
                    alt="Pré-visualização da captura pendente"
                    className="h-10 w-16 rounded border border-border object-cover"
                  />
                  <span className="text-primary">Imagem pronta · {shot.label}</span>
                  <button
                    onClick={() => setShot(null)}
                    aria-label="Descartar captura de tela"
                    className="rounded border border-border px-2 py-0.5 hover:bg-secondary"
                  >
                    ×
                  </button>
                </>
              )}
              {captureNotice && (
                <span role="status" className="text-muted-foreground">
                  {captureNotice}
                </span>
              )}
            </div>
          )}
          <div className="flex gap-2">
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && void send()}
              placeholder={
                doc
                  ? "Pergunte algo sobre o documento…"
                  : shot
                    ? "O que devo analisar nesta captura?"
                    : "Fale com o JARVIS…"
              }
              className="flex-1 rounded-md border border-input bg-background/60 px-4 py-3 text-sm outline-none focus:border-primary"
            />
            <button
              onClick={() => void send()}
              className="rounded-md bg-primary px-5 text-xs tracking-[0.2em] text-primary-foreground"
            >
              ENVIAR
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <button
              onClick={() => setSim(!sim)}
              className="rounded-md border border-border px-3 py-1.5 hover:bg-secondary"
            >
              {sim ? "Usar WebSocket" : "Usar simulação"}
            </button>
            {sim ? (
              <>
                <button
                  onClick={() => speak()}
                  className="rounded-md border border-primary/50 px-3 py-1.5 text-primary hover:bg-primary/10"
                >
                  Simular fala
                </button>
                <div
                  className="flex items-center gap-1 rounded-md border border-border p-0.5"
                  aria-label="Tom da voz simulada"
                >
                  <span className="px-2 text-muted-foreground">Tom</span>
                  {VOICES.map((v) => (
                    <button
                      key={v.id}
                      onClick={() => setVoice(v.id)}
                      aria-pressed={voice === v.id}
                      className={`rounded px-2 py-1 ${voice === v.id ? "bg-secondary" : "hover:bg-secondary"}`}
                    >
                      {v.label}
                    </button>
                  ))}
                </div>
                {STATES.filter((s) => s !== "speaking").map((s) => (
                  <button
                    key={s}
                    onClick={() => {
                      setSt(s);
                    }}
                    className={`rounded-md px-3 py-1.5 ${state === s ? "bg-secondary" : "hover:bg-secondary"}`}
                  >
                    {LABEL[s]}
                  </button>
                ))}
              </>
            ) : (
              <>
                <button
                  onClick={() => void toggleMic()}
                  aria-pressed={mic === "on"}
                  disabled={mic === "unsupported"}
                  className={`rounded-md border px-3 py-1.5 ${mic === "on" ? "border-primary bg-primary/20 text-primary" : "border-border hover:bg-secondary"}`}
                >
                  {mic === "on" ? "◉ OUVINDO…" : mic === "unsupported" ? "MIC INDISPONÍVEL" : "🎤 FALAR"}
                </button>
                <button
                  onClick={() => void captureFromBrowser()}
                  disabled={shotBusy}
                  className="rounded-md border border-primary/60 bg-primary/10 px-3 py-1.5 text-primary hover:bg-primary/20 disabled:opacity-50"
                >
                  {shotBusy ? "CAPTURANDO…" : "📷 CAPTURAR TELA"}
                </button>
                <button
                  onClick={() => docInputRef.current?.click()}
                  className="rounded-md border border-border px-3 py-1.5 hover:bg-secondary"
                >
                  📄 DOCUMENTO
                </button>
                <input
                  ref={docInputRef}
                  type="file"
                  accept={DOCUMENT_ACCEPT}
                  onChange={(e) => void pickDocument(e)}
                  className="hidden"
                  aria-label="Escolher documento"
                />
                <button
                  onClick={() => void toggleWake()}
                  aria-pressed={wake === "on"}
                  className={`rounded-md border px-3 py-1.5 ${wake === "on" ? "border-primary bg-primary/20 text-primary" : "border-border hover:bg-secondary"}`}
                >
                  {wake === "on" ? "WAKE WORD: LIGADA" : wake === "unavailable" ? "WAKE WORD INDISPONÍVEL" : "WAKE WORD: DESLIGADA"}
                </button>
                <button
                  onClick={() => {
                    const next = !sound;
                    setSound(next);
                    if (!next) stopSpeech();
                  }}
                  aria-pressed={sound}
                  className={`rounded-md border px-3 py-1.5 ${sound ? "border-primary/50 text-primary hover:bg-primary/10" : "border-border hover:bg-secondary"}`}
                >
                  {sound ? "VOZ: LIGADA" : "VOZ: MUDA"}
                </button>
              </>
            )}
          </div>
        </div>
      </section>

      {/* Transcript */}
      <aside className="z-10 flex w-80 shrink-0 flex-col border-l border-border bg-card/40 backdrop-blur-md max-lg:hidden">
        <p className="border-b border-border px-5 py-3 text-[10px] tracking-[0.3em] text-muted-foreground">
          TRANSCRIÇÃO
        </p>
        <div className="flex-1 space-y-3 overflow-y-auto p-4 font-sans text-sm">
          {!active?.msgs.length && (
            <p className="pt-10 text-center font-mono text-xs text-muted-foreground">
              Nenhuma mensagem ainda.
            </p>
          )}
          {active?.msgs.map((m, i) => (
            <div
              key={i}
              className={`rounded-lg border px-3 py-2 ${m.role === "user" ? "ml-6 border-accent/40 bg-accent/10" : "mr-6 border-primary/40 bg-primary/10"}`}
            >
              <p
                className={`mb-1 font-mono text-[10px] tracking-[0.2em] ${m.role === "user" ? "text-accent" : "text-primary"}`}
              >
                {m.role === "user" ? "VOCÊ" : "JARVIS"} · {hhmm(m.at)}
              </p>
              {m.text}
            </div>
          ))}
          {state === "thinking" && (
            <div
              role="status"
              aria-live="polite"
              className="mr-6 animate-pulse rounded-lg border border-primary/30 bg-primary/5 px-3 py-2 font-mono text-xs text-primary"
            >
              JARVIS está pensando…
            </div>
          )}
          <div ref={endRef} />
        </div>
      </aside>

      {editor && (
        <ScreenCaptureEditor
          key={editor.id}
          imageSrc={editor.image}
          width={editor.width}
          height={editor.height}
          onCancel={() => setEditor(null)}
          onFinish={finishEditor}
          onNewCapture={newCaptureFromEditor}
        />
      )}
    </main>
  );
}
