"""Análise pura de áudio extraída de ``/ws/voice`` (A-012)."""

from __future__ import annotations

import numpy as np
import pytest

from jarvis.ui.voice_analysis import compute_bands, compute_rms, compute_volume


def test_rms_de_senoide_conhecida() -> None:
    t = np.linspace(0, 1, 1024, endpoint=False)
    sinal = 0.5 * np.sin(2 * np.pi * 440 * t)

    # RMS de A*sen = A/sqrt(2) ≈ 0.3536
    assert abs(compute_rms(sinal) - 0.3536) < 0.01


def test_rms_de_silencio_e_zero() -> None:
    assert compute_rms([0.0] * 512) == 0.0
    assert compute_rms([]) == 0.0


def test_volume_e_limitado_a_um() -> None:
    assert compute_volume([1.0] * 512) == 1.0
    assert 0.0 < compute_volume([0.02] * 512) < 1.0


def test_bands_tem_16_elementos_reais_em_0_1() -> None:
    sinal = np.random.default_rng(0).standard_normal(1024).astype(np.float32)

    bands = compute_bands(sinal, n_bands=16)

    assert len(bands) == 16
    assert all(0.0 <= banda <= 1.0 for banda in bands)
    # A implementação antiga devolvia 8 bandas e 8 zeros de padding.
    assert any(banda > 0.0 for banda in bands[8:])


def test_bands_de_sinal_curto_sao_zeradas() -> None:
    assert compute_bands([0.5] * 100, n_bands=16) == [0.0] * 16


def test_bands_respeita_numero_de_bandas() -> None:
    sinal = [0.2] * 1024

    assert len(compute_bands(sinal, n_bands=8)) == 8
    assert len(compute_bands(sinal, n_bands=32)) == 32


def test_bands_rejeita_numero_invalido() -> None:
    with pytest.raises(ValueError):
        compute_bands([0.0] * 1024, n_bands=0)
