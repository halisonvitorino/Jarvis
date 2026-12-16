"""Controle de mouse, teclado e atalhos.

Usa ``pyautogui`` como backend opcional. Quando o pacote não está instalado,
a rota devolve ``capability_unavailable`` e o resto do sistema continua
funcional. O controle exige ``JARVIS_AUTOMATION_INPUT_ENABLED=true``.
"""

from __future__ import annotations

import re
from typing import Any

from jarvis.automation.safety import CapabilityUnavailable, SafetyPolicy

_KEY = re.compile(r"^[A-Za-z0-9_+\-]{1,32}$")
_MAX_TEXT = 4000


def _backend() -> Any:
    try:
        import pyautogui  # type: ignore
    except ImportError as exc:
        raise CapabilityUnavailable(
            "O pacote pyautogui não está instalado. Instale o extra 'automation'."
        ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.05
    return pyautogui


def _point(x: int | None, y: int | None) -> tuple[int, int]:
    """Valida as coordenadas. ``None`` evita clique acidental em (0, 0)."""
    if x is None or y is None:
        raise ValueError("Informe as coordenadas x e y.")
    if not (0 <= x <= 100_000 and 0 <= y <= 100_000):
        raise ValueError("As coordenadas estão fora do intervalo aceito.")
    return x, y


def move_mouse(
    x: int | None, y: int | None, policy: SafetyPolicy, *, duration: float = 0.2
) -> dict[str, Any]:
    """Move o cursor para as coordenadas."""
    policy.ensure_enabled(input_control=True)
    if not 0 <= duration <= 5:
        raise ValueError("A duração deve ficar entre 0 e 5 segundos.")
    px, py = _point(x, y)
    _backend().moveTo(px, py, duration=duration)
    policy.log("input.move", f"x={px} y={py}")
    return {"action": "move", "x": px, "y": py}


def click(
    x: int | None, y: int | None, policy: SafetyPolicy, *, clicks: int = 1
) -> dict[str, Any]:
    """Clica nas coordenadas."""
    policy.ensure_enabled(input_control=True)
    if clicks not in {1, 2, 3}:
        raise ValueError("O número de cliques deve ser 1, 2 ou 3.")
    px, py = _point(x, y)
    _backend().click(px, py, clicks=clicks)
    policy.log("input.click", f"x={px} y={py} clicks={clicks}")
    return {"action": "click", "x": px, "y": py, "clicks": clicks}


def type_text(text: str, policy: SafetyPolicy) -> dict[str, Any]:
    """Digita um texto curto."""
    policy.ensure_enabled(input_control=True)
    if not text or len(text) > _MAX_TEXT:
        raise ValueError(f"O texto deve ter entre 1 e {_MAX_TEXT} caracteres.")
    _backend().write(text, interval=0.01)
    policy.log("input.type", f"{len(text)} caracteres")
    return {"action": "type", "characters": len(text)}


def hotkey(keys: list[str], policy: SafetyPolicy) -> dict[str, Any]:
    """Pressiona uma combinação de teclas, por exemplo ``['ctrl', 'c']``."""
    policy.ensure_enabled(input_control=True)
    if not 1 <= len(keys) <= 4:
        raise ValueError("Use entre 1 e 4 teclas.")
    for key in keys:
        if not _KEY.match(key):
            raise ValueError(f"Tecla inválida: {key!r}")
    _backend().hotkey(*keys)
    policy.log("input.hotkey", "+".join(keys))
    return {"action": "hotkey", "keys": keys}


def scroll(amount: int, policy: SafetyPolicy) -> dict[str, Any]:
    """Rola a roda do mouse. Valor positivo sobe, negativo desce."""
    policy.ensure_enabled(input_control=True)
    if not -100 <= amount <= 100:
        raise ValueError("A rolagem deve ficar entre -100 e 100.")
    _backend().scroll(amount)
    policy.log("input.scroll", str(amount))
    return {"action": "scroll", "amount": amount}


def dispatch(
    action: str, payload: dict[str, Any], policy: SafetyPolicy
) -> dict[str, Any]:
    """Executa uma ação de entrada a partir do corpo HTTP."""
    if action == "move":
        return move_mouse(payload.get("x"), payload.get("y"), policy)
    if action == "click":
        return click(
            payload.get("x"),
            payload.get("y"),
            policy,
            clicks=int(payload.get("clicks") or 1),
        )
    if action == "type":
        return type_text(str(payload.get("text") or ""), policy)
    if action == "hotkey":
        return hotkey([str(item) for item in payload.get("keys") or []], policy)
    if action == "scroll":
        return scroll(int(payload.get("amount") or 0), policy)
    raise ValueError(f"Ação de entrada desconhecida: {action}")
