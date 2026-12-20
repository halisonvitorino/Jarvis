import { expect, test, type Page } from "@playwright/test";

const APP_URL = "http://127.0.0.1:8080/";
const API = "http://127.0.0.1:8001";
const CHAT_WS = "ws://127.0.0.1:8001/ws/chat";
const VOICE_WS = "ws://127.0.0.1:8001/ws/voice";

/**
 * Instala microfone e AudioContext falsos antes da página.
 * O teste controla a permissão do microfone e entrega blocos de áudio pelo
 * objeto `window.__audioContexts`.
 */
async function installFakes(
  page: Page,
  options: { micDenied?: boolean; browserWake?: boolean; browserTts?: boolean } = {},
) {
  await page.addInitScript((opts) => {
    const win = window as unknown as Record<string, unknown>;

    // Sem `browserWake`, o navegador não tem reconhecimento de fala: a Wake
    // Word precisa usar a escuta do servidor.
    if (!opts.browserWake) {
      Object.defineProperty(win, "SpeechRecognition", {
        configurable: true,
        value: undefined,
      });
      Object.defineProperty(win, "webkitSpeechRecognition", {
        configurable: true,
        value: undefined,
      });
    } else {
      class FakeRecognition {
        lang = "";
        continuous = false;
        interimResults = false;
        onresult: ((event: unknown) => void) | null = null;
        onerror: ((event: { error?: string }) => void) | null = null;
        onend: (() => void) | null = null;
        start() {
          const list = (win["__recognitions"] as FakeRecognition[] | undefined) ?? [];
          list.push(this);
          win["__recognitions"] = list;
        }
        stop() {
          this.onend?.();
        }
        abort() {}
      }
      win["SpeechRecognition"] = FakeRecognition;
      win["webkitSpeechRecognition"] = FakeRecognition;
    }

    if (opts.browserTts) {
      class FakeUtterance {
        lang = "";
        rate = 1;
        pitch = 1;
        constructor(public text: string) {}
      }
      Object.defineProperty(win, "SpeechSynthesisUtterance", {
        configurable: true,
        value: FakeUtterance,
      });
      Object.defineProperty(win, "speechSynthesis", {
        configurable: true,
        value: { speak() {}, cancel() {} },
      });
    }

    if (opts.micDenied) {
      Object.defineProperty(navigator, "mediaDevices", {
        configurable: true,
        value: {
          getUserMedia: async () => {
            const error = new Error("denied");
            error.name = "NotAllowedError";
            throw error;
          },
        },
      });
    } else {
      Object.defineProperty(navigator, "mediaDevices", {
        configurable: true,
        value: {
          getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }),
        },
      });
    }

    class FakeAudioContext {
      sampleRate = 16000;
      destination = {};
      processors: Array<{
        onaudioprocess: ((event: unknown) => void) | null;
        connect: () => void;
        disconnect: () => void;
      }> = [];
      constructor() {
        const list = (win["__audioContexts"] as FakeAudioContext[] | undefined) ?? [];
        list.push(this);
        win["__audioContexts"] = list;
      }
      createMediaStreamSource() {
        return { connect() {}, disconnect() {} };
      }
      createScriptProcessor() {
        const processor = {
          onaudioprocess: null as ((event: unknown) => void) | null,
          connect() {},
          disconnect() {},
        };
        this.processors.push(processor);
        return processor;
      }
      async close() {}
    }
    win["AudioContext"] = FakeAudioContext;
    win["webkitAudioContext"] = FakeAudioContext;
  }, options);
}

async function openApp(page: Page) {
  const wakeStatus = page.waitForResponse(
    (r) => r.url().endsWith("/api/voice/wake-word") && r.request().method() === "GET",
  );
  await page.goto(APP_URL);
  // Espera a hidratação: o estado da Wake Word chega do servidor e o React
  // já está com os efeitos ligados quando o botão aparece.
  await wakeStatus;
  await page.waitForTimeout(300);
}

async function mockApi(page: Page) {
  await page.route(`${API}/api/**`, async (route) => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    const json = (body: unknown, status = 200) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(body),
      });

    if (url.pathname === "/api/sessions" && method === "GET") {
      return json({ sessions: [] });
    }
    if (url.pathname.startsWith("/api/sessions/") && method === "GET") {
      return json({ messages: [] });
    }
    if (url.pathname === "/api/voice/wake-word" && method === "GET") {
      return json({ available: true, listening: false, phrase: "jarvis" });
    }
    if (url.pathname === "/api/voice/wake-word" && method === "POST") {
      const body = route.request().postDataJSON() as { enabled?: boolean };
      return json({ enabled: Boolean(body.enabled) });
    }
    if (url.pathname === "/api/voice/speak") {
      return route.fulfill({ status: 503, body: "sem TTS" });
    }
    return json({});
  });
}

async function mockChatSocket(page: Page, received: Array<Record<string, unknown>>) {
  let socket: { send: (data: string) => void } | null = null;
  await page.routeWebSocket(CHAT_WS, (ws) => {
    socket = ws;
    ws.send(JSON.stringify({ v: 1, type: "hello", protocol: 1 }));
    ws.onMessage((data) => {
      const message = JSON.parse(String(data)) as Record<string, unknown>;
      received.push(message);
      if (message["type"] === "audio_start") {
        ws.send(JSON.stringify({ v: 1, type: "state", value: "listening" }));
      }
    });
  });
  return {
    send: (message: Record<string, unknown>) => {
      socket?.send(JSON.stringify({ v: 1, ...message }));
    },
  };
}

/**
 * Simula o servidor de escuta da Wake Word: guarda as conexões e responde
 * `wake` no primeiro bloco de áudio recebido.
 */
async function mockVoiceSocket(page: Page, wakeOnAudio = true) {
  let sockets = 0;
  let audio = 0;
  await page.routeWebSocket(VOICE_WS, (ws) => {
    sockets += 1;
    ws.send(JSON.stringify({ v: 1, type: "hello", protocol: 1 }));
    ws.onMessage((data) => {
      const message = JSON.parse(String(data)) as Record<string, unknown>;
      if (message["type"] !== "audio") return;
      audio += 1;
      if (wakeOnAudio && audio === 1) {
        ws.send(JSON.stringify({ v: 1, type: "wake", phrase: "jarvis" }));
      }
    });
  });
  return {
    sockets: () => sockets,
    audioCount: () => audio,
  };
}

/** Simula o reconhecimento do navegador ouvindo um texto. */
async function speakToBrowser(page: Page, text: string) {
  await page.evaluate((said) => {
    const list = (
      window as unknown as {
        __recognitions?: Array<{ onresult?: (event: unknown) => void }>;
      }
    ).__recognitions;
    list?.at(-1)?.onresult?.({
      resultIndex: 0,
      results: [{ isFinal: true, 0: { transcript: said } }],
    });
  }, text);
}

/** Quantos reconhecedores do navegador foram iniciados até agora. */
async function recCount(page: Page) {
  return page.evaluate(
    () =>
      (window as unknown as { __recognitions?: unknown[] }).__recognitions
        ?.length ?? 0,
  );
}

/** Simula uma falha do reconhecimento do navegador. */
async function failBrowserWake(page: Page, code: string) {
  await page.evaluate((error) => {
    const list = (
      window as unknown as {
        __recognitions?: Array<{ onerror?: (event: { error?: string }) => void }>;
      }
    ).__recognitions;
    list?.at(-1)?.onerror?.({ error });
  }, code);
}

/** Entrega um bloco de 3200 amostras ao microfone falso atual. */
async function emitAudio(page: Page) {
  await page.evaluate(() => {
    const contexts = (
      window as unknown as {
        __audioContexts?: Array<{
          processors: Array<{ onaudioprocess: ((e: unknown) => void) | null }>;
        }>;
      }
    ).__audioContexts;
    const processor = contexts?.at(-1)?.processors.at(-1);
    processor?.onaudioprocess?.({
      inputBuffer: { getChannelData: () => new Float32Array(3200).fill(0.1) },
    });
  });
}

test("WAKE WORD liga a escuta no servidor, ouve Jarvis, captura o comando e rearma", async ({
  page,
}) => {
  await installFakes(page);
  await mockApi(page);
  const chatReceived: Array<Record<string, unknown>> = [];
  const chat = await mockChatSocket(page, chatReceived);
  const voice = await mockVoiceSocket(page);

  await openApp(page);
  await expect(page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ })).toBeVisible();

  await page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ }).click();
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();
  await expect.poll(() => voice.sockets()).toBeGreaterThanOrEqual(1);

  // A pré-escuta começa sem nenhum clique em FALAR: envia áudio a /ws/voice.
  await emitAudio(page);
  await expect.poll(() => voice.audioCount()).toBeGreaterThanOrEqual(1);

  // O evento `wake` do servidor faz o app responder em voz e abrir a captura.
  await expect(page.getByText("Sim, Halison?").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /OUVINDO/ })).toBeVisible();
  expect(chatReceived.some((m) => m["type"] === "audio_start")).toBe(true);

  // O fim da captura do comando envia audio_end; o servidor simulado responde.
  await page.getByRole("button", { name: /OUVINDO/ }).click();
  await chat.send({ type: "transcript", text: "que horas são" });
  await chat.send({ type: "state", value: "thinking" });
  await chat.send({ type: "caption", text: "São dez horas.", final: true });
  await chat.send({ type: "state", value: "speaking" });
  await chat.send({ type: "state", value: "idle" });

  // Depois da resposta, a escuta da Wake Word volta sozinha.
  await expect.poll(() => voice.sockets()).toBeGreaterThanOrEqual(2);
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /FALAR/ })).toBeVisible();
  expect(chatReceived.some((m) => m["type"] === "audio_end")).toBe(true);
});

test("WAKE WORD ouve Jarvis no próprio navegador, sem usar o servidor", async ({ page }) => {
  await installFakes(page, { browserWake: true });
  await mockApi(page);
  const chatReceived: Array<Record<string, unknown>> = [];
  const chat = await mockChatSocket(page, chatReceived);
  const voice = await mockVoiceSocket(page);

  await openApp(page);
  await page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ }).click();
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();
  await expect.poll(() => recCount(page)).toBeGreaterThanOrEqual(1);

  // O navegador ouve "Jarvis": responde em voz e abre a captura do comando.
  await speakToBrowser(page, "ei jarvis");
  await expect(page.getByText("Sim, Halison?").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /OUVINDO/ })).toBeVisible();
  expect(chatReceived.some((m) => m["type"] === "audio_start")).toBe(true);

  // O caminho do servidor não foi usado.
  expect(voice.sockets()).toBe(0);
  expect(voice.audioCount()).toBe(0);
  await chat.send({ type: "state", value: "idle" });
});

test("se o reconhecimento do navegador falhar, a Wake Word usa o servidor", async ({
  page,
}) => {
  await installFakes(page, { browserWake: true });
  await mockApi(page);
  const chatReceived: Array<Record<string, unknown>> = [];
  await mockChatSocket(page, chatReceived);
  const voice = await mockVoiceSocket(page);

  await openApp(page);
  await page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ }).click();
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();
  await expect.poll(() => recCount(page)).toBeGreaterThanOrEqual(1);

  // O navegador não consegue reconhecer: o app passa para a escuta do servidor.
  await failBrowserWake(page, "network");
  await expect.poll(() => voice.sockets()).toBeGreaterThanOrEqual(1);
  await emitAudio(page);
  await expect.poll(() => voice.audioCount()).toBeGreaterThanOrEqual(1);
  await expect(page.getByText("Sim, Halison?").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /OUVINDO/ })).toBeVisible();
});

test("a Wake Word do navegador pausa durante a fala do Jarvis", async ({ page }) => {
  await installFakes(page, { browserWake: true, browserTts: true });
  await mockApi(page);
  const chat = await mockChatSocket(page, []);

  await openApp(page);
  await page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ }).click();
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();
  await expect.poll(() => recCount(page)).toBeGreaterThanOrEqual(1);

  // Ativa a Wake Word e abre a captura do comando.
  await speakToBrowser(page, "jarvis");
  await expect(page.getByRole("button", { name: /OUVINDO/ })).toBeVisible();
  await page.getByRole("button", { name: /OUVINDO/ }).click();

  // O Jarvis responde com a própria palavra "Jarvis" no texto.
  await chat.send({ type: "transcript", text: "oi" });
  await chat.send({ type: "state", value: "thinking" });
  await chat.send({ type: "caption", text: "Jarvis aqui.", final: true });
  await chat.send({ type: "state", value: "speaking" });
  await expect(page.getByText("Jarvis aqui.").first()).toBeVisible();

  // Durante a fala, a escuta fica pausada e não reage à própria resposta.
  const during = await recCount(page);
  await speakToBrowser(page, "jarvis");
  await page.waitForTimeout(150);
  expect(await recCount(page)).toBe(during);
  await expect(page.getByRole("button", { name: /OUVINDO/ })).toHaveCount(0);

  // Depois da fala, a escuta volta e aceita a palavra de novo.
  await chat.send({ type: "state", value: "idle" });
  await expect.poll(() => recCount(page)).toBeGreaterThan(during);
  await speakToBrowser(page, "jarvis");
  await expect(page.getByRole("button", { name: /OUVINDO/ })).toBeVisible();
});

test("clicar de novo desliga a Wake Word e para o envio de áudio", async ({ page }) => {
  await installFakes(page);
  await mockApi(page);
  await mockChatSocket(page, []);
  const voice = await mockVoiceSocket(page, false);

  await openApp(page);
  await page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ }).click();
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();
  await expect.poll(() => voice.sockets()).toBeGreaterThanOrEqual(1);

  await page.getByRole("button", { name: /WAKE WORD: LIGADA/ }).click();
  await expect(page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ })).toBeVisible();

  // Depois de desligar, nenhum bloco novo chega ao servidor.
  const before = voice.audioCount();
  await page.waitForTimeout(200);
  await emitAudio(page);
  await page.waitForTimeout(200);
  expect(voice.audioCount()).toBe(before);
});

test("permissão negada de microfone mostra aviso e deixa a Wake Word desligada", async ({
  page,
}) => {
  await installFakes(page, { micDenied: true });
  await mockApi(page);
  await mockChatSocket(page, []);

  await openApp(page);
  await page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ }).click();

  await expect(page.getByRole("alert")).toContainText("bloqueou o microfone");
  await expect(page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ })).toBeVisible();
});
