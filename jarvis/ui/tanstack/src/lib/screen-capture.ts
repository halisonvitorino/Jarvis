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
