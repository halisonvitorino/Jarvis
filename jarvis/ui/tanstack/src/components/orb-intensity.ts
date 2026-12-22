/** Entrada da esfera: o mesmo formato do WebSocket e da simulação. */
export type OrbInput = { rms: number; bands: number[]; state: string; pitch?: number };

/** Saída da esfera: amplitude e tom normalizados. */
export type OrbIntensity = { amp: number; tone: number };

const BRIGHT_TONE = 0.35;

const clamp01 = (value: number): number => {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
};

/**
 * Calcula a intensidade da esfera a partir do áudio real (D-008).
 *
 * Em `idle` a esfera fica em repouso: a amplitude é zero. Em `speaking` e
 * `listening` a amplitude usa o `rms` recebido. O tom segue o `pitch` quando
 * ele existe; sem áudio, o tom fica no valor padrão.
 */
export function orbIntensity(input: OrbInput): OrbIntensity {
  const amp = input.state === "idle" ? 0 : clamp01(input.rms);
  const tone =
    typeof input.pitch === "number" && Number.isFinite(input.pitch) && input.pitch > 0
      ? clamp01((input.pitch - 90) / 190)
      : BRIGHT_TONE;
  return { amp, tone };
}
