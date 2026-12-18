import { describe, expect, it } from "vitest";
import { captureErrorMessage, captureScreenFrame } from "./screen-capture";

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
