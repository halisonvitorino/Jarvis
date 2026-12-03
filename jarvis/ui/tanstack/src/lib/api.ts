/**
 * Endpoints do backend JARVIS (C-003).
 *
 * Nenhuma URL fica literal no código: o build define `VITE_JARVIS_API` e
 * `VITE_JARVIS_WS`; sem elas a origem da página é usada.
 */

const trimTrailingSlash = (value: string): string => value.replace(/\/+$/, "");

const pageOrigin = (): string =>
  typeof window === "undefined" ? "" : window.location.origin;

const env = import.meta.env;

export const API_BASE: string = trimTrailingSlash(
  env["VITE_JARVIS_API"] || pageOrigin(),
);

/** WebSocket de chat: explícito ou derivado da origem da API. */
export const WS_URL: string =
  env["VITE_JARVIS_WS"] || `${API_BASE.replace(/^http/, "ws")}/ws/chat`;

/** Versão do envelope do protocolo WebSocket (docs/protocolo-ws.md). */
export const PROTOCOL_VERSION = 1;
