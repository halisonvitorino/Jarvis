import { describe, expect, it } from "vitest";
import { collectHtmlElements, type HtmlNodeLike } from "./html-elements";

function node(
  tagName: string,
  rect: { left: number; top: number; width: number; height: number },
  extra: Partial<HtmlNodeLike> = {},
): HtmlNodeLike {
  return {
    tagName,
    getBoundingClientRect: () => rect,
    getAttribute: () => null,
    ...extra,
  };
}

describe("elementos do HTML", () => {
  it("converte posição do viewport para pixels da imagem", () => {
    const doc = {
      querySelectorAll: () => [
        node("BUTTON", { left: 100, top: 50, width: 80, height: 30 }, { innerText: " Salvar " }),
      ],
    };
    const win = { screenX: 20, screenY: 10, screen: { width: 1000 } };

    const result = collectHtmlElements(doc, win, 2000, 1000);

    expect(result).toEqual([
      { kind: "button", text: "Salvar", x: 240, y: 120, width: 160, height: 60 },
    ]);
  });

  it("classifica link, campo e título", () => {
    const doc = {
      querySelectorAll: () => [
        node("A", { left: 0, top: 0, width: 40, height: 20 }, { innerText: "Site" }),
        node("INPUT", { left: 0, top: 30, width: 120, height: 24 }, { placeholder: "Buscar" }),
        node("H1", { left: 0, top: 60, width: 200, height: 30 }, { innerText: "Painel" }),
      ],
    };
    const win = { screenX: 0, screenY: 0, screen: { width: 1000 } };

    expect(collectHtmlElements(doc, win, 1000, 800).map((item) => item.kind)).toEqual([
      "link",
      "input",
      "heading",
    ]);
  });

  it("ignora elementos invisíveis ou fora da imagem", () => {
    const doc = {
      querySelectorAll: () => [
        node("BUTTON", { left: 2000, top: 10, width: 50, height: 20 }, { innerText: "Fora" }),
        node("BUTTON", { left: 10, top: 10, width: 0, height: 20 }, { innerText: "Zero" }),
      ],
    };
    const win = { screenX: 0, screenY: 0, screen: { width: 1000 } };

    expect(collectHtmlElements(doc, win, 1000, 800)).toEqual([]);
  });
});
