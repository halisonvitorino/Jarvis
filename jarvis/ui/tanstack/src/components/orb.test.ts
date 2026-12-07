import { describe, expect, it } from "vitest";
import { orbIntensity } from "./orb-intensity";

describe("orbIntensity", () => {
  it("mantém a esfera em repouso no estado idle", () => {
    const intensidade = orbIntensity({ rms: 0.8, bands: [0.5, 0.5], state: "idle" });

    expect(intensidade.amp).toBe(0);
  });

  it("usa o rms recebido no estado speaking", () => {
    const intensidade = orbIntensity({
      rms: 0.7,
      bands: [0.5, 0.5],
      state: "speaking",
      pitch: 170,
    });

    expect(intensidade.amp).toBeCloseTo(0.7, 5);
    expect(intensidade.tone).toBeGreaterThan(0);
    expect(intensidade.tone).toBeLessThanOrEqual(1);
  });

  it("limita o rms fora do intervalo", () => {
    expect(orbIntensity({ rms: 3, bands: [], state: "listening" }).amp).toBe(1);
    expect(orbIntensity({ rms: -2, bands: [], state: "listening" }).amp).toBe(0);
    expect(orbIntensity({ rms: Number.NaN, bands: [], state: "listening" }).amp).toBe(0);
  });

  it("sem pitch usa o tom padrão", () => {
    const intensidade = orbIntensity({ rms: 0.2, bands: [], state: "speaking" });

    expect(intensidade.tone).toBeCloseTo(0.35, 5);
  });
});
