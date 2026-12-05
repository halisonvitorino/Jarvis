"""Análise pura de áudio (RMS e bandas de frequência).

Extraído de ``/ws/voice`` para ser testável sem WebSocket. Nenhuma função aqui
mantém estado: recebem amostras e devolvem números.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np

BAND_GAIN = 5.0
VOLUME_GAIN = 10.0
DEFAULT_FFT_SIZE = 256


def compute_rms(samples: Sequence[float]) -> float:
    """RMS das amostras (0.5 de amplitude em seno → ~0.3536)."""
    array = np.asarray(samples, dtype=np.float32)
    if array.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(array**2)))


def compute_volume(samples: Sequence[float]) -> float:
    """Volume normalizado em 0..1 para o visual do orb."""
    return min(1.0, compute_rms(samples) * VOLUME_GAIN)


def compute_bands(
    samples: Sequence[float],
    n_bands: int = 16,
    fft_size: int = DEFAULT_FFT_SIZE,
) -> list[float]:
    """Energia por banda, normalizada em 0..1.

    Divide o espectro em ``n_bands`` faixas iguais, cada uma de verdade (a
    implementação antiga calculava 8 bandas e preenchia as outras 8 com zero).
    """
    if n_bands <= 0:
        raise ValueError("n_bands deve ser positivo")

    array = np.asarray(samples, dtype=np.float32)
    if array.size < fft_size:
        return [0.0] * n_bands

    windowed = array * np.hanning(array.size)
    magnitudes = np.abs(np.fft.rfft(windowed, n=fft_size))[: fft_size // 2]

    band_size = max(1, magnitudes.size // n_bands)
    bands: list[float] = []
    for indice in range(n_bands):
        inicio = indice * band_size
        fim = min((indice + 1) * band_size, magnitudes.size)
        if inicio >= fim:
            bands.append(0.0)
            continue
        valor = float(np.mean(magnitudes[inicio:fim]))
        bands.append(min(1.0, valor * BAND_GAIN))
    return bands


def envelope_from_wav(
    wav_bytes: bytes,
    frame_ms: int = 40,
    n_bands: int = 8,
) -> list[dict[str, object]]:
    """Envelopes reais de um WAV: RMS e bandas por quadro (D-008).

    Cada quadro vira um evento ``audio`` do orb. Sem áudio, a lista é vazia e
    o cliente mantém a esfera em repouso.

    Args:
        wav_bytes: Conteúdo de um arquivo WAV.
        frame_ms: Duração de cada quadro em milissegundos.
        n_bands: Número de bandas por quadro.

    Returns:
        Lista de dicionários com ``rms`` e ``bands``.
    """
    import io
    import wave

    if not wav_bytes:
        return []

    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
            channels = wav_file.getnchannels()
            width = wav_file.getsampwidth()
            rate = wav_file.getframerate()
            frames = wav_file.readframes(wav_file.getnframes())
    except (wave.Error, EOFError):
        return []

    if width != 2 or rate <= 0:
        return []

    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)

    frame_size = max(1, int(rate * frame_ms / 1000))
    envelopes: list[dict[str, object]] = []
    for start in range(0, samples.size, frame_size):
        window = samples[start : start + frame_size]
        envelopes.append(
            {
                "rms": compute_volume(window),
                "bands": compute_bands(window, n_bands=n_bands, fft_size=64),
            }
        )
    return envelopes
