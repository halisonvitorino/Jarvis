import type { OrbInput } from "../orb-intensity";

/**
 * Mapeamento puro do contrato do JARVIS para o avatar expressivo.
 *
 * O avatar usa o mesmo `OrbInput` do orb atual (`state`, `rms`, `bands`,
 * `pitch`), então a troca atrás da feature flag não toca no WebSocket,
 * na simulação nem nos estados da página.
 */

export type JarvisAvatarState = "idle" | "listening" | "thinking" | "speaking";

/** Preset emocional do motor visual para cada estado do JARVIS. */
export const JARVIS_PRESET: Record<JarvisAvatarState, string> = {
  idle: "calm",
  listening: "listening",
  thinking: "curious",
  speaking: "warm",
};

export type AvatarDrive = {
  state: JarvisAvatarState;
  presetId: string;
  /** Morph busto -> orb (1 = orb, no estado `thinking`). */
  morphTarget: number;
  /** Amplitude de voz alvo 0..1, já com o ganho do estado. */
  voiceTarget: number;
  /** Energia média das bandas 0..1 (fluxo de cor). */
  bandEnergy: number;
  /** Pitch normalizado 0..1 a partir de Hz (90..280), como no orb. */
  pitchNorm: number;
};

const clamp01 = (value: number): number => {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
};

export function normalizeJarvisState(state: string): JarvisAvatarState {
  return state === "listening" || state === "thinking" || state === "speaking" ? state : "idle";
}

export function avatarDrive(input: OrbInput): AvatarDrive {
  const state = normalizeJarvisState(input.state);
  const voiceGain = state === "speaking" ? 1 : state === "listening" ? 0.8 : 0;
  const bands = Array.isArray(input.bands) ? input.bands : [];
  const bandEnergy = bands.length
    ? clamp01(bands.reduce((acc, band) => acc + (Number(band) || 0), 0) / bands.length)
    : 0;
  const pitchNorm =
    typeof input.pitch === "number" && Number.isFinite(input.pitch) && input.pitch > 0
      ? clamp01((input.pitch - 90) / 190)
      : 0.35;

  return {
    state,
    presetId: JARVIS_PRESET[state],
    morphTarget: state === "thinking" ? 1 : 0,
    voiceTarget: clamp01(input.rms) * voiceGain,
    bandEnergy,
    pitchNorm,
  };
}

/**
 * Feature flag do avatar: ligado por padrão; `VITE_JARVIS_AVATAR=0` volta
 * para o orb atual sem tocar no código. Se a criação do avatar falhar
 * (ex.: WebGL indisponível), a página também cai para o orb.
 */
export function avatarEnabled(
  env: Record<string, string | undefined> = import.meta.env as Record<string, string | undefined>,
): boolean {
  return env["VITE_JARVIS_AVATAR"] !== "0";
}
