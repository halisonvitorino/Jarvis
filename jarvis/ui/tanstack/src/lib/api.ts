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

const resolveWebsocketUrl = (): string => {
  const configured = env["VITE_JARVIS_WS"];
  if (configured) return configured;
  const base = API_BASE || pageOrigin();
  if (!base) return "/ws/chat";
  return `${base.replace(/^http/, "ws")}/ws/chat`;
};

export const WS_URL: string = resolveWebsocketUrl();

/** Versão do envelope do protocolo WebSocket (docs/protocolo-ws.md). */
export const PROTOCOL_VERSION = 1;
