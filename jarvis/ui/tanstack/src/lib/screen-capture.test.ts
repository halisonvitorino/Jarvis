import { describe, expect, it } from "vitest";
import {
  captureErrorMessage,
  captureMonitorFrame,
  captureScreenFrame,
  listMonitors,
} from "./screen-capture";

describe("captura de tela pelo navegador", () => {
  it("pede captura a navegador sem suporte com mensagem clara", async () => {
    const result = await captureScreenFrame(undefined);
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.code).toBe("unsupported");
      expect(result.message).toMatch(/navegador/i);
    }
  });

  it("trata cancelamento e permissão negada sem abrir janela vazia", async () => {
    const result = await captureScreenFrame({
      getDisplayMedia: () => Promise.reject({ name: "NotAllowedError" }),
    });
    expect(result).toEqual({
      ok: false,
      code: "cancelled",
      message: "Captura cancelada ou permissão negada. Nada foi compartilhado.",
    });
  });

  it("traduz falha de dispositivo em mensagem clara", () => {
    const result = captureErrorMessage({ name: "NotFoundError" });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.code).toBe("failed");
      expect(result.message).toMatch(/Nenhuma tela disponível/i);
    }
  });

  it("usa mensagem padrão para erro desconhecido", () => {
    expect(captureErrorMessage(new Error("boom"))).toEqual({
      ok: false,
      code: "failed",
      message: "Não foi possível capturar a tela. Tente de novo.",
    });
  });

  it("lista monitores do servidor", async () => {
    let calledUrl = "";
    const fakeFetch = ((url: string) => {
      calledUrl = url;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            available: true,
            count: 2,
            monitors: [
              { index: 1, left: 0, top: 0, width: 1920, height: 1080, primary: true },
              { index: 2, left: 1920, top: 0, width: 1280, height: 1024, primary: false },
            ],
            combined: { left: 0, top: 0, width: 3200, height: 1080 },
          }),
      });
    }) as unknown as typeof fetch;

    const result = await listMonitors("http://api", fakeFetch);

    expect(calledUrl).toBe("http://api/api/vision/monitors");
    expect(result.available).toBe(true);
    expect(result.count).toBe(2);
    expect(result.combined?.width).toBe(3200);
  });

  it("trata lista de monitores indisponível ou erro de rede", async () => {
    const offline = (() => Promise.reject(new Error("offline"))) as unknown as typeof fetch;
    const refused = (() =>
      Promise.resolve({ ok: false, status: 500 })) as unknown as typeof fetch;

    expect(await listMonitors("http://api", offline)).toEqual({
      available: false,
      count: 0,
      monitors: [],
      combined: null,
    });
    expect((await listMonitors("http://api", refused)).available).toBe(false);
  });

  it("captura monitor do servidor e devolve imagem PNG", async () => {
    let requestBody = "";
    let method = "";
    const fakeFetch = ((_url: string, init?: RequestInit) => {
      method = init?.method ?? "";
      requestBody = String(init?.body ?? "");
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ image: "AAAA", width: 160, height: 90 }),
      });
    }) as unknown as typeof fetch;

    const result = await captureMonitorFrame("http://api", 0, fakeFetch);

    expect(method).toBe("POST");
    expect(JSON.parse(requestBody)).toEqual({ monitor: 0, confirm: true });
    expect(result).toEqual({
      ok: true,
      image: "data:image/png;base64,AAAA",
      width: 160,
      height: 90,
    });
  });

  it("mostra a mensagem do servidor quando a captura é recusada", async () => {
    const fakeFetch = (() =>
      Promise.resolve({
        ok: false,
        status: 403,
        json: () =>
          Promise.resolve({
            error: "capture_disabled",
            message: "A captura de tela está desligada nas configurações.",
          }),
      })) as unknown as typeof fetch;

    const result = await captureMonitorFrame("http://api", 1, fakeFetch);

    expect(result).toEqual({
      ok: false,
      code: "failed",
      message: "A captura de tela está desligada nas configurações.",
    });
  });

  it("trata falha de rede ao capturar monitor", async () => {
    const offline = (() => Promise.reject(new Error("offline"))) as unknown as typeof fetch;

    const result = await captureMonitorFrame("http://api", 1, offline);

    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.message).toMatch(/servidor/i);
  });

  it("encerra as faixas de mídia quando a captura falha", async () => {
    let stopped = false;
    const result = await captureScreenFrame({
      getDisplayMedia: () =>
        Promise.resolve({
          getVideoTracks: () => [],
          getTracks: () => [
            {
              stop: () => {
                stopped = true;
              },
            },
          ],
        } as unknown as MediaStream),
    });
    expect(result.ok).toBe(false);
    expect(stopped).toBe(true);
  });
});
