#!/usr/bin/env python
"""Compara o endpoint atual (RMS + 800 ms) com o Silero VAD do servidor (Fase 3).

Uso:
    .venv/Scripts/python.exe scripts/evaluate_vad.py
    .venv/Scripts/python.exe scripts/evaluate_vad.py --recordings pasta/gravacoes

Sem argumentos, monta 10 comandos PT-BR a partir dos WAVs de fala já gerados
em ``data/voice/output`` (ou sintetiza com Piper se não houver nenhum) e
mistura ruído de fundo (RMS 0,01) com fala normalizada (RMS 0,05). Mede:

- endpoint atual do navegador: RMS >= 0,02 por bloco + 800 ms de silêncio;
- endpoint por Silero VAD no servidor: janelas de 32 ms, limiar 0,5,
  600 ms de silêncio e 200 ms de fala mínima, com blocos de 100 ms.

Com ``--recordings DIR``, usa gravações WAV reais (16 bits, mono ou estéreo)
e compara os dois endpoints usando o último bloco com RMS >= 0,02 como
referência de fim da fala. Nada é gravado em disco.
"""

from __future__ import annotations

import argparse
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis.voice.vad import (  # noqa: E402
    VAD_SAMPLE_RATE,
    ServerVadEndpoint,
    SileroOnnxEngine,
)

#: Constantes do endpoint atual no frontend (audio-capture.ts).
CURRENT_SPEECH_RMS = 0.02
CURRENT_SILENCE_MS = 800.0
#: Bloco do AudioContext: 4096 amostras a 48 kHz (~85,3 ms).
CURRENT_BLOCK = 4096
CURRENT_BLOCK_RATE = 48000
#: Parâmetros do Silero VAD no servidor (padrões das flags).
VAD_THRESHOLD = 0.5
VAD_SILENCE_MS = 600.0
VAD_MIN_SPEECH_MS = 200.0
#: Bloco enviado pelo navegador depois da Fase 3.
CHUNK_MS = 100.0
#: Tolerância para considerar corte antes do fim real da fala.
CUT_TOLERANCE_MS = 100.0


@dataclass
class Scenario:
    name: str
    audio: np.ndarray
    true_end_ms: float
    noise_only: bool = False
    stress: bool = False


def _resample(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    if source_rate == target_rate or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    duration = samples.size / float(source_rate)
    size = max(1, int(round(duration * target_rate)))
    src = np.linspace(0.0, samples.size - 1, num=samples.size, dtype=np.float64)
    dst = np.linspace(0.0, samples.size - 1, num=size, dtype=np.float64)
    return np.interp(dst, src, samples).astype(np.float32)


def load_wav_16k(path: Path) -> np.ndarray:
    """Lê um WAV PCM 16 bits e devolve float mono a 16 kHz."""
    with wave.open(str(path), "rb") as wav_file:
        channels = wav_file.getnchannels()
        width = wav_file.getsampwidth()
        rate = wav_file.getframerate()
        raw = wav_file.readframes(wav_file.getnframes())
    if width != 2:
        raise ValueError(f"{path}: WAV precisa ser PCM de 16 bits.")
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return _resample(samples, rate, VAD_SAMPLE_RATE)


def _scale_to_rms(samples: np.ndarray, target: float) -> np.ndarray:
    current = float(np.sqrt(np.mean(np.square(samples)))) if samples.size else 0.0
    if current <= 1e-6:
        return samples
    return samples * (target / current)


def _trim_silence(
    samples: np.ndarray, *, frame_ms: float = 20.0, pad_ms: float = 20.0
) -> np.ndarray:
    """Remove silêncio inicial/final para o fim real ser o fim da fala."""
    frame = max(1, int(VAD_SAMPLE_RATE * frame_ms / 1000.0))
    if samples.size < frame:
        return samples
    overall = float(np.sqrt(np.mean(np.square(samples))))
    threshold = max(0.003, overall * 0.05)
    active: list[int] = []
    for start in range(0, samples.size - frame + 1, frame):
        block = samples[start : start + frame]
        if float(np.sqrt(np.mean(np.square(block)))) >= threshold:
            active.append(start)
    if not active:
        return samples
    pad = int(VAD_SAMPLE_RATE * pad_ms / 1000.0)
    begin = max(0, active[0] - pad)
    end = min(samples.size, active[-1] + frame + pad)
    return samples[begin:end]


def _noise(seconds: float, rms: float, seed: int) -> np.ndarray:
    generator = np.random.default_rng(seed)
    count = int(round(seconds * VAD_SAMPLE_RATE))
    raw = generator.normal(0.0, 1.0, count).astype(np.float32)
    return _scale_to_rms(raw, rms)


def build_synthetic(files: list[Path], noise_rms: float = 0.01) -> list[Scenario]:
    """10 comandos: 5 simples, 4 com pausa curta (300-500 ms) e 1 estresse."""
    clips = [_trim_silence(load_wav_16k(path)) for path in files[:6]]
    if len(clips) < 6:
        while len(clips) < 6 and clips:
            clips.append(clips[len(clips) % len(clips)])
    if not clips:
        raise SystemExit("Sem WAVs de fala para montar os comandos sintéticos.")

    def make(
        parts: list[tuple[int, float | None]],
        name: str,
        seed: int,
        *,
        stress: bool = False,
    ) -> Scenario:
        """``parts``: (índice do clipe, pausa depois em ms)."""
        lead = 0.3
        tail = 1.6
        pieces: list[np.ndarray] = [np.zeros(int(lead * VAD_SAMPLE_RATE), np.float32)]
        cursor = len(pieces[0]) / VAD_SAMPLE_RATE
        last_end = cursor
        for index, gap_ms in parts:
            clip = _scale_to_rms(clips[index], 0.05)
            pieces.append(clip)
            cursor += clip.size / VAD_SAMPLE_RATE
            last_end = cursor
            gap = (gap_ms or 0.0) / 1000.0
            if gap > 0:
                pieces.append(np.zeros(int(gap * VAD_SAMPLE_RATE), np.float32))
                cursor += gap
        pieces.append(np.zeros(int(tail * VAD_SAMPLE_RATE), np.float32))
        speech = np.concatenate(pieces)
        audio = speech + _noise(speech.size / VAD_SAMPLE_RATE, noise_rms, seed)
        return Scenario(
            name=name,
            audio=audio.astype(np.float32),
            true_end_ms=last_end * 1000.0,
            stress=stress,
        )

    scenarios: list[Scenario] = []
    for index in range(5):
        scenarios.append(make([(index, None)], f"comando {index + 1} (simples)", 10 + index))
    for offset, gap in enumerate((300.0, 400.0, 500.0, 500.0)):
        scenarios.append(
            make(
                [(offset % len(clips), gap), ((offset + 1) % len(clips), None)],
                f"comando {6 + offset} (pausa {int(gap)} ms)",
                20 + offset,
            )
        )
    scenarios.append(
        make(
            [(1 % len(clips), 700.0), (2 % len(clips), None)],
            "comando 10 (pausa longa 700 ms)",
            30,
            stress=True,
        )
    )
    noise_audio = _noise(2.5, noise_rms, 99)
    scenarios.append(
        Scenario("só ruído (sem fala)", noise_audio, true_end_ms=0.0, noise_only=True)
    )
    return scenarios


def simulate_current(audio: np.ndarray, speech_rms: float = CURRENT_SPEECH_RMS) -> float | None:
    """Endpoint do navegador: RMS por bloco + silêncio de 800 ms."""
    audio48 = _resample(audio, VAD_SAMPLE_RATE, CURRENT_BLOCK_RATE)
    last_voice_ms: float | None = None
    for start in range(0, audio48.size, CURRENT_BLOCK):
        block = audio48[start : start + CURRENT_BLOCK]
        end_ms = (start + block.size) / CURRENT_BLOCK_RATE * 1000.0
        rms = float(np.sqrt(np.mean(np.square(block)))) if block.size else 0.0
        if rms >= speech_rms:
            last_voice_ms = end_ms
        elif (
            last_voice_ms is not None
            and end_ms - last_voice_ms >= CURRENT_SILENCE_MS - 1e-6
        ):
            return round(end_ms, 1)
    return None


def simulate_vad(
    audio: np.ndarray,
    engine: SileroOnnxEngine,
    *,
    threshold: float = VAD_THRESHOLD,
    silence_ms: float = VAD_SILENCE_MS,
    min_speech_ms: float = VAD_MIN_SPEECH_MS,
) -> float | None:
    """Endpoint do servidor: blocos de 100 ms e regra do Silero VAD."""
    endpoint = ServerVadEndpoint(
        engine,
        threshold=threshold,
        silence_ms=silence_ms,
        min_speech_ms=min_speech_ms,
    )
    chunk = int(VAD_SAMPLE_RATE * CHUNK_MS / 1000.0)
    for start in range(0, audio.size, chunk):
        block = audio[start : start + chunk]
        pcm = np.clip(block * 32767.0, -32768, 32767).astype("<i2").tobytes()
        if endpoint.feed_pcm16(pcm, VAD_SAMPLE_RATE):
            return round((start + block.size) / VAD_SAMPLE_RATE * 1000.0, 1)
    return None


def _latency(endpoint_ms: float | None, truth_ms: float) -> float | None:
    if endpoint_ms is None:
        return None
    return round(endpoint_ms - truth_ms, 1)


def _format(value: float | None) -> str:
    return "—" if value is None else f"{value:+.0f} ms"


def run_synthetic(
    engine: SileroOnnxEngine,
    files: list[Path],
    noise_rms: float,
    *,
    threshold: float = VAD_THRESHOLD,
    silence_ms: float = VAD_SILENCE_MS,
    min_speech_ms: float = VAD_MIN_SPEECH_MS,
) -> int:
    scenarios = build_synthetic(files, noise_rms=noise_rms)
    if not any(s.noise_only for s in scenarios):
        scenarios.append(
            Scenario(
                "só ruído (sem fala)",
                _noise(2.5, noise_rms, 99),
                true_end_ms=0.0,
                noise_only=True,
            )
        )
    print("| Cenário | Fim real | Atual (RMS+800) | VAD Silero | Ganho | Corte? |")
    print("| --- | ---: | ---: | ---: | ---: | --- |")
    cuts_current = 0
    cuts_vad = 0
    stress_note = ""
    current_latencies: list[float] = []
    vad_latencies: list[float] = []
    typical_count = 0
    for scenario in scenarios:
        current_at = simulate_current(scenario.audio)
        vad_at = simulate_vad(
            scenario.audio,
            engine,
            threshold=threshold,
            silence_ms=silence_ms,
            min_speech_ms=min_speech_ms,
        )
        if scenario.noise_only:
            print(
                f"| {scenario.name} | — | {_format(current_at)} | {_format(vad_at)} | — | "
                f"{'falso endpoint' if current_at is not None or vad_at is not None else 'ok'} |"
            )
            continue
        current_lat = _latency(current_at, scenario.true_end_ms)
        vad_lat = _latency(vad_at, scenario.true_end_ms)
        current_cut = current_at is not None and current_at < scenario.true_end_ms - CUT_TOLERANCE_MS
        vad_cut = vad_at is not None and vad_at < scenario.true_end_ms - CUT_TOLERANCE_MS
        if scenario.stress:
            stress_note = (
                f"estresse ({scenario.name}): "
                f"atual {'corta' if current_cut else 'ok'}, "
                f"VAD {'corta' if vad_cut else 'ok'}"
            )
        else:
            typical_count += 1
            cuts_current += int(current_cut)
            cuts_vad += int(vad_cut)
            if current_lat is not None:
                current_latencies.append(current_lat)
            if vad_lat is not None:
                vad_latencies.append(vad_lat)
        gain = (
            f"{current_lat - vad_lat:+.0f} ms"
            if current_lat is not None and vad_lat is not None
            else "—"
        )
        cut_label = (
            "atual" if current_cut and not vad_cut else "VAD" if vad_cut and not current_cut
            else "ambos" if current_cut and vad_cut else "—"
        )
        print(
            f"| {scenario.name} | {scenario.true_end_ms:.0f} ms | "
            f"{_format(current_lat)} | {_format(vad_lat)} | {gain} | {cut_label} |"
        )
    print()
    print(
        f"Comandos típicos: {typical_count} | cortes atual={cuts_current} vad={cuts_vad} | "
        f"latência média atual={np.mean(current_latencies):.0f} ms "
        f"vad={np.mean(vad_latencies):.0f} ms | "
        f"máxima vad={np.max(vad_latencies):.0f} ms"
    )
    if stress_note:
        print(stress_note)
    return 0 if cuts_vad == 0 else 1


def run_recordings(engine: SileroOnnxEngine, directory: Path) -> int:
    wavs = sorted(directory.glob("*.wav"))
    if not wavs:
        print(f"Nenhum WAV em {directory}")
        return 2
    print("| Gravação | Fim por energia | Atual (RMS+800) | VAD Silero | Corte VAD? |")
    print("| --- | ---: | ---: | ---: | --- |")
    for path in wavs:
        audio = load_wav_16k(path)
        reference = simulate_current(audio, speech_rms=CURRENT_SPEECH_RMS)
        # Referência aproximada: último bloco (85 ms) com RMS >= 0,02.
        audio48 = _resample(audio, VAD_SAMPLE_RATE, CURRENT_BLOCK_RATE)
        last_voice = 0.0
        for start in range(0, audio48.size, CURRENT_BLOCK):
            block = audio48[start : start + CURRENT_BLOCK]
            if float(np.sqrt(np.mean(np.square(block)))) >= CURRENT_SPEECH_RMS:
                last_voice = (start + block.size) / CURRENT_BLOCK_RATE * 1000.0
        current_at = simulate_current(audio)
        vad_at = simulate_vad(audio, engine)
        cut = vad_at is not None and vad_at < last_voice - CUT_TOLERANCE_MS
        print(
            f"| {path.name} | {last_voice:.0f} ms | {_format(current_at)} | "
            f"{_format(vad_at)} | {'sim' if cut else 'não'} |"
        )
    return 0


def _speech_files() -> list[Path]:
    folder = ROOT / "data" / "voice" / "output"
    candidates: list[Path] = []
    for path in sorted(folder.glob("*.wav")):
        try:
            with wave.open(str(path), "rb") as wav_file:
                duration = wav_file.getnframes() / float(wav_file.getframerate() or 1)
                width = wav_file.getsampwidth()
        except (OSError, wave.Error, EOFError, ZeroDivisionError):
            continue
        if width == 2 and 0.8 <= duration <= 4.5:
            candidates.append(path)
    return candidates


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--recordings",
        type=Path,
        help="Pasta com gravações WAV reais; sem ela roda o conjunto sintético.",
    )
    parser.add_argument("--noise-rms", type=float, default=0.01)
    parser.add_argument("--vad-threshold", type=float, default=VAD_THRESHOLD)
    parser.add_argument("--vad-silence-ms", type=float, default=VAD_SILENCE_MS)
    parser.add_argument("--vad-min-speech-ms", type=float, default=VAD_MIN_SPEECH_MS)
    parser.add_argument("--list-files", action="store_true")
    args = parser.parse_args()

    files = _speech_files()
    if args.list_files:
        for path in files:
            print(path)
        return 0
    if not files and args.recordings is None:
        print("ERRO: nenhum WAV de fala curto em data/voice/output.", file=sys.stderr)
        return 2

    engine = SileroOnnxEngine()
    try:
        engine.ensure_loaded()
    except Exception as exc:  # noqa: BLE001
        print(f"ERRO: Silero VAD indisponível ({exc}).", file=sys.stderr)
        return 2

    if args.recordings is not None:
        return run_recordings(engine, args.recordings)
    return run_synthetic(
        engine,
        files,
        args.noise_rms,
        threshold=args.vad_threshold,
        silence_ms=args.vad_silence_ms,
        min_speech_ms=args.vad_min_speech_ms,
    )


if __name__ == "__main__":
    raise SystemExit(main())
