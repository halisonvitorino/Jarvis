/**
 * Lógica do editor de captura: recorte por alças, anotações e render final.
 *
 * As funções de geometria são puras e testáveis sem canvas. A renderização
 * usa apenas APIs do navegador (Canvas 2D) e nunca sai do cliente.
 */

export type Point = { x: number; y: number };
export type Rect = { x: number; y: number; width: number; height: number };

export type ResizeHandle = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";
export const RESIZE_HANDLES: readonly ResizeHandle[] = [
  "nw",
  "n",
  "ne",
  "e",
  "se",
  "s",
  "sw",
  "w",
];

export const MIN_CROP_SIZE = 24;
/** Limite de passos guardados para desfazer. */
export const MAX_HISTORY_STEPS = 50;

/** Limita um valor ao intervalo [min, max]. */
export function clamp(value: number, min: number, max: number): number {
  if (max < min) return max;
  return Math.min(max, Math.max(min, value));
}

/** Retângulo normalizado com origem no canto superior esquerdo. */
export function normalizeRect(a: Point, b: Point): Rect {
  return {
    x: Math.min(a.x, b.x),
    y: Math.min(a.y, b.y),
    width: Math.abs(b.x - a.x),
    height: Math.abs(b.y - a.y),
  };
}

/** Mantém o retângulo dentro dos limites da imagem. */
export function clampRect(rect: Rect, boundsW: number, boundsH: number): Rect {
  const width = clamp(rect.width, 0, boundsW);
  const height = clamp(rect.height, 0, boundsH);
  return {
    x: clamp(rect.x, 0, boundsW - width),
    y: clamp(rect.y, 0, boundsH - height),
    width,
    height,
  };
}

/**
 * Recorte criado por arrasto entre `start` e `end`.
 *
 * Garante o tamanho mínimo (quando a imagem permite) e nunca sai da imagem.
 */
export function dragRect(
  start: Point,
  end: Point,
  boundsW: number,
  boundsH: number,
  minSize: number = MIN_CROP_SIZE,
): Rect {
  const minW = Math.min(minSize, boundsW);
  const minH = Math.min(minSize, boundsH);
  let rect = normalizeRect(start, end);
  if (rect.width < minW) {
    const x = end.x >= start.x ? clamp(start.x, 0, boundsW - minW) : clamp(start.x - minW, 0, boundsW - minW);
    rect = { ...rect, x, width: minW };
  }
  if (rect.height < minH) {
    const y = end.y >= start.y ? clamp(start.y, 0, boundsH - minH) : clamp(start.y - minH, 0, boundsH - minH);
    rect = { ...rect, y, height: minH };
  }
  return clampRect(rect, boundsW, boundsH);
}

/** Move o recorte sem mudar o tamanho, mantendo-o dentro da imagem. */
export function moveRect(
  rect: Rect,
  dx: number,
  dy: number,
  boundsW: number,
  boundsH: number,
): Rect {
  const width = clamp(rect.width, 0, boundsW);
  const height = clamp(rect.height, 0, boundsH);
  return {
    x: clamp(rect.x + dx, 0, boundsW - width),
    y: clamp(rect.y + dy, 0, boundsH - height),
    width,
    height,
  };
}

/** Redimensiona o recorte por uma das oito alças, respeitando tamanho mínimo e limites. */
export function resizeRect(
  rect: Rect,
  handle: ResizeHandle,
  pointer: Point,
  boundsW: number,
  boundsH: number,
  minSize: number = MIN_CROP_SIZE,
): Rect {
  const minW = Math.min(minSize, boundsW);
  const minH = Math.min(minSize, boundsH);
  let left = clamp(rect.x, 0, boundsW);
  let top = clamp(rect.y, 0, boundsH);
  let right = clamp(rect.x + rect.width, 0, boundsW);
  let bottom = clamp(rect.y + rect.height, 0, boundsH);
  if (right - left < minW) right = Math.min(boundsW, left + minW);
  if (bottom - top < minH) bottom = Math.min(boundsH, top + minH);

  const px = clamp(pointer.x, 0, boundsW);
  const py = clamp(pointer.y, 0, boundsH);

  if (handle.includes("w")) left = clamp(px, 0, right - minW);
  if (handle.includes("e")) right = clamp(px, left + minW, boundsW);
  if (handle.includes("n")) top = clamp(py, 0, bottom - minH);
  if (handle.includes("s")) bottom = clamp(py, top + minH, boundsH);

  return { x: left, y: top, width: right - left, height: bottom - top };
}

/** Ponto central de cada alça do recorte. */
export function handlePoint(rect: Rect, handle: ResizeHandle): Point {
  const cx = rect.x + rect.width / 2;
  const cy = rect.y + rect.height / 2;
  const right = rect.x + rect.width;
  const bottom = rect.y + rect.height;
  if (handle === "nw") return { x: rect.x, y: rect.y };
  if (handle === "n") return { x: cx, y: rect.y };
  if (handle === "ne") return { x: right, y: rect.y };
  if (handle === "e") return { x: right, y: cy };
  if (handle === "se") return { x: right, y: bottom };
  if (handle === "s") return { x: cx, y: bottom };
  if (handle === "sw") return { x: rect.x, y: bottom };
  return { x: rect.x, y: cy };
}

/** Devolve a alça mais próxima do ponto dentro da tolerância, ou null. */
export function handleAt(
  point: Point,
  rect: Rect,
  tolerance: number,
): ResizeHandle | null {
  let best: ResizeHandle | null = null;
  let bestDist = tolerance;
  for (const handle of RESIZE_HANDLES) {
    const hp = handlePoint(rect, handle);
    const dist = Math.hypot(point.x - hp.x, point.y - hp.y);
    if (dist <= bestDist) {
      bestDist = dist;
      best = handle;
    }
  }
  return best;
}

/** Indica se o ponto está dentro do retângulo (bordas incluídas). */
export function pointInRect(point: Point, rect: Rect): boolean {
  return (
    point.x >= rect.x &&
    point.x <= rect.x + rect.width &&
    point.y >= rect.y &&
    point.y <= rect.y + rect.height
  );
}

/** Recorte inicial padrão: área central com margem de 10%. */
export function initialCrop(width: number, height: number): Rect {
  const marginX = Math.round(width * 0.1);
  const marginY = Math.round(height * 0.1);
  return clampRect(
    {
      x: marginX,
      y: marginY,
      width: Math.max(1, width - marginX * 2),
      height: Math.max(1, height - marginY * 2),
    },
    width,
    height,
  );
}

export type PenAnnotation = {
  id: string;
  type: "pen";
  color: string;
  width: number;
  points: Point[];
};
export type ArrowAnnotation = {
  id: string;
  type: "arrow";
  color: string;
  width: number;
  from: Point;
  to: Point;
};
export type RectAnnotation = {
  id: string;
  type: "rect";
  color: string;
  width: number;
  from: Point;
  to: Point;
};
export type BlurAnnotation = {
  id: string;
  type: "blur";
  from: Point;
  to: Point;
};
export type TextAnnotation = {
  id: string;
  type: "text";
  color: string;
  text: string;
  fontSize: number;
  at: Point;
};
export type Annotation =
  | PenAnnotation
  | ArrowAnnotation
  | RectAnnotation
  | BlurAnnotation
  | TextAnnotation;

export type EditorTool = "select" | "pen" | "arrow" | "rect" | "blur" | "text";

const FONT_FAMILY = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

function roundRectPath(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number,
) {
  const r = Math.min(radius, width / 2, height / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + width - r, y);
  ctx.quadraticCurveTo(x + width, y, x + width, y + r);
  ctx.lineTo(x + width, y + height - r);
  ctx.quadraticCurveTo(x + width, y + height, x + width - r, y + height);
  ctx.lineTo(x + r, y + height);
  ctx.quadraticCurveTo(x, y + height, x, y + height - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

/** Pixeliza a região do desfoque, lendo o que já está desenhado no canvas. */
function drawPixelated(
  ctx: CanvasRenderingContext2D,
  from: Point,
  to: Point,
) {
  const boundsW = ctx.canvas.width;
  const boundsH = ctx.canvas.height;
  if (boundsW < 1 || boundsH < 1) return;
  const rect = clampRect(normalizeRect(from, to), boundsW, boundsH);
  const rx = Math.floor(rect.x);
  const ry = Math.floor(rect.y);
  const rw = Math.floor(rect.width);
  const rh = Math.floor(rect.height);
  if (rw < 2 || rh < 2) return;
  const block = Math.max(6, Math.round(Math.min(rw, rh) / 14));
  const cols = Math.max(1, Math.ceil(rw / block));
  const rows = Math.max(1, Math.ceil(rh / block));
  const small = document.createElement("canvas");
  small.width = cols;
  small.height = rows;
  const sctx = small.getContext("2d");
  if (!sctx) return;
  sctx.imageSmoothingEnabled = true;
  sctx.drawImage(ctx.canvas, rx, ry, rw, rh, 0, 0, cols, rows);
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(small, 0, 0, cols, rows, rx, ry, rw, rh);
  ctx.restore();
}

/** Desenha uma anotação sobre o contexto atual. */
export function drawAnnotation(
  ctx: CanvasRenderingContext2D,
  annotation: Annotation,
) {
  ctx.save();
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  if (annotation.type === "pen") {
    const points = annotation.points;
    if (points.length === 0) {
      ctx.restore();
      return;
    }
    ctx.strokeStyle = annotation.color;
    ctx.fillStyle = annotation.color;
    ctx.lineWidth = annotation.width;
    if (points.length === 1) {
      const p = points[0]!;
      ctx.beginPath();
      ctx.arc(p.x, p.y, annotation.width / 2, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.moveTo(points[0]!.x, points[0]!.y);
      for (let i = 1; i < points.length; i += 1) {
        ctx.lineTo(points[i]!.x, points[i]!.y);
      }
      ctx.stroke();
    }
  } else if (annotation.type === "arrow") {
    const { from, to, color, width } = annotation;
    const angle = Math.atan2(to.y - from.y, to.x - from.x);
    const head = Math.max(10, width * 3.5);
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(from.x, from.y);
    ctx.lineTo(to.x, to.y);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(to.x, to.y);
    ctx.lineTo(to.x - head * Math.cos(angle - Math.PI / 6), to.y - head * Math.sin(angle - Math.PI / 6));
    ctx.lineTo(to.x - head * Math.cos(angle + Math.PI / 6), to.y - head * Math.sin(angle + Math.PI / 6));
    ctx.closePath();
    ctx.fill();
  } else if (annotation.type === "rect") {
    const rect = normalizeRect(annotation.from, annotation.to);
    ctx.strokeStyle = annotation.color;
    ctx.lineWidth = annotation.width;
    ctx.strokeRect(rect.x, rect.y, rect.width, rect.height);
  } else if (annotation.type === "blur") {
    drawPixelated(ctx, annotation.from, annotation.to);
  } else {
    const fontSize = Math.max(12, annotation.fontSize);
    ctx.font = `600 ${fontSize}px ${FONT_FAMILY}`;
    ctx.textBaseline = "top";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(8, 9, 15, 0.85)";
    ctx.lineWidth = Math.max(2, fontSize / 7);
    ctx.strokeText(annotation.text, annotation.at.x, annotation.at.y);
    ctx.fillStyle = annotation.color;
    ctx.fillText(annotation.text, annotation.at.x, annotation.at.y);
  }
  ctx.restore();
}

/** Desenha todas as anotações na ordem em que foram criadas. */
export function drawAnnotations(
  ctx: CanvasRenderingContext2D,
  annotations: readonly Annotation[],
) {
  for (const annotation of annotations) drawAnnotation(ctx, annotation);
}

/** Desenha o fundo escurecido, a moldura, as alças e o indicador de tamanho do recorte. */
export function drawCropOverlay(
  ctx: CanvasRenderingContext2D,
  crop: Rect,
  boundsW: number,
  boundsH: number,
  scale: number,
) {
  const s = scale > 0 ? scale : 1;
  const cropRect = clampRect(crop, boundsW, boundsH);
  const { x, y, width, height } = cropRect;

  ctx.save();
  // Fundo externo escurecido.
  ctx.fillStyle = "rgba(5, 6, 12, 0.64)";
  ctx.fillRect(0, 0, boundsW, y);
  ctx.fillRect(0, y + height, boundsW, Math.max(0, boundsH - y - height));
  ctx.fillRect(0, y, x, height);
  ctx.fillRect(x + width, y, Math.max(0, boundsW - x - width), height);

  // Moldura em azul-violeta.
  ctx.strokeStyle = "#8b7bff";
  ctx.lineWidth = Math.max(1, 2 / s);
  ctx.strokeRect(x, y, width, height);

  // Grade de terços discreta.
  ctx.strokeStyle = "rgba(139, 123, 255, 0.35)";
  ctx.lineWidth = Math.max(1, 1 / s);
  for (const third of [1, 2]) {
    const lx = x + (width * third) / 3;
    const ly = y + (height * third) / 3;
    ctx.beginPath();
    ctx.moveTo(lx, y);
    ctx.lineTo(lx, y + height);
    ctx.moveTo(x, ly);
    ctx.lineTo(x + width, ly);
    ctx.stroke();
  }

  // Oito alças.
  const handleSize = Math.max(6, 10 / s);
  for (const handle of RESIZE_HANDLES) {
    const hp = handlePoint(cropRect, handle);
    const hx = hp.x - handleSize / 2;
    const hy = hp.y - handleSize / 2;
    ctx.fillStyle = "#f5f3ff";
    ctx.strokeStyle = "#8b7bff";
    ctx.lineWidth = Math.max(1, 1.5 / s);
    ctx.beginPath();
    ctx.rect(hx, hy, handleSize, handleSize);
    ctx.fill();
    ctx.stroke();
  }

  // Indicador de largura × altura em pixels.
  const fontSize = Math.max(10, 12 / s);
  ctx.font = `600 ${fontSize}px ${FONT_FAMILY}`;
  const label = `${Math.round(width)} × ${Math.round(height)} px`;
  const textW = ctx.measureText(label).width;
  const padX = 8 / s;
  const padY = 5 / s;
  const badgeW = textW + padX * 2;
  const badgeH = fontSize + padY * 2;
  let bx = clamp(x, 0, Math.max(0, boundsW - badgeW));
  let by = y - badgeH - 4 / s;
  if (by < 0) by = clamp(y + 4 / s, 0, Math.max(0, boundsH - badgeH));
  ctx.fillStyle = "rgba(12, 13, 20, 0.92)";
  ctx.strokeStyle = "rgba(139, 123, 255, 0.6)";
  ctx.lineWidth = Math.max(1, 1 / s);
  roundRectPath(ctx, bx, by, badgeW, badgeH, 5 / s);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#ece9ff";
  ctx.textBaseline = "middle";
  ctx.fillText(label, bx + padX, by + badgeH / 2 + 0.5 / s);
  ctx.restore();
}

export type RasterImage = HTMLImageElement | HTMLCanvasElement;

/**
 * Gera o PNG final: imagem + anotações na resolução original e, se houver
 * recorte, apenas a região escolhida.
 */
export function renderResult(
  image: RasterImage,
  width: number,
  height: number,
  annotations: readonly Annotation[],
  crop: Rect | null,
): HTMLCanvasElement {
  const full = document.createElement("canvas");
  full.width = Math.max(1, Math.round(width));
  full.height = Math.max(1, Math.round(height));
  const ctx = full.getContext("2d");
  if (ctx) {
    ctx.drawImage(image, 0, 0, full.width, full.height);
    drawAnnotations(ctx, annotations);
  }
  if (!crop) return full;
  const clamped = clampRect(crop, full.width, full.height);
  if (
    clamped.x === 0 &&
    clamped.y === 0 &&
    clamped.width === full.width &&
    clamped.height === full.height
  ) {
    return full;
  }
  const out = document.createElement("canvas");
  out.width = Math.max(1, Math.round(clamped.width));
  out.height = Math.max(1, Math.round(clamped.height));
  const octx = out.getContext("2d");
  if (octx) {
    octx.drawImage(
      full,
      clamped.x,
      clamped.y,
      clamped.width,
      clamped.height,
      0,
      0,
      out.width,
      out.height,
    );
  }
  return out;
}
