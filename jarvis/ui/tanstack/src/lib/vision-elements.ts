/** Elementos visuais identificados em uma imagem (item 10). */

export type VisualElement = {
  kind: string;
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  confidence: number | null;
};

export type ElementsResponse = {
  width: number;
  height: number;
  count: number;
  elements: VisualElement[];
};

/** Nome legível do tipo de elemento. */
export function elementKindLabel(kind: string): string {
  if (kind === "box") return "Caixa";
  if (kind === "text") return "Texto";
  if (kind === "button") return "Botão";
  if (kind === "input") return "Campo";
  if (kind === "link") return "Link";
  if (kind === "heading") return "Título";
  if (kind === "select") return "Seleção";
  if (kind === "textarea") return "Área de texto";
  return kind;
}

/** Posição e tamanho do elemento para a lista. */
export function elementBoxLabel(
  element: Pick<VisualElement, "x" | "y" | "width" | "height">,
): string {
  return `${element.x},${element.y} · ${element.width}×${element.height}`;
}
