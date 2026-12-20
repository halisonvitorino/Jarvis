import { describe, expect, it } from "vitest";
import {
  DOCUMENT_ACCEPT,
  MAX_DOCUMENT_BYTES,
  fileToBase64,
  formatDocumentSize,
  validateDocument,
} from "./document-upload";

describe("anexo de documentos", () => {
  it("aceita PDF, DOCX e texto dentro do limite", () => {
    expect(validateDocument("relatorio.pdf", 1200)).toEqual({ ok: true });
    expect(validateDocument("notas.DOCX", 1200)).toEqual({ ok: true });
    expect(validateDocument("notas.txt", 1200)).toEqual({ ok: true });
    expect(DOCUMENT_ACCEPT).toContain(".pdf");
    expect(DOCUMENT_ACCEPT).toContain(".docx");
  });

  it("recusa tipo não suportado", () => {
    const resultado = validateDocument("planilha.xlsx", 1200);
    expect(resultado.ok).toBe(false);
    if (!resultado.ok) expect(resultado.message).toMatch(/não suportado/i);
  });

  it("recusa documento vazio ou acima de 5 MiB", () => {
    const vazio = validateDocument("notas.txt", 0);
    expect(vazio.ok).toBe(false);
    if (!vazio.ok) expect(vazio.message).toMatch(/vazio/i);

    const grande = validateDocument("notas.txt", MAX_DOCUMENT_BYTES + 1);
    expect(grande.ok).toBe(false);
    if (!grande.ok) expect(grande.message).toMatch(/5 MiB/);
  });

  it("lê o arquivo em base64 sem o prefixo data URL", async () => {
    const arquivo = new File(["JARVIS"], "notas.txt", { type: "text/plain" });
    const base64 = await fileToBase64(arquivo);
    expect(atob(base64)).toBe("JARVIS");
  });

  it("mostra o tamanho em KB ou MB", () => {
    expect(formatDocumentSize(512)).toBe("1 KB");
    expect(formatDocumentSize(1536)).toBe("2 KB");
    expect(formatDocumentSize(2 * 1024 * 1024)).toBe("2.0 MB");
  });
});
