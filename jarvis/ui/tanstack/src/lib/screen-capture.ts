/**
 * Captura real de tela, janela ou aba pelo seletor nativo do navegador.
 *
 * O primeiro quadro vira uma imagem PNG estática e todas as faixas de mídia
 * são encerradas antes de devolver o resultado. Nada é gravado em disco.
 */

export type CaptureFrameSuccess = {
  ok: true;
  image: string;
  width: number;
  height: number;
};
export type CaptureFrameError = {
  ok: false;
  code: "unsupported" | "cancelled" | "failed";
  message: string;
};
export type CaptureFrameResult = CaptureFrameSuccess | CaptureFrameError;

type DisplayMediaLike = {
  getDisplayMedia?: (constraints?: MediaStreamConstraints) => Promise<MediaStream>;
};

function errorName(error: unknown): string {
  if (typeof error === "object" && error !== null && "name" in error) {
    const name = (error as { name?: unknown }).name;
    if (typeof name === "string") return name;
  }
  return "";
}

/** Traduz o erro do seletor nativo em uma mensagem clara para o usuário. */
export function captureErrorMessage(error: unknown): CaptureFrameError {
  const name = errorName(error);
  if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "AbortError") {
    return {
      ok: false,
      code: "cancelled",
      message: "Captura cancelada ou permissão negada. Nada foi compartilhado.",
    };
  }
  if (name === "NotFoundError" || name === "NotReadableError" || name === "NotSupportedError") {
    return {
      ok: false,
      code: "failed",
      message: "Nenhuma tela disponível para captura. Verifique o dispositivo e tente de novo.",
    };
  }
  return {
    ok: false,
    code: "failed",
    message: "Não foi possível capturar a tela. Tente de novo.",
  };
}

/** Pede a captura ao navegador e transforma o primeiro quadro em data URL PNG. */
export async function captureScreenFrame(
  media: DisplayMediaLike | undefined = (navigator as unknown as { mediaDevices?: DisplayMediaLike })
    .mediaDevices,
): Promise<CaptureFrameResult> {
  if (!media || typeof media.getDisplayMedia !== "function") {
    return {
      ok: false,
      code: "unsupported",
      message:
        "Este navegador não permite capturar a tela. Use uma versão atual do Chrome, Edge ou Firefox.",
    };
  }
  let stream: MediaStream | null = null;
  try {
    stream = await media.getDisplayMedia({ video: true, audio: false });
    const track = stream.getVideoTracks()[0];
    if (!track) throw new Error("sem trilha de vídeo");
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.srcObject = stream;
    await waitForVideoFrame(video);
    const width = video.videoWidth;
    const height = video.videoHeight;
    if (width < 1 || height < 1) throw new Error("quadro vazio");
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("sem canvas");
    ctx.drawImage(video, 0, 0, width, height);
    const image = canvas.toDataURL("image/png");
    return { ok: true, image, width, height };
  } catch (error) {
    return captureErrorMessage(error);
  } finally {
    // Encerra o compartilhamento assim que o quadro foi obtido.
    if (stream) {
      for (const track of stream.getTracks()) {
        try {
          track.stop();
        } catch {
          // faixa já encerrada
        }
      }
    }
  }
}

export type MonitorInfo = {
  index: number;
  left: number;
  top: number;
  width: number;
  height: number;
  primary: boolean;
};
export type MonitorList = {
  available: boolean;
  count: number;
  monitors: MonitorInfo[];
  combined: { left: number; top: number; width: number; height: number } | null;
};

/** Lista os monitores que o servidor consegue capturar. */
export async function listMonitors(
  baseUrl: string,
  fetchImpl: typeof fetch = fetch,
): Promise<MonitorList> {
  const empty: MonitorList = { available: false, count: 0, monitors: [], combined: null };
  try {
    const response = await fetchImpl(`${baseUrl}/api/vision/monitors`, {
      credentials: "omit",
    });
    if (!response.ok) return empty;
    const body = (await response.json()) as Partial<MonitorList>;
    if (!body.available || !Array.isArray(body.monitors)) return empty;
    return {
      available: true,
      count: body.monitors.length,
      monitors: body.monitors,
      combined: body.combined ?? null,
    };
  } catch {
    return empty;
  }
}

async function responseErrorMessage(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { message?: unknown };
    if (typeof body.message === "string" && body.message.trim()) return body.message;
  } catch {
    // corpo sem JSON: usa a mensagem padrão
  }
  return fallback;
}

/** Captura um monitor do servidor (0 = todos os monitores combinados). */
export async function captureMonitorFrame(
  baseUrl: string,
  monitor: number,
  fetchImpl: typeof fetch = fetch,
): Promise<CaptureFrameResult> {
  try {
    const response = await fetchImpl(`${baseUrl}/api/vision/capture`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ monitor, confirm: true }),
      credentials: "omit",
    });
    if (!response.ok) {
      return {
        ok: false,
        code: "failed",
        message: await responseErrorMessage(
          response,
          "Não foi possível capturar o monitor. Tente de novo.",
        ),
      };
    }
    const body = (await response.json()) as {
      image?: unknown;
      width?: unknown;
      height?: unknown;
    };
    if (
      typeof body.image !== "string" ||
      typeof body.width !== "number" ||
      typeof body.height !== "number"
    ) {
      return { ok: false, code: "failed", message: "O servidor devolveu uma captura inválida." };
    }
    return {
      ok: true,
      image: `data:image/png;base64,${body.image}`,
      width: body.width,
      height: body.height,
    };
  } catch {
    return {
      ok: false,
      code: "failed",
      message: "Não foi possível falar com o servidor para capturar a tela.",
    };
  }
}

function waitForVideoFrame(video: HTMLVideoElement): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    let done = false;
    const finish = (fn: () => void) => {
      if (done) return;
      done = true;
      window.clearTimeout(timer);
      video.onloadeddata = null;
      video.onerror = null;
      fn();
    };
    const timer = window.setTimeout(() => {
      finish(() => {
        if (video.videoWidth > 0 && video.videoHeight > 0) resolve();
        else reject(new Error("tempo esgotado"));
      });
    }, 4000);
    video.onloadeddata = () => {
      const play = video.play();
      if (play && typeof play.then === "function") {
        play
          .then(() => {
            requestAnimationFrame(() => finish(resolve));
          })
          .catch((error) => finish(() => reject(error)));
      } else {
        requestAnimationFrame(() => finish(resolve));
      }
    };
    video.onerror = () => finish(() => reject(new Error("vídeo indisponível")));
    if (video.readyState >= 2) video.onloadeddata?.(new Event("loadeddata"));
  });
}
