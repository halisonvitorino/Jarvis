/**
 * Elementos da página (HTML) com posição na captura de tela.
 *
 * O navegador informa os retângulos dos elementos visíveis da página atual.
 * A posição é convertida de pixels CSS do viewport para pixels da imagem
 * capturada do monitor (escala pelo tamanho da tela).
 */

export type HtmlElement = {
  kind: string;
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
};

export type HtmlRectLike = {
  left: number;
  top: number;
  width: number;
  height: number;
};

export type HtmlNodeLike = {
  tagName?: string;
  innerText?: string;
  textContent?: string | null;
  value?: string;
  placeholder?: string;
  title?: string;
  getAttribute?: (name: string) => string | null;
  getBoundingClientRect?: () => HtmlRectLike;
};

export type HtmlDocumentLike = {
  querySelectorAll: (selector: string) => ArrayLike<HtmlNodeLike>;
};

export type HtmlWindowLike = {
  screenX?: number;
  screenY?: number;
  devicePixelRatio?: number;
  screen?: { width?: number };
};

const MAX_HTML_ELEMENTS = 300;
const SELECTOR =
  "button, a[href], input, textarea, select, h1, h2, h3, h4, h5, h6, [role='button'], [role='link'], [role='textbox']";

function kindOf(node: HtmlNodeLike): string {
  const tag = (node.tagName ?? "").toLowerCase();
  const role = (node.getAttribute?.("role") ?? "").toLowerCase();
  if (tag === "button" || role === "button") return "button";
  if (tag === "a" || role === "link") return "link";
  if (
    tag === "input" ||
    tag === "textarea" ||
    tag === "select" ||
    role === "textbox"
  ) {
    return "input";
  }
  if (/^h[1-6]$/.test(tag)) return "heading";
  return "text";
}

function textOf(node: HtmlNodeLike, kind: string): string {
  const raw =
    node.getAttribute?.("aria-label") ||
    (node.innerText ?? node.textContent ?? "").trim() ||
    node.placeholder ||
    (kind === "input" ? "" : node.value) ||
    node.title ||
    "";
  return raw.replace(/\s+/g, " ").trim().slice(0, 120);
}

/** Converte os elementos visíveis do documento em posições da imagem. */
export function collectHtmlElements(
  doc: HtmlDocumentLike | undefined,
  win: HtmlWindowLike | undefined,
  imageWidth: number,
  imageHeight: number,
): HtmlElement[] {
  if (!doc?.querySelectorAll || imageWidth < 1 || imageHeight < 1) return [];
  const screenWidth =
    win?.screen?.width && win.screen.width > 0
      ? win.screen.width
      : imageWidth / (win?.devicePixelRatio || 1);
  const scale = screenWidth > 0 ? imageWidth / screenWidth : win?.devicePixelRatio || 1;
  const originX = win?.screenX ?? 0;
  const originY = win?.screenY ?? 0;
  const nodes = doc.querySelectorAll(SELECTOR);
  const elements: HtmlElement[] = [];
  for (let index = 0; index < nodes.length; index += 1) {
    if (elements.length >= MAX_HTML_ELEMENTS) break;
    const node = nodes[index];
    if (!node) continue;
    let rect: HtmlRectLike | undefined;
    try {
      rect = node.getBoundingClientRect?.();
    } catch {
      rect = undefined;
    }
    if (!rect || rect.width < 4 || rect.height < 4) continue;
    const left = Math.round((originX + rect.left) * scale);
    const top = Math.round((originY + rect.top) * scale);
    const width = Math.round(rect.width * scale);
    const height = Math.round(rect.height * scale);
    const x = Math.max(0, left);
    const y = Math.max(0, top);
    const right = Math.min(imageWidth, left + width);
    const bottom = Math.min(imageHeight, top + height);
    if (right - x < 4 || bottom - y < 4) continue;
    const kind = kindOf(node);
    const text = textOf(node, kind);
    if ((kind === "heading" || kind === "text") && !text) continue;
    elements.push({ kind, text, x, y, width: right - x, height: bottom - y });
  }
  return elements;
}
