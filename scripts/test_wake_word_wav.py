#!/usr/bin/env python
"""Testa a Wake Word no servidor com um arquivo WAV gravado.

O script passa o áudio pelo mesmo caminho do WebSocket /ws/voice:

1. o áudio é dividido em blocos de 200 ms (como o navegador envia);
2. o `_WakeWindowFeeder` acumula os blocos em memória e monta janelas de
   1,5 s com avanço de 0,75 s;
3. cada janela vai para `WakeWordDetector.submit()`, que chama o provedor
   padrão (`TranscriptWakeWordProvider`), transcreve com o STT do projeto e
   compara com a palavra de ativação;
4. duas janelas seguidas acionam o callback uma vez (com cooldown de 3 s).

O callback inicia a escuta do comando (como a interface faz ao receber o
evento `wake`) e, no fim do áudio, o estado volta para a escuta da Wake Word.

Uso:
    .venv/Scripts/python.exe scripts/test_wake_word_wav.py caminho/audio.wav

Opções:
    --fake          usa um provedor falso (sem STT real) para validar o fluxo.
    --phrase TEXT   palavra de ativação (padrão: JARVIS_WAKE_WORD_PHRASE).
    --pad SEG       silêncio antes e depois do áudio (padrão: 0.75 s).
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis.core.config import load_settings  # noqa: E402
from jarvis.ui.routes_ws import (  # noqa: E402
    WAKE_SAMPLE_RATE,
    WAKE_STEP_SAMPLES,
    WAKE_WINDOW_SAMPLES,
    _WakeWindowFeeder,
)
from jarvis.voice.stt import SpeechToText  # noqa: E402
from jarvis.voice.wake_word import (  # noqa: E402
    TranscriptWakeWordProvider,
    WakeWordDetector,
)

#: Bloco enviado pelo navegador em /ws/voice: 200 ms a 16 kHz.
CHUNK_SAMPLES = 3200
#: Duração mínima do áudio com silêncio: duas janelas sobrepostas.
MIN_SECONDS = 2.6


def _read_wav(path: Path, pad_seconds: float) -> tuple[np.ndarray, int]:
    """Lê um WAV PCM 16 bits, converte para mono 16 kHz e aplica silêncio."""
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            width = wf.getsampwidth()
            rate = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
    except (OSError, wave.Error) as exc:
        raise SystemExit(f"ERRO: não foi possível ler o WAV '{path}': {exc}")

    if width != 2:
        raise SystemExit(
            "ERRO: o WAV precisa ser PCM de 16 bits. "
            "Grave em formato WAV PCM 16 bits, mono, 16 kHz (ou estéreo)."
        )

    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != WAKE_SAMPLE_RATE and samples.size:
        duration = samples.size / float(rate)
        size = max(1, int(round(duration * WAKE_SAMPLE_RATE)))
        src = np.linspace(0.0, samples.size - 1, num=samples.size, dtype=np.float64)
        dst = np.linspace(0.0, samples.size - 1, num=size, dtype=np.float64)
        samples = np.interp(dst, src, samples).astype(np.float32)

    silence = np.zeros(int(pad_seconds * WAKE_SAMPLE_RATE), dtype=np.float32)
    samples = np.concatenate([silence, samples, silence])
    minimum = int(MIN_SECONDS * WAKE_SAMPLE_RATE)
    if samples.size < minimum:
        samples = np.concatenate(
            [samples, np.zeros(minimum - samples.size, dtype=np.float32)]
        )
    return samples, rate


class _RecordingSTT:
    """Guarda o texto da última transcrição para o trace."""

    def __init__(self, inner: SpeechToText) -> None:
        self.inner = inner
        self.last_text = ""

    def transcribe_from_bytes(
        self, wav_bytes: bytes, sample_rate: int, initial_prompt: str | None = None
    ) -> str:
        self.last_text = self.inner.transcribe_from_bytes(
            wav_bytes, sample_rate, initial_prompt=initial_prompt
        )
        return self.last_text


class _FakeProvider:
    """Provedor falso: marca como acerto qualquer janela com sinal de voz."""

    def detect(self, samples: object) -> float:
        array = np.asarray(samples, dtype=np.float32)
        if array.size == 0:
            return 0.0
        return 1.0 if float(np.max(np.abs(array))) > 0.02 else 0.0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Testa a Wake Word no servidor com um arquivo WAV."
    )
    parser.add_argument("wav", help="arquivo WAV com a palavra de ativação")
    parser.add_argument("--fake", action="store_true", help="usa provedor falso")
    parser.add_argument("--phrase", default=None, help="palavra de ativação")
    parser.add_argument(
        "--pad", type=float, default=0.75, help="silêncio antes/depois em segundos"
    )
    args = parser.parse_args()

    wav_path = Path(args.wav)
    if not wav_path.exists():
        raise SystemExit(f"ERRO: arquivo não encontrado: {wav_path}")

    settings = load_settings()
    phrase = (args.phrase or settings.wake_word_phrase or "jarvis").lower()
    samples, original_rate = _read_wav(wav_path, max(0.0, args.pad))

    recorder: _RecordingSTT | None = None
    if args.fake:
        provider: object = _FakeProvider()
        provider_name = "provedor falso (sem STT real)"
    else:
        recorder = _RecordingSTT(SpeechToText())
        provider = TranscriptWakeWordProvider(recorder, wake_words=[phrase])
        provider_name = "STT real (faster-whisper, igual ao servidor)"

    detector = WakeWordDetector(wake_words=[phrase], provider=provider)
    print(
        f"Arquivo: {wav_path} ({original_rate} Hz, "
        f"{np.size(samples) / WAKE_SAMPLE_RATE:.2f} s com silêncio)"
    )
    print(f"Palavra: '{phrase}' | provedor: {provider_name}")
    print(
        f"Janela: {WAKE_WINDOW_SAMPLES / WAKE_SAMPLE_RATE:.2f} s | "
        f"avanço: {WAKE_STEP_SAMPLES / WAKE_SAMPLE_RATE:.2f} s | "
        f"limiar: {detector.threshold:.2f} | acertos seguidos: "
        f"{detector.required_hits}"
    )

    lock = threading.Lock()
    queue: list[dict[str, object]] = []
    entries: list[dict[str, object]] = []
    current: dict[str, object] = {"entry": None}
    stats = {"submitted": 0, "processed": 0, "callbacks": 0}
    state = {"name": "ESCUTANDO WAKE WORD"}

    def on_wake(_hit_phrase: str) -> None:
        with lock:
            stats["callbacks"] += 1
            entry = current.get("entry")
            if isinstance(entry, dict):
                entry["callback"] = True
            state["name"] = "ESCUTANDO COMANDO"


    detector.set_callback(on_wake)
    detector.start_listening()
    print(f"Estado inicial: {state['name']} (is_listening={detector.is_listening})")

    # Mesma entrada do /ws/voice: _WakeWindowFeeder -> detector.submit().
    feeder = _WakeWindowFeeder(detector)

    original_submit = detector.submit
    original_detect = getattr(provider, "detect")

    def submit(samples_window: object) -> None:
        if detector.is_listening:
            with lock:
                stats["submitted"] += 1
                queue.append({"index": stats["submitted"]})
        original_submit(samples_window)

    consecutive = {"n": 0}

    def detect(samples_window: object) -> float:
        with lock:
            meta = queue.pop(0) if queue else {"index": 0}
        if recorder is not None:
            recorder.last_text = ""
        score = float(original_detect(samples_window))
        if recorder is not None:
            text = recorder.last_text.strip()
        elif score >= detector.threshold:
            text = "(provedor falso: sinal de voz detectado)"
        else:
            text = "(provedor falso: silêncio)"
        hit = score >= detector.threshold
        consecutive["n"] = consecutive["n"] + 1 if hit else 0
        entry = {
            "index": meta["index"],
            "text": text,
            "score": score,
            "hit": hit,
            "streak": consecutive["n"],
            "callback": False,
        }
        with lock:
            entries.append(entry)
            current["entry"] = entry
            stats["processed"] += 1
        return score

    detector.submit = submit  # type: ignore[method-assign]
    provider.detect = detect  # type: ignore[method-assign]

    printed = 0

    def flush_trace() -> None:
        nonlocal printed
        while True:
            with lock:
                if printed >= len(entries):
                    return
                entry = dict(entries[printed])
                printed += 1
            index = int(entry["index"])
            start = (index - 1) * WAKE_STEP_SAMPLES / WAKE_SAMPLE_RATE
            end = start + WAKE_WINDOW_SAMPLES / WAKE_SAMPLE_RATE
            score = float(entry["score"])
            hit = bool(entry["hit"])
            streak = int(entry["streak"])
            print(f"\n[janela {index}] {start:.2f} s - {end:.2f} s")
            label = "STT entendeu" if recorder is not None else "Provedor falso"
            print(f'  {label}: "{entry["text"]}"')
            print(
                f"  confiança: {score:.2f} (limiar {detector.threshold:.2f}) -> "
                f"{'ACIMA' if hit else 'abaixo'}"
            )
            if not hit:
                print("  sequência: zerada -> aguardando")
            elif streak < detector.required_hits:
                print(
                    f"  sequência: {streak} de {detector.required_hits} "
                    "-> aguardando confirmação"
                )
            elif entry["callback"]:
                print(
                    f"  sequência: {streak} de {detector.required_hits} "
                    "-> CONFIRMOU"
                )
                print(
                    f"  CALLBACK disparado pela frase '{phrase}': "
                    "escuta do comando iniciada (estado: ESCUTANDO COMANDO)"
                )
            else:
                print(
                    f"  sequência: {streak} de {detector.required_hits} "
                    "-> confirmou, mas em cooldown (callback não disparou)"
                )
            sys.stdout.flush()

    def wait_idle(timeout: float = 90.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with lock:
                done = stats["processed"] >= stats["submitted"]
            if done and detector._queue.qsize() == 0:  # noqa: SLF001
                break
            time.sleep(0.01)
        else:
            raise SystemExit("ERRO: tempo esgotado ao transcrever as janelas.")
        # O callback roda logo depois de detect(); espera ele terminar.
        time.sleep(0.05)

    try:
        for offset in range(0, np.size(samples), CHUNK_SAMPLES):
            chunk = samples[offset : offset + CHUNK_SAMPLES]
            feeder.feed(chunk)
            wait_idle()
            flush_trace()
    finally:
        still_listening = detector.is_listening
        detector.stop_listening()
        flush_trace()

    callbacks = stats["callbacks"]
    print("\n--- Resultado ---")
    if callbacks:
        state["name"] = "ESCUTANDO WAKE WORD"
        print(
            "Fim do áudio: escuta do comando encerrada -> volta para "
            f"{state['name']} (is_listening={still_listening})"
        )
        print(f"Wake Word detectada {callbacks} vez(es). Callback e fluxo: OK.")
        print(
            "Observação: a escuta do comando foi simulada aqui; na interface "
            "ela abre a captura do microfone e envia o comando ao chat."
        )
        return 0
    print(
        "Nenhuma Wake Word detectada. Confira se o WAV tem a palavra "
        f"'{phrase}' com pausa antes e depois."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
