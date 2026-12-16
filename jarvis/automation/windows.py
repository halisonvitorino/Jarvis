"""Listagem, foco e movimentação de janelas.

O backend padrão usa a API Win32 por ``ctypes``. Os testes injetam um backend
simples, então nenhuma janela real é tocada durante a suíte.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Protocol

from jarvis.automation.safety import CapabilityUnavailable, SafetyPolicy

_MAX_WINDOWS = 200


class WindowBackend(Protocol):
    """Contrato mínimo do backend de janelas."""

    def list_windows(self) -> list[dict[str, Any]]: ...

    def focus(self, window_id: int) -> None: ...

    def move(
        self, window_id: int, x: int, y: int, width: int, height: int
    ) -> None: ...


class CtypesWindowBackend:
    """Backend Win32. Importa ``ctypes.windll`` apenas quando usado."""

    def __init__(self) -> None:
        if os.name != "nt" or sys.platform != "win32":
            raise CapabilityUnavailable("O controle de janelas exige Windows.")
        import ctypes

        user32 = ctypes.windll.user32
        # Sem argtypes, um HWND grande pode ser truncado para ``int``.
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        user32.IsWindowVisible.restype = ctypes.c_bool
        user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_int,
        ]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.EnumWindows.argtypes = [
            ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p),
            ctypes.c_void_p,
        ]
        user32.EnumWindows.restype = ctypes.c_bool
        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        user32.SetForegroundWindow.restype = ctypes.c_bool
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.ShowWindow.restype = ctypes.c_bool
        user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
        user32.BringWindowToTop.restype = ctypes.c_bool
        user32.MoveWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_bool,
        ]
        user32.MoveWindow.restype = ctypes.c_bool
        self._user32 = user32

    def list_windows(self) -> list[dict[str, Any]]:
        import ctypes

        windows: list[dict[str, Any]] = []
        user32 = self._user32
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            windows.append({"id": int(hwnd or 0), "title": buffer.value})
            return True

        user32.EnumWindows(enum_proc(callback), None)
        return windows

    def focus(self, window_id: int) -> None:
        """Traz a janela para a frente.

        O Windows recusa ``SetForegroundWindow`` quando quem chama não está em
        primeiro plano. Restaurar a janela e trazê-la para o topo antes da
        chamada resolve a maioria dos casos.
        """
        user32 = self._user32
        user32.ShowWindow(window_id, 9)  # SW_RESTORE
        user32.BringWindowToTop(window_id)
        if not user32.SetForegroundWindow(window_id):
            raise CapabilityUnavailable("O Windows recusou o foco da janela.")

    def move(self, window_id: int, x: int, y: int, width: int, height: int) -> None:
        if not self._user32.MoveWindow(window_id, x, y, width, height, True):
            raise CapabilityUnavailable("O Windows recusou mover a janela.")


_backend: WindowBackend | None = None


def _get_backend() -> WindowBackend:
    global _backend
    if _backend is None:
        _backend = CtypesWindowBackend()
    return _backend


def set_backend(backend: WindowBackend | None) -> None:
    """Troca o backend. Usado pelos testes."""
    global _backend
    _backend = backend


def list_windows(policy: SafetyPolicy) -> dict[str, Any]:
    """Lista janelas visíveis."""
    policy.ensure_enabled()
    windows = _get_backend().list_windows()
    return {"windows": windows[:_MAX_WINDOWS]}


def _window_id(window_id: int) -> int:
    if window_id <= 0:
        raise ValueError("O identificador da janela deve ser positivo.")
    return window_id


def focus_window(window_id: int, policy: SafetyPolicy) -> dict[str, Any]:
    """Traz uma janela para a frente."""
    policy.ensure_enabled()
    _get_backend().focus(_window_id(window_id))
    policy.log("windows.focus", f"id={window_id}")
    return {"action": "focus", "id": window_id}


def move_window(
    window_id: int,
    x: int,
    y: int,
    width: int,
    height: int,
    policy: SafetyPolicy,
) -> dict[str, Any]:
    """Move e redimensiona uma janela."""
    policy.ensure_enabled()
    _window_id(window_id)
    if not (-100_000 <= x <= 100_000 and -100_000 <= y <= 100_000):
        raise ValueError("As coordenadas estão fora do intervalo aceito.")
    if not (1 <= width <= 20_000 and 1 <= height <= 20_000):
        raise ValueError("O tamanho da janela está fora do intervalo aceito.")
    _get_backend().move(window_id, x, y, width, height)
    policy.log("windows.move", f"id={window_id} x={x} y={y} {width}x{height}")
    return {
        "action": "move",
        "id": window_id,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }
