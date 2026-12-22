import { describe, expect, it } from "vitest";
import { avatarDrive, avatarEnabled, normalizeJarvisState } from "./avatar-mapping";

describe("avatarDrive", () => {
  it("mapeia cada estado do JARVIS para um preset e o morph", () => {
    expect(avatarDrive({ rms: 0, bands: [], state: "idle" }).presetId).toBe("calm");
    expect(avatarDrive({ rms: 0, bands: [], state: "listening" }).presetId).toBe("listening");
    const thinking = avatarDrive({ rms: 0, bands: [], state: "thinking" });
    expect(thinking.presetId).toBe("curious");
    expect(thinking.morphTarget).toBe(1);
    expect(avatarDrive({ rms: 0, bands: [], state: "speaking" }).presetId).toBe("warm");
    expect(avatarDrive({ rms: 0, bands: [], state: "speaking" }).morphTarget).toBe(0);
  });

  it("estado desconhecido cai para idle", () => {
    expect(normalizeJarvisState("qualquer")).toBe("idle");
    expect(avatarDrive({ rms: 1, bands: [], state: "qualquer" }).voiceTarget).toBe(0);
  });

  it("voz só reage em listening e speaking, com ganho por estado", () => {
    expect(avatarDrive({ rms: 0.5, bands: [], state: "speaking" }).voiceTarget).toBe(0.5);
    expect(avatarDrive({ rms: 0.5, bands: [], state: "listening" }).voiceTarget).toBeCloseTo(0.4);
    expect(avatarDrive({ rms: 0.5, bands: [], state: "idle" }).voiceTarget).toBe(0);
    expect(avatarDrive({ rms: 3, bands: [], state: "speaking" }).voiceTarget).toBe(1);
    expect(avatarDrive({ rms: Number.NaN, bands: [], state: "speaking" }).voiceTarget).toBe(0);
  });

  it("bandEnergy é a média clampada das bandas", () => {
    expect(avatarDrive({ rms: 0, bands: [0.2, 0.6], state: "idle" }).bandEnergy).toBeCloseTo(0.4);
    expect(avatarDrive({ rms: 0, bands: [], state: "idle" }).bandEnergy).toBe(0);
  });

  it("pitch em Hz normaliza como no orb; sem pitch usa o padrão", () => {
    expect(avatarDrive({ rms: 0, bands: [], state: "speaking", pitch: 90 }).pitchNorm).toBe(0);
    expect(avatarDrive({ rms: 0, bands: [], state: "speaking", pitch: 280 }).pitchNorm).toBe(1);
    expect(avatarDrive({ rms: 0, bands: [], state: "speaking" }).pitchNorm).toBe(0.35);
  });
});

describe("avatarEnabled", () => {
  it("ligado por padrão e desligado só com VITE_JARVIS_AVATAR=0", () => {
    expect(avatarEnabled({})).toBe(true);
    expect(avatarEnabled({ VITE_JARVIS_AVATAR: "1" })).toBe(true);
    expect(avatarEnabled({ VITE_JARVIS_AVATAR: "0" })).toBe(false);
  });
});
