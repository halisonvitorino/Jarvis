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
