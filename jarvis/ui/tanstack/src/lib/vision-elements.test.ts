import { describe, expect, it } from "vitest";
import { elementBoxLabel, elementKindLabel } from "./vision-elements";

describe("elementos visuais", () => {
  it("mostra nome legível para texto e caixa", () => {
    expect(elementKindLabel("text")).toBe("Texto");
    expect(elementKindLabel("box")).toBe("Caixa");
    expect(elementKindLabel("button")).toBe("Botão");
    expect(elementKindLabel("input")).toBe("Campo");
    expect(elementKindLabel("outro")).toBe("outro");
  });

  it("mostra posição e tamanho do elemento", () => {
    expect(
      elementBoxLabel({ x: 40, y: 20, width: 160, height: 48 }),
    ).toBe("40,20 · 160×48");
  });
});
