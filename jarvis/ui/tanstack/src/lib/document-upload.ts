/**
 * Anexo de documentos no chat: validação e leitura em base64.
 *
 * O arquivo não é gravado no navegador nem em disco no servidor.
 */

export const MAX_DOCUMENT_BYTES = 5 * 1024 * 1024;
export const DOCUMENT_EXTENSIONS = [
  "pdf",
  "docx",
  "txt",
  "md",
  "markdown",
  "csv",
  "json",
  "log",
  "xml",
] as const;
export const DOCUMENT_ACCEPT = DOCUMENT_EXTENSIONS.map((ext) => `.${ext}`).join(",");

export type DocumentCheck = { ok: true } | { ok: false; message: string };

/** Valida o nome e o tamanho do arquivo antes de ler o conteúdo. */
export function validateDocument(name: string, size: number): DocumentCheck {
  const trimmed = name.trim();
  if (!trimmed) {
    return { ok: false, message: "Informe o nome do arquivo do documento." };
  }
  const dot = trimmed.lastIndexOf(".");
  const extension = dot >= 0 ? trimmed.slice(dot + 1).toLowerCase() : "";
  if (!(DOCUMENT_EXTENSIONS as readonly string[]).includes(extension)) {
    return {
      ok: false,
      message:
        "Tipo de documento não suportado. Use PDF, DOCX, TXT, MD, CSV, JSON, LOG ou XML.",
    };
  }
  if (size <= 0) {
    return { ok: false, message: "O documento está vazio." };
  }
  if (size > MAX_DOCUMENT_BYTES) {
    return { ok: false, message: "O documento passa do limite de 5 MiB." };
  }
  return { ok: true };
}

/** Lê o arquivo como base64 (sem o prefixo ``data:...;base64,``). */
export function fileToBase64(file: Blob): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? "");
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => reject(new Error("Falha ao ler o arquivo."));
    reader.readAsDataURL(file);
  });
}

/** Mostra o tamanho do arquivo em KB ou MB. */
export function formatDocumentSize(size: number): string {
  if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(size / 1024))} KB`;
}
