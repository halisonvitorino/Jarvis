import { expect, test, type Page } from "@playwright/test";

const APP_URL = "http://127.0.0.1:8080/";
const API = "http://127.0.0.1:8001";
const CHAT_WS = "ws://127.0.0.1:8001/ws/chat";
const VOICE_WS = "ws://127.0.0.1:8001/ws/voice";

/**
 * Instala microfone, AudioContext e Audio falsos.
 *
 * O `Audio` falso avisa `onplay` logo depois de `play()`. Assim o estado
 * `speaking` chega como no navegador real, sem tocar som.
 */
async function installFakes(page: Page) {
  await page.addInitScript(() => {
    const win = window as unknown as Record<string, unknown>;
    const state = {
      audios: [] as Array<{ paused: boolean; play: () => Promise<void>; pause: () => void }>,
    };
    win["__voice"] = state;

    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }),
      },
    });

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

    class FakeAudio {
      src: string;
      onplay: (() => void) | null = null;
      onended: (() => void) | null = null;
      paused = false;
      constructor(src: string) {
        this.src = src;
        state.audios.push(this);
      }
      play() {
        setTimeout(() => this.onplay?.(), 0);
        // O primeiro áudio fica tocando até ser interrompido; os seguintes
        // (a resposta "Sim, Halison?") terminam sozinhos.
        if (state.audios.length > 1) {
          setTimeout(() => {
            if (!this.paused) this.onended?.();
          }, 100);
        }
        return Promise.resolve();
      }
      pause() {
        this.paused = true;
      }
    }
    win["Audio"] = FakeAudio;
  });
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

async function openApp(page: Page) {
  const wakeStatus = page.waitForResponse(
    (r) => r.url().endsWith("/api/voice/wake-word") && r.request().method() === "GET",
  );
  await page.goto(APP_URL);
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
    if (url.pathname === "/api/voice/speak" && method === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "audio/wav",
        body: "RIFF-fake-wav",
      });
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

test("dizer Jarvis durante a fala interrompe a resposta e abre a captura", async ({
  page,
}) => {
  await installFakes(page);
  await mockApi(page);
  const chatReceived: Array<Record<string, unknown>> = [];
  const chat = await mockChatSocket(page, chatReceived);
  let voiceAudio = 0;
  await page.routeWebSocket(VOICE_WS, (ws) => {
    ws.send(JSON.stringify({ v: 1, type: "hello", protocol: 1 }));
    ws.onMessage((data) => {
      const message = JSON.parse(String(data)) as Record<string, unknown>;
      if (message["type"] === "audio") {
        voiceAudio += 1;
        ws.send(JSON.stringify({ v: 1, type: "wake", phrase: "jarvis" }));
      }
    });
  });

  await openApp(page);
  await page.getByRole("button", { name: /WAKE WORD: DESLIGADA/ }).click();
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();

  // A resposta chega e o áudio começa a tocar: estado Falando.
  await chat.send({ type: "caption", text: "Uma resposta longa.", final: true });
  await expect(page.getByRole("button", { name: /WAKE WORD: LIGADA/ })).toBeVisible();
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          (window as unknown as { __voice: { audios: unknown[] } }).__voice.audios
            .length,
      ),
    )
    .toBeGreaterThanOrEqual(1);

  // Com o estado speaking, a escuta da Wake Word continua ativa no servidor.
  // O socket é recriado ao entrar em speaking: só envia áudio quando a nova
  // captura estiver pronta.
  await expect
    .poll(
      async () => {
        await emitAudio(page);
        return voiceAudio;
      },
      { timeout: 15000 },
    )
    .toBeGreaterThanOrEqual(1);

  await expect(page.getByText("Sim, Halison?").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /OUVINDO/ })).toBeVisible();
  expect(chatReceived.some((m) => m["type"] === "audio_start")).toBe(true);
  const paused = await page.evaluate(
    () =>
      (
        window as unknown as {
          __voice: { audios: Array<{ paused: boolean }> };
        }
      ).__voice.audios[0]?.paused,
  );
  expect(paused).toBe(true);
});

test("FALAR durante a fala cala o JARVIS e começa a captura", async ({ page }) => {
  await installFakes(page);
  await mockApi(page);
  const chatReceived: Array<Record<string, unknown>> = [];
  const chat = await mockChatSocket(page, chatReceived);

  await openApp(page);
  await chat.send({ type: "caption", text: "Outra resposta longa.", final: true });
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          (window as unknown as { __voice: { audios: Array<{ paused: boolean }> } })
            .__voice.audios.length,
      ),
    )
    .toBeGreaterThanOrEqual(1);
  await expect(page.getByText("Falando").first()).toBeVisible();

  await page.getByRole("button", { name: /FALAR/ }).click();

  await expect(page.getByRole("button", { name: /OUVINDO/ })).toBeVisible();
  expect(chatReceived.some((m) => m["type"] === "audio_start")).toBe(true);
  const paused = await page.evaluate(
    () =>
      (
        window as unknown as {
          __voice: { audios: Array<{ paused: boolean }> };
        }
      ).__voice.audios[0]?.paused,
  );
  expect(paused).toBe(true);
});
