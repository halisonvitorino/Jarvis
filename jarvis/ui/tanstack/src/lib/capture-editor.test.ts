import { describe, expect, it } from "vitest";
import {
  MIN_CROP_SIZE,
  clampRect,
  dragRect,
  handleAt,
  handlePoint,
  initialCrop,
  moveRect,
  normalizeRect,
  pointInRect,
  resizeRect,
  type Rect,
} from "./capture-editor";

const base: Rect = { x: 100, y: 100, width: 200, height: 150 };

describe("recorte do editor de captura", () => {
  it("normaliza o retângulo de um arrasto em qualquer direção", () => {
    expect(normalizeRect({ x: 300, y: 250 }, { x: 100, y: 50 })).toEqual({
      x: 100,
      y: 50,
      width: 200,
      height: 200,
    });
  });

  it("mantém o retângulo dentro dos limites da imagem", () => {
    expect(clampRect({ x: -30, y: 900, width: 500, height: 500 }, 400, 300)).toEqual({
      x: 0,
      y: 0,
      width: 400,
      height: 300,
    });
  });

  it("aplica tamanho mínimo no arrasto curto", () => {
    const rect = dragRect({ x: 50, y: 50 }, { x: 52, y: 51 }, 640, 480);
    expect(rect.width).toBeGreaterThanOrEqual(MIN_CROP_SIZE);
    expect(rect.height).toBeGreaterThanOrEqual(MIN_CROP_SIZE);
    expect(rect).toEqual({ x: 50, y: 50, width: MIN_CROP_SIZE, height: MIN_CROP_SIZE });
  });

  it("limita o arrasto nas bordas da imagem", () => {
    const rect = dragRect({ x: 610, y: 450 }, { x: 900, y: 900 }, 640, 480);
    expect(rect.x).toBeGreaterThanOrEqual(0);
    expect(rect.y).toBeGreaterThanOrEqual(0);
    expect(rect.x + rect.width).toBeLessThanOrEqual(640);
    expect(rect.y + rect.height).toBeLessThanOrEqual(480);
    expect(rect.width).toBeGreaterThanOrEqual(MIN_CROP_SIZE);
    expect(rect.height).toBeGreaterThanOrEqual(MIN_CROP_SIZE);
  });

  it("move o recorte sem sair da imagem e sem mudar o tamanho", () => {
    const moved = moveRect(base, -500, 500, 640, 480);
    expect(moved).toEqual({ x: 0, y: 330, width: 200, height: 150 });
    expect(moveRect(base, 1000, -1000, 640, 480)).toEqual({
      x: 440,
      y: 0,
      width: 200,
      height: 150,
    });
  });

  it("redimensiona pelas oito alças e respeita o tamanho mínimo", () => {
    const nw = resizeRect(base, "nw", { x: 50, y: 60 }, 640, 480);
    expect(nw).toEqual({ x: 50, y: 60, width: 250, height: 190 });

    const se = resizeRect(base, "se", { x: 500, y: 500 }, 640, 480);
    expect(se).toEqual({ x: 100, y: 100, width: 400, height: 380 });

    const e = resizeRect(base, "e", { x: 50, y: 0 }, 640, 480);
    expect(e.width).toBe(MIN_CROP_SIZE);
    expect(e.x).toBe(100);

    const n = resizeRect(base, "n", { x: 0, y: 999 }, 640, 480);
    expect(n.height).toBe(MIN_CROP_SIZE);
    expect(n.y + n.height).toBe(250);

    const w = resizeRect(base, "w", { x: 999, y: 0 }, 640, 480);
    expect(w.width).toBe(MIN_CROP_SIZE);
    expect(w.x + w.width).toBe(300);
  });

  it("redimensiona pelas alças de canto e de lado opostas", () => {
    const ne = resizeRect(base, "ne", { x: 350, y: 40 }, 640, 480);
    expect(ne).toEqual({ x: 100, y: 40, width: 250, height: 210 });

    const sw = resizeRect(base, "sw", { x: 20, y: 400 }, 640, 480);
    expect(sw).toEqual({ x: 20, y: 100, width: 280, height: 300 });

    const s = resizeRect(base, "s", { x: 0, y: 400 }, 640, 480);
    expect(s).toEqual({ x: 100, y: 100, width: 200, height: 300 });
  });

  it("calcula os pontos das oito alças", () => {
    expect(handlePoint(base, "nw")).toEqual({ x: 100, y: 100 });
    expect(handlePoint(base, "n")).toEqual({ x: 200, y: 100 });
    expect(handlePoint(base, "ne")).toEqual({ x: 300, y: 100 });
    expect(handlePoint(base, "e")).toEqual({ x: 300, y: 175 });
    expect(handlePoint(base, "se")).toEqual({ x: 300, y: 250 });
    expect(handlePoint(base, "s")).toEqual({ x: 200, y: 250 });
    expect(handlePoint(base, "sw")).toEqual({ x: 100, y: 250 });
    expect(handlePoint(base, "w")).toEqual({ x: 100, y: 175 });
  });

  it("encontra a alça mais próxima dentro da tolerância", () => {
    expect(handleAt({ x: 302, y: 252 }, base, 8)).toBe("se");
    expect(handleAt({ x: 200, y: 98 }, base, 8)).toBe("n");
    expect(handleAt({ x: 200, y: 175 }, base, 8)).toBeNull();
    expect(handleAt({ x: 500, y: 500 }, base, 8)).toBeNull();
  });

  it("indica se o ponto está dentro do recorte", () => {
    expect(pointInRect({ x: 150, y: 150 }, base)).toBe(true);
    expect(pointInRect({ x: 100, y: 100 }, base)).toBe(true);
    expect(pointInRect({ x: 99, y: 150 }, base)).toBe(false);
    expect(pointInRect({ x: 300, y: 250 }, base)).toBe(true);
  });

  it("cria recorte inicial centralizado com margem", () => {
    const crop = initialCrop(640, 480);
    expect(crop).toEqual({ x: 64, y: 48, width: 512, height: 384 });
  });
});
