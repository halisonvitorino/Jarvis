/* eslint-disable prettier/prettier */
// Browser-only: imported dynamically after mount, como o orb atual.
import * as THREE from "three";
import type { OrbInput } from "../orb-intensity";
import { presetById } from "./avatar-presets";
import { avatarDrive } from "./avatar-mapping";
import {
  HEAD_VERTEX_SHADER,
  SHARED_BODY_FRAGMENT_SHADER,
  SPIKE_FRAGMENT_SHADER,
  SPIKE_VERTEX_SHADER,
  TORSO_VERTEX_SHADER,
} from "./avatar-shaders";

export type { OrbInput };

function clamp(x: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, x));
}

function smoothstepJS(e0: number, e1: number, x: number): number {
  const t = clamp((x - e0) / (e1 - e0), 0, 1);
  return t * t * (3 - 2 * t);
}

/**
 * Avatar expressivo do JARVIS: mesmo contrato do `createOrb`
 * (`canvas` + `read(): OrbInput`), retornando a função de dispose.
 *
 * Motor visual adaptado de Sumit (MIT); ver `avatar-presets.ts`.
 * Lança erro se o WebGL estiver indisponível, para a página cair no orb.
 */
export function createAvatar(canvas: HTMLCanvasElement, read: () => OrbInput): () => void {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const width = canvas.clientWidth || window.innerWidth;
  const height = canvas.clientHeight || window.innerHeight;

  const scene = new THREE.Scene();
  scene.background = null; // fundo vem do CSS do JARVIS

  const camera = new THREE.PerspectiveCamera(32, width / height, 0.1, 50);
  camera.position.set(0, 0.05, 5.25);

  // Lança se o WebGL estiver indisponível: quem chama cai para o orb.
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    alpha: true,
    powerPreference: "high-performance",
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
  renderer.setSize(width, height);
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const avatarGroup = new THREE.Group();
  const updateAvatarFraming = (w: number, h: number) => {
    const isPortrait = h > w;
    const isMobile = w < 640;
    avatarGroup.position.x = 0;
    avatarGroup.position.y = isPortrait ? 0.02 : -0.02;
    const scale = isMobile ? 0.84 : isPortrait ? 0.92 : 1.02;
    avatarGroup.scale.setScalar(scale);
  };
  updateAvatarFraming(width, height);
  scene.add(avatarGroup);

  const startPreset = presetById("calm");

  const headUniforms = {
    uTime: { value: 0 },
    uWaveTime: { value: 1.2 },
    uFlowTime: { value: 1.4 },
    uMorph: { value: 0 },
    uBodySpikes: { value: 0.75 },
    uSpikeGain: { value: startPreset.spikeGain },
    uSpikeDroop: { value: startPreset.spikeDroop },
    uCrownSpikes: { value: startPreset.crownSpikes },
    uJawSpikes: { value: startPreset.jawSpikes },
    uDeflatedSag: { value: startPreset.deflatedSag },
    uVoice: { value: 0 },
    uHeadScale: {
      value: new THREE.Vector2(startPreset.headScaleX, startPreset.headScaleY),
    },
    uHeadDrop: { value: startPreset.headDrop },
    uShoulderLift: { value: startPreset.shoulderLift },
    uHeadRot: { value: new THREE.Vector3(0.02, 0.24, -0.02) },
    uOrbRot: { value: new THREE.Vector3(0, 0, 0) },
    uBounceY: { value: 0 },
    uBloom: { value: startPreset.bloom },
    uIsTorso: { value: 0.0 },
    uColor1: { value: new THREE.Color(startPreset.colors[0]) },
    uColor2: { value: new THREE.Color(startPreset.colors[1]) },
    uColor3: { value: new THREE.Color(startPreset.colors[2]) },
    uColor4: { value: new THREE.Color(startPreset.colors[3]) },
    uEyeSize: { value: 1.0 },
    uBlink: { value: 0 },
    uEyeLook: { value: new THREE.Vector2(0.03, 0.01) },
    uLeftEyeA: {
      value: new THREE.Vector4(
        startPreset.leftEye.rx,
        startPreset.leftEye.ry,
        startPreset.leftEye.tilt,
        startPreset.leftEye.browCut,
      ),
    },
    uLeftEyeB: {
      value: new THREE.Vector2(startPreset.leftEye.smileCurve, startPreset.leftEye.yOff),
    },
    uRightEyeA: {
      value: new THREE.Vector4(
        startPreset.rightEye.rx,
        startPreset.rightEye.ry,
        startPreset.rightEye.tilt,
        startPreset.rightEye.browCut,
      ),
    },
    uRightEyeB: {
      value: new THREE.Vector2(startPreset.rightEye.smileCurve, startPreset.rightEye.yOff),
    },
  };

  const torsoUniforms = {
    ...headUniforms,
    uIsTorso: { value: 1.0 },
  };

  const headGeo = new THREE.PlaneGeometry(1, 1, 80, 80);
  const headMat = new THREE.ShaderMaterial({
    uniforms: headUniforms,
    vertexShader: HEAD_VERTEX_SHADER,
    fragmentShader: SHARED_BODY_FRAGMENT_SHADER,
    transparent: true,
    depthWrite: true,
  });
  const headMesh = new THREE.Mesh(headGeo, headMat);
  headMesh.frustumCulled = false;
  headMesh.renderOrder = 2;
  avatarGroup.add(headMesh);

  const torsoGeo = new THREE.PlaneGeometry(1, 1, 72, 64);
  const torsoMat = new THREE.ShaderMaterial({
    uniforms: torsoUniforms,
    vertexShader: TORSO_VERTEX_SHADER,
    fragmentShader: SHARED_BODY_FRAGMENT_SHADER,
    transparent: true,
    depthWrite: true,
  });
  const torsoMesh = new THREE.Mesh(torsoGeo, torsoMat);
  torsoMesh.frustumCulled = false;
  torsoMesh.renderOrder = 1;
  avatarGroup.add(torsoMesh);

  const surfUvsArr = [];
  const partsArr = [];
  const seedsArr = [];

  const HEAD_RINGS = 56;
  for (let r = 1; r < HEAD_RINGS; r++) {
    const v = r / HEAD_RINGS;
    const phi = (1 - v) * Math.PI;
    const sinPhi = Math.sin(phi);
    const cols = Math.max(12, Math.round(94 * sinPhi));
    const rowOffset = (r % 2) * 0.5;
    for (let c = 0; c < cols; c++) {
      const u = ((c + rowOffset) / cols) % 1;
      surfUvsArr.push(u, v);
      partsArr.push(0.0);
      seedsArr.push(((((r * 31 + c * 17) * 0.6180339) % 1) + 1) % 1);
    }
  }

  const TORSO_RINGS = 50;
  for (let r = 0; r < TORSO_RINGS; r++) {
    const v = 0.05 + (r / (TORSO_RINGS - 1)) * 0.85;
    const y = -1.72 + (0.28 - -1.72) * v;
    const shW = smoothstepJS(-0.22, -1.16, y);
    const cols = Math.round(52 + shW * 76);
    const rowOffset = (r % 2) * 0.5;
    for (let c = 0; c < cols; c++) {
      const u = ((c + rowOffset) / cols) % 1;
      surfUvsArr.push(u, v);
      partsArr.push(1.0);
      seedsArr.push(((((r * 23 + c * 41) * 0.6180339) % 1) + 1) % 1);
    }
  }

  const TOTAL_SPIKES = partsArr.length;
  const baseCone = new THREE.ConeGeometry(1, 1, 4, 1);
  baseCone.translate(0, 0.5, 0);

  const spikeGeo = new THREE.InstancedBufferGeometry();
  spikeGeo.index = baseCone.index;
  spikeGeo.setAttribute("position", baseCone.getAttribute("position"));
  spikeGeo.instanceCount = TOTAL_SPIKES;

  spikeGeo.setAttribute(
    "aSurfUv",
    new THREE.InstancedBufferAttribute(new Float32Array(surfUvsArr), 2),
  );
  spikeGeo.setAttribute("aPart", new THREE.InstancedBufferAttribute(new Float32Array(partsArr), 1));
  spikeGeo.setAttribute("aSeed", new THREE.InstancedBufferAttribute(new Float32Array(seedsArr), 1));

  const spikeMat = new THREE.ShaderMaterial({
    uniforms: headUniforms,
    vertexShader: SPIKE_VERTEX_SHADER,
    fragmentShader: SPIKE_FRAGMENT_SHADER,
    transparent: true,
    depthWrite: false,
  });
  const spikeMesh = new THREE.Mesh(spikeGeo, spikeMat);
  spikeMesh.frustumCulled = false;
  spikeMesh.renderOrder = 3;
  avatarGroup.add(spikeMesh);

  // Ciclone de glifos (thinking): números, símbolos e dados orbitando o orb.
  const glyphCanvas = document.createElement("canvas");
  glyphCanvas.width = 1024;
  glyphCanvas.height = 64;
  const gtx = glyphCanvas.getContext("2d");
  const GLYPHS = "01{}<>/=+*#%πΣλΔ∞µ§";
  if (gtx) {
    gtx.font = "bold 44px ui-monospace, monospace";
    gtx.textAlign = "center";
    gtx.textBaseline = "middle";
    gtx.fillStyle = "#ffffff";
    for (let i = 0; i < 16; i++) {
      gtx.fillText(GLYPHS.charAt(i), 32 + i * 64, 34);
    }
  }
  const glyphTexture = new THREE.CanvasTexture(glyphCanvas);
  const GLYPH_COUNT = 420;
  const glyphGeo = new THREE.BufferGeometry();
  {
    const pos = new Float32Array(GLYPH_COUNT * 3);
    const seed = new Float32Array(GLYPH_COUNT * 4);
    for (let i = 0; i < GLYPH_COUNT; i++) {
      // eslint-disable-next-line prettier/prettier
      const angle = Math.random() * Math.PI * 2;
      const radius = 0.8 + Math.random() * 3;
      const y = -0.55 + Math.random() * 1.7;
      pos.set([Math.cos(angle) * radius, y, Math.sin(angle) * radius], i * 3);
      seed.set(
        [
          Math.random(),
          0.6 + Math.random() * 1.1,
          Math.floor(Math.random() * 16),
          0.5 + Math.random(),
        ],
        i * 4,
      );
    }
    glyphGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    glyphGeo.setAttribute("aSeed", new THREE.BufferAttribute(seed, 4));
  }
  const glyphUniforms = {
    uTime: { value: 0 },
    uCyclone: { value: 0 },
    uMap: { value: glyphTexture },
  };
  const glyphMat = new THREE.ShaderMaterial({
    uniforms: glyphUniforms,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    vertexShader: `
      attribute vec4 aSeed;
      uniform float uTime;
      uniform float uCyclone;
      varying float vGlyph;
      varying float vFade;
      void main() {
        vGlyph = aSeed.z;
        float speed = (0.001 + aSeed.y * 1.0) * uCyclone;
        float ang = uTime * speed + aSeed.x * 6.2831;
        float c = cos(ang);
        float s = sin(ang);
        vec3 p = position;
        p.xz = mat2(c, -s, s, c) * p.xz;
        p.y += sin(uTime * (1.2 + aSeed.y) + aSeed.x * 40.0) * 0.07
             + sin(uTime * 0.7 + aSeed.x * 9.0) * 0.12 * uCyclone;
        float pull = 1.0 - 0.16 * uCyclone * (0.5 + 0.5 * sin(uTime * 2.0 + aSeed.x * 20.0));
        p.xz *= pull;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = (46.0 * aSeed.w * uCyclone) / max(0.6, -mv.z * 0.55);
        vFade = uCyclone * (0.35 + 0.65 * aSeed.w);
      }`,
    fragmentShader: `
      uniform sampler2D uMap;
      varying float vGlyph;
      varying float vFade;
      void main() {
        vec2 uv = vec2((vGlyph + gl_PointCoord.x) / 16.0, 1.0 - gl_PointCoord.y);
        float a = texture2D(uMap, uv).a;
        if (a < 0.03) discard;
        vec3 col = mix(vec3(1.0, 0.55, 0.2), vec3(0.65, 0.4, 1.0), gl_PointCoord.y);
        gl_FragColor = vec4(col, a * vFade * 0.9);
      }`,
  });
  const glyphPoints = new THREE.Points(glyphGeo, glyphMat);
  glyphPoints.frustumCulled = false;
  glyphPoints.renderOrder = 4;
  glyphPoints.position.y = 0.22;
  glyphPoints.visible = false;
  avatarGroup.add(glyphPoints);

  // Anéis de sonar (listening): expandem a partir da cabeça ao ouvir.
  const sonarRings: THREE.Mesh<THREE.RingGeometry, THREE.MeshBasicMaterial>[] = [];
  for (let i = 0; i < 3; i++) {
    const ring = new THREE.Mesh(
      new THREE.RingGeometry(0.98, 1.0, 96),
      new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0,
        side: THREE.DoubleSide,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
    );
    ring.position.y = 0.55;
    ring.renderOrder = 4;
    ring.visible = false;
    avatarGroup.add(ring);
    sonarRings.push(ring);
  }
  let cycloneSmooth = 0;
  let sonarSmooth = 0;

  const pointer = { x: 0.36, y: 0.08 };
  const onPointerMove = (e: PointerEvent) => {
    const rect = canvas.getBoundingClientRect();
    pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -(((e.clientY - rect.top) / rect.height) * 2 - 1);
  };
  if (!reducedMotion) {
    window.addEventListener("pointermove", onPointerMove, { passive: true });
  }

  const onResize = () => {
    const w = canvas.clientWidth || window.innerWidth;
    const h = canvas.clientHeight || window.innerHeight;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h);
    updateAvatarFraming(w, h);
  };
  window.addEventListener("resize", onResize);

  const damp = THREE.MathUtils.damp;
  const targetC1 = new THREE.Color();
  const targetC2 = new THREE.Color();
  const targetC3 = new THREE.Color();
  const targetC4 = new THREE.Color();

  let currentWaveSpeed = startPreset.spikeSpeed;
  let nextBlinkTime = 3.0;
  let blinkProgress = -1;
  let orbSpinAngle = 0;
  let voiceSmooth = 0;
  let lastPresetId = startPreset.id;
  let jolt = 0;

  let rafId = 0;
  let last = performance.now();
  let elapsed = 0;
  const animate = () => {
    rafId = requestAnimationFrame(animate);
    const now = performance.now();
    const dt = Math.min((now - last) / 1000, 0.05);
    last = now;
    if (document.hidden) return;
    elapsed += dt;

    const drive = avatarDrive(read());
    const preset = presetById(drive.presetId);
    const thinkItOver = drive.morphTarget === 1;

    if (preset.id !== lastPresetId) {
      if (preset.id === "listening") jolt = Math.max(jolt, 0.35);
      lastPresetId = preset.id;
    }
    jolt = damp(jolt, 0, 7.0, dt);

    voiceSmooth = damp(voiceSmooth, drive.voiceTarget, 14.0, dt);
    headUniforms.uVoice.value = voiceSmooth;

    const bandEnergy = drive.bandEnergy;
    const pitch = drive.pitchNorm;
    const colourFlow = reducedMotion ? 0.05 : 0.2 + bandEnergy * 0.9 + (thinkItOver ? 0.5 : 0);

    headUniforms.uTime.value = elapsed;
    headUniforms.uFlowTime.value += dt * (0.18 + colourFlow * 1.4);

    currentWaveSpeed = damp(currentWaveSpeed, preset.spikeSpeed + voiceSmooth * 0.6, 3.2, dt);
    headUniforms.uWaveTime.value += dt * currentWaveSpeed;

    const morphTarget = thinkItOver ? 1.0 : 0.0;
    headUniforms.uMorph.value = damp(headUniforms.uMorph.value, morphTarget, 5.2, dt);

    headUniforms.uBodySpikes.value = damp(
      headUniforms.uBodySpikes.value,
      0.75 + voiceSmooth * 0.45,
      7.5,
      dt,
    );
    headUniforms.uEyeSize.value = damp(headUniforms.uEyeSize.value, 1.0 + pitch * 0.12, 8.5, dt);

    headUniforms.uSpikeGain.value = damp(
      headUniforms.uSpikeGain.value,
      preset.spikeGain + voiceSmooth * 0.35,
      3.8,
      dt,
    );
    headUniforms.uSpikeDroop.value = damp(
      headUniforms.uSpikeDroop.value,
      preset.spikeDroop,
      4.5,
      dt,
    );
    headUniforms.uCrownSpikes.value = damp(
      headUniforms.uCrownSpikes.value,
      preset.crownSpikes,
      6.5,
      dt,
    );
    headUniforms.uJawSpikes.value = damp(headUniforms.uJawSpikes.value, preset.jawSpikes, 5.5, dt);
    headUniforms.uDeflatedSag.value = damp(
      headUniforms.uDeflatedSag.value,
      preset.deflatedSag,
      4.5,
      dt,
    );
    headUniforms.uBloom.value = damp(
      headUniforms.uBloom.value,
      preset.bloom + voiceSmooth * 0.12,
      4.5,
      dt,
    );

    const bounceWave = Math.sin(elapsed * preset.bounceFreq);
    const targetScaleX = preset.headScaleX;
    const targetScaleY = preset.headScaleY + jolt * 0.06 + voiceSmooth * 0.015;

    headUniforms.uHeadScale.value.x = damp(headUniforms.uHeadScale.value.x, targetScaleX, 6.0, dt);
    headUniforms.uHeadScale.value.y = damp(headUniforms.uHeadScale.value.y, targetScaleY, 6.0, dt);
    headUniforms.uHeadDrop.value = damp(headUniforms.uHeadDrop.value, preset.headDrop, 5.0, dt);
    headUniforms.uShoulderLift.value = damp(
      headUniforms.uShoulderLift.value,
      preset.shoulderLift,
      5.0,
      dt,
    );

    targetC1.set(preset.colors[0]);
    targetC2.set(preset.colors[1]);
    targetC3.set(preset.colors[2]);
    targetC4.set(preset.colors[3]);
    const cRate = 1 - Math.exp(-4.5 * dt);
    headUniforms.uColor1.value.lerp(targetC1, cRate);
    headUniforms.uColor2.value.lerp(targetC2, cRate);
    headUniforms.uColor3.value.lerp(targetC3, cRate);
    headUniforms.uColor4.value.lerp(targetC4, cRate);

    const px = reducedMotion ? 0 : clamp(pointer.x, -1, 1);
    const py = reducedMotion ? 0 : clamp(pointer.y, -1, 1);

    const targetHeadX = -py * 0.25 + preset.headPitch - jolt * 0.14;
    const targetHeadY = px * 0.44 + Math.sin(elapsed * 0.65) * 0.025;
    const targetHeadZ = preset.headTilt - px * 0.05;

    const hRot = headUniforms.uHeadRot.value;
    hRot.x = damp(hRot.x, targetHeadX, 6.0, dt);
    hRot.y = damp(hRot.y, targetHeadY, 6.0, dt);
    hRot.z = damp(hRot.z, targetHeadZ, 5.5, dt);

    orbSpinAngle += dt * (thinkItOver ? 1.35 : 0.2);
    const oRot = headUniforms.uOrbRot.value;
    oRot.x = damp(oRot.x, -py * 0.3 + Math.sin(orbSpinAngle * 1.1) * 0.12, 5.0, dt);
    oRot.y = damp(oRot.y, px * 0.46 + Math.sin(orbSpinAngle * 0.85) * 0.22, 5.0, dt);
    oRot.z = damp(oRot.z, Math.cos(orbSpinAngle * 0.9) * 0.14 - px * 0.08, 5.0, dt);

    const targetBounce = bounceWave * preset.bounceAmp + jolt * 0.12 + voiceSmooth * 0.02;
    headUniforms.uBounceY.value = damp(headUniforms.uBounceY.value, targetBounce, 8.5, dt);

    if (elapsed >= nextBlinkTime && blinkProgress < 0) {
      blinkProgress = 0;
      nextBlinkTime = elapsed + preset.blinkInterval * (0.72 + Math.random() * 0.56);
    }
    let blinkVal = 0;
    if (blinkProgress >= 0) {
      blinkProgress += dt / preset.blinkDuration;
      if (blinkProgress >= 1) {
        blinkProgress = -1;
        blinkVal = 0;
      } else {
        blinkVal = Math.sin(blinkProgress * Math.PI);
      }
    }
    headUniforms.uBlink.value = blinkVal;

    const lRx = preset.leftEye.rx;
    let lRy = preset.leftEye.ry;
    const lTilt = preset.leftEye.tilt;
    const lBrow = preset.leftEye.browCut;
    let lSmile = preset.leftEye.smileCurve;
    const lYOff = preset.leftEye.yOff;

    const rRx = preset.rightEye.rx;
    let rRy = preset.rightEye.ry;
    const rTilt = preset.rightEye.tilt;
    const rBrow = preset.rightEye.browCut;
    let rSmile = preset.rightEye.smileCurve;
    let rYOff = preset.rightEye.yOff;

    let lookX = px * 0.085;
    const lookY = py * 0.065;

    switch (preset.eyeAnim) {
      case "calm": {
        const breath = Math.sin(elapsed * 1.4) * 0.004;
        lRy += breath;
        rRy += breath;
        break;
      }
      case "warm": {
        const cozy = 0.5 + 0.5 * Math.sin(elapsed * 1.8);
        lSmile += cozy * 0.1 + voiceSmooth * 0.08;
        rSmile += cozy * 0.1 + voiceSmooth * 0.08;
        lRy -= cozy * 0.006;
        rRy -= cozy * 0.006;
        break;
      }
      case "listening": {
        const attentive = Math.sin(elapsed * 2.2) * 0.008;
        lRy += attentive + voiceSmooth * 0.01;
        rRy += attentive + voiceSmooth * 0.01;
        lookX += Math.sin(elapsed * 0.9) * 0.025;
        break;
      }
      case "curious": {
        const quiz = Math.sin(elapsed * 2.0);
        lRy += quiz * 0.012;
        rRy -= quiz * 0.008;
        rYOff += Math.sin(elapsed * 1.6) * 0.01;
        lookX += Math.sin(elapsed * 1.3) * 0.04;
        break;
      }
      default:
        break;
    }

    headUniforms.uEyeLook.value.x = damp(headUniforms.uEyeLook.value.x, lookX, 8.0, dt);
    headUniforms.uEyeLook.value.y = damp(headUniforms.uEyeLook.value.y, lookY, 8.0, dt);

    const dampEye = (
      vecA: THREE.Vector4,
      vecB: THREE.Vector2,
      rx: number,
      ry: number,
      tilt: number,
      brow: number,
      smile: number,
      yOff: number,
    ) => {
      vecA.x = damp(vecA.x, rx, 9.0, dt);
      vecA.y = damp(vecA.y, ry, 9.0, dt);
      vecA.z = damp(vecA.z, tilt, 9.0, dt);
      vecA.w = damp(vecA.w, brow, 9.0, dt);
      vecB.x = damp(vecB.x, smile, 9.0, dt);
      vecB.y = damp(vecB.y, yOff, 9.0, dt);
    };
    dampEye(
      headUniforms.uLeftEyeA.value,
      headUniforms.uLeftEyeB.value,
      lRx,
      lRy,
      lTilt,
      lBrow,
      lSmile,
      lYOff,
    );
    dampEye(
      headUniforms.uRightEyeA.value,
      headUniforms.uRightEyeB.value,
      rRx,
      rRy,
      rTilt,
      rBrow,
      rSmile,
      rYOff,
    );

    // Balanço leve de cabeça ao falar, no ritmo da voz.
    if (drive.state === "speaking" && !reducedMotion) {
      const hRot = headUniforms.uHeadRot.value;
      hRot.z += Math.sin(elapsed * 2.0) * 0.025 * (0.35 + voiceSmooth);
      hRot.x += Math.sin(elapsed * 3.4) * 0.01 * (0.3 + voiceSmooth);
      hRot.y += Math.sin(elapsed * 1.3) * 0.01 * (0.3 + voiceSmooth);
    }

    cycloneSmooth = damp(cycloneSmooth, thinkItOver ? 1 : 0, 2.2, dt);
    glyphUniforms.uTime.value = elapsed;
    glyphUniforms.uCyclone.value = reducedMotion ? cycloneSmooth * 0.35 : cycloneSmooth;
    glyphPoints.visible = cycloneSmooth > 0.02;

    sonarSmooth = damp(sonarSmooth, drive.state === "listening" ? 1 : 0, 3.0, dt);
    sonarRings.forEach((ring, i) => {
      const phase = (elapsed * 0.2 + i / 3) % 1;
      ring.scale.setScalar(0.75 + phase * 0.85);
      ring.material.opacity = sonarSmooth * (1 - phase) * (0.16 + voiceSmooth * 0.9);
      ring.visible = sonarSmooth > 0.02;
    });

    renderer.render(scene, camera);
  };

  renderer.render(scene, camera);
  rafId = requestAnimationFrame(animate);

  return () => {
    cancelAnimationFrame(rafId);
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("resize", onResize);
    headGeo.dispose();
    headMat.dispose();
    torsoGeo.dispose();
    torsoMat.dispose();
    baseCone.dispose();
    spikeGeo.dispose();
    spikeMat.dispose();
    glyphGeo.dispose();
    glyphMat.dispose();
    glyphTexture.dispose();
    sonarRings.forEach((ring) => {
      ring.geometry.dispose();
      ring.material.dispose();
    });
    renderer.dispose();
  };
}
