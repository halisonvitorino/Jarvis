/*
 * Motor visual adaptado de "Interactive 3D Expressive Avatar - React +
 * Three.js Shaders", de Sumit (CodePen), licenciado sob MIT:
 * https://codepen.io/editor/sumit011/pen/01a2668b-2482-7048-a0e0-7dc76b813782
 *
 * Copyright (c) Sumit. Permission is hereby granted, free of charge, to any
 * person obtaining a copy of this software and associated documentation
 * files (the "Software"), to deal in the Software without restriction,
 * including without limitation the rights to use, copy, modify, merge,
 * publish, distribute, sublicense, and/or sell copies of the Software,
 * subject to including the above copyright notice and this permission
 * notice in all copies or substantial portions of the Software. THE
 * SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.
 */

export type EyePreset = {
  rx: number;
  ry: number;
  tilt: number;
  browCut: number;
  smileCurve: number;
  yOff: number;
};

export type EmotionPreset = {
  id: string;
  label: string;
  colors: [string, string, string, string];
  bloom: number;
  headScaleX: number;
  headScaleY: number;
  headDrop: number;
  shoulderLift: number;
  headTilt: number;
  headPitch: number;
  crownSpikes: number;
  jawSpikes: number;
  deflatedSag: number;
  bounceAmp: number;
  bounceFreq: number;
  spikeGain: number;
  spikeSpeed: number;
  spikeDroop: number;
  blinkDuration: number;
  blinkInterval: number;
  leftEye: EyePreset;
  rightEye: EyePreset;
  eyeAnim: string;
};

/* ============================================================================
 * 8 EXPRESSIVE EMOTION PRESETS (Refined, balanced & graceful transitions)
 * ========================================================================== */
export const EMOTIONS: EmotionPreset[] = [
  {
    id: "calm",
    label: "Calm",
    colors: ["#7c3aed", "#2563eb", "#06b6d4", "#a855f7"],
    bloom: 0.08,
    headScaleX: 1.0,
    headScaleY: 1.0,
    headDrop: 0.0,
    shoulderLift: 0.0,
    headTilt: 0.0,
    headPitch: 0.0,
    crownSpikes: 0.0,
    jawSpikes: 0.0,
    deflatedSag: 0.0,
    bounceAmp: 0.012,
    bounceFreq: 1.35,
    spikeGain: 0.56,
    spikeSpeed: 0.55,
    spikeDroop: 0.0,
    blinkDuration: 0.18,
    blinkInterval: 3.6,
    leftEye: {
      rx: 0.108,
      ry: 0.132,
      tilt: -0.05,
      browCut: 0.0,
      smileCurve: 0.0,
      yOff: 0.0,
    },
    rightEye: {
      rx: 0.108,
      ry: 0.132,
      tilt: 0.05,
      browCut: 0.0,
      smileCurve: 0.0,
      yOff: 0.0,
    },
    eyeAnim: "calm",
  },
  {
    id: "warm",
    label: "Warm",
    colors: ["#9333ea", "#db2777", "#38bdf8", "#f59e0b"],
    bloom: 0.1,
    headScaleX: 1.03,
    headScaleY: 0.98,
    headDrop: -0.01,
    shoulderLift: 0.02,
    headTilt: 0.05,
    headPitch: 0.03,
    crownSpikes: 0.0,
    jawSpikes: 0.0,
    deflatedSag: 0.0,
    bounceAmp: 0.018,
    bounceFreq: 1.65,
    spikeGain: 0.62,
    spikeSpeed: 0.65,
    spikeDroop: 0.0,
    blinkDuration: 0.22,
    blinkInterval: 3.8,
    leftEye: {
      rx: 0.135,
      ry: 0.095,
      tilt: 0.04,
      browCut: 0.0,
      smileCurve: 0.62,
      yOff: 0.005,
    },
    rightEye: {
      rx: 0.135,
      ry: 0.095,
      tilt: -0.04,
      browCut: 0.0,
      smileCurve: 0.62,
      yOff: 0.005,
    },
    eyeAnim: "warm",
  },
  {
    id: "listening",
    label: "Listening",
    colors: ["#0891b2", "#22d3ee", "#2563eb", "#a5f3fc"],
    bloom: 0.12,
    headScaleX: 0.98,
    headScaleY: 1.04,
    headDrop: 0.02,
    shoulderLift: 0.01,
    headTilt: -0.06,
    headPitch: 0.04,
    crownSpikes: 0.0,
    jawSpikes: 0.0,
    deflatedSag: 0.0,
    bounceAmp: 0.01,
    bounceFreq: 1.25,
    spikeGain: 0.72,
    spikeSpeed: 0.72,
    spikeDroop: 0.0,
    blinkDuration: 0.16,
    blinkInterval: 4.5,
    leftEye: {
      rx: 0.118,
      ry: 0.162,
      tilt: 0.0,
      browCut: 0.0,
      smileCurve: 0.0,
      yOff: 0.012,
    },
    rightEye: {
      rx: 0.118,
      ry: 0.162,
      tilt: 0.0,
      browCut: 0.0,
      smileCurve: 0.0,
      yOff: 0.012,
    },
    eyeAnim: "listening",
  },
  {
    id: "curious",
    label: "Curious",
    colors: ["#ea580c", "#9333ea", "#f59e0b", "#7c3aed"],
    bloom: 0.11,
    headScaleX: 0.99,
    headScaleY: 1.02,
    headDrop: 0.01,
    shoulderLift: 0.03,
    headTilt: -0.22,
    headPitch: 0.04,
    crownSpikes: 0.0,
    jawSpikes: 0.0,
    deflatedSag: 0.0,
    bounceAmp: 0.015,
    bounceFreq: 1.8,
    spikeGain: 0.88,
    spikeSpeed: 0.85,
    spikeDroop: 0.0,
    blinkDuration: 0.17,
    blinkInterval: 3.2,
    leftEye: {
      rx: 0.132,
      ry: 0.162,
      tilt: -0.04,
      browCut: 0.0,
      smileCurve: 0.0,
      yOff: -0.012,
    },
    rightEye: {
      rx: 0.095,
      ry: 0.105,
      tilt: 0.08,
      browCut: 0.12,
      smileCurve: 0.0,
      yOff: 0.028,
    },
    eyeAnim: "curious",
  },
  {
    id: "startled",
    label: "Startled",
    colors: ["#c8e6ff", "#eef7ff", "#fff599", "#d8e6ff"],
    bloom: 0.32,
    headScaleX: 0.94,
    headScaleY: 1.07,
    headDrop: 0.06,
    shoulderLift: 0.09,
    headTilt: 0.02,
    headPitch: -0.07,
    crownSpikes: 1.0,
    jawSpikes: 0.2,
    deflatedSag: 0.0,
    bounceAmp: 0.02,
    bounceFreq: 4.5,
    spikeGain: 0.92,
    spikeSpeed: 1.45,
    spikeDroop: 0.0,
    blinkDuration: 0.12,
    blinkInterval: 6.0,
    leftEye: {
      rx: 0.115,
      ry: 0.18,
      tilt: 0.0,
      browCut: 0.0,
      smileCurve: 0.0,
      yOff: 0.022,
    },
    rightEye: {
      rx: 0.115,
      ry: 0.18,
      tilt: 0.0,
      browCut: 0.0,
      smileCurve: 0.0,
      yOff: 0.022,
    },
    eyeAnim: "startled",
  },
  {
    id: "angry",
    label: "Angry",
    colors: ["#f53822", "#ff9524", "#e82078", "#ffe438"],
    bloom: 0.07,
    headScaleX: 1.05,
    headScaleY: 0.96,
    headDrop: -0.03,
    shoulderLift: 0.08,
    headTilt: 0.0,
    headPitch: 0.13,
    crownSpikes: 0.9,
    jawSpikes: 0.85,
    deflatedSag: 0.0,
    bounceAmp: 0.015,
    bounceFreq: 4.4,
    spikeGain: 0.96,
    spikeSpeed: 1.7,
    spikeDroop: 0.0,
    blinkDuration: 0.14,
    blinkInterval: 4.8,
    leftEye: {
      rx: 0.132,
      ry: 0.12,
      tilt: 0.36,
      browCut: 0.56,
      smileCurve: 0.0,
      yOff: -0.015,
    },
    rightEye: {
      rx: 0.132,
      ry: 0.12,
      tilt: -0.36,
      browCut: 0.56,
      smileCurve: 0.0,
      yOff: -0.015,
    },
    eyeAnim: "angry",
  },
  {
    id: "deflated",
    label: "Deflated",
    colors: ["#969bad", "#7c8698", "#aba6bd", "#bdc4d1"],
    bloom: 0.06,
    headScaleX: 1.04,
    headScaleY: 0.9,
    headDrop: -0.14,
    shoulderLift: -0.12,
    headTilt: 0.09,
    headPitch: 0.22,
    crownSpikes: 0.0,
    jawSpikes: 0.0,
    deflatedSag: 1.0,
    bounceAmp: 0.008,
    bounceFreq: 0.85,
    spikeGain: 0.48,
    spikeSpeed: 0.32,
    spikeDroop: 1.0,
    blinkDuration: 0.42,
    blinkInterval: 2.9,
    leftEye: {
      rx: 0.126,
      ry: 0.108,
      tilt: -0.24,
      browCut: 0.62,
      smileCurve: 0.0,
      yOff: -0.038,
    },
    rightEye: {
      rx: 0.126,
      ry: 0.108,
      tilt: 0.24,
      browCut: 0.62,
      smileCurve: 0.0,
      yOff: -0.038,
    },
    eyeAnim: "deflated",
  },
  {
    id: "delighted",
    label: "Delighted",
    colors: ["#ff70c8", "#ffea4d", "#ff9e7d", "#ff91df"],
    bloom: 0.15,
    headScaleX: 1.02,
    headScaleY: 1.01,
    headDrop: 0.03,
    shoulderLift: 0.05,
    headTilt: 0.05,
    headPitch: -0.05,
    crownSpikes: 0.0,
    jawSpikes: 0.0,
    deflatedSag: 0.0,
    bounceAmp: 0.04,
    bounceFreq: 3.2,
    spikeGain: 0.84,
    spikeSpeed: 1.15,
    spikeDroop: 0.0,
    blinkDuration: 0.15,
    blinkInterval: 3.4,
    leftEye: {
      rx: 0.138,
      ry: 0.125,
      tilt: -0.1,
      browCut: 0.0,
      smileCurve: 0.82,
      yOff: 0.015,
    },
    rightEye: {
      rx: 0.138,
      ry: 0.125,
      tilt: 0.1,
      browCut: 0.0,
      smileCurve: 0.82,
      yOff: 0.015,
    },
    eyeAnim: "delighted",
  },
];

/** Preset pelo id, com fallback para o primeiro (calm). */
export function presetById(id: string): EmotionPreset {
  return EMOTIONS.find((e) => e.id === id) ?? (EMOTIONS[0] as EmotionPreset);
}
