"""Cache de síntese para frases fixas do sistema (Fase 5).

Só frases do próprio sistema entram no cache (saudação da Wake Word e frases
de espera). Fala do usuário nunca é cacheada.
"""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock

from jarvis.voice.filler import DEFAULT_FILLER_PHRASES

#: Resposta fixa da Wake Word no frontend.
WAKE_REPLY_TEXT = "Sim, Halison?"
#: Frases que podem ser cacheadas.
SYSTEM_PHRASES = frozenset({WAKE_REPLY_TEXT, *DEFAULT_FILLER_PHRASES})


class TTSCache:
    """Cache LRU limitado por quantidade e por bytes."""

    def __init__(self, max_entries: int = 16, max_bytes: int = 4 * 1024 * 1024) -> None:
        self.max_entries = max(1, max_entries)
        self.max_bytes = max(0, max_bytes)
        self._items: OrderedDict[str, bytes] = OrderedDict()
        self._total_bytes = 0
        self._lock = Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    @staticmethod
    def is_cacheable(text: str) -> bool:
        """Só frases fixas do sistema podem entrar no cache."""
        return bool(text) and text.strip() in SYSTEM_PHRASES

    def get(self, text: str) -> bytes | None:
        """Devolve o WAV em cache e marca o item como usado recentemente."""
        key = text.strip()
        with self._lock:
            wav = self._items.get(key)
            if wav is not None:
                self._items.move_to_end(key)
            return wav

    def put(self, text: str, wav: bytes) -> bool:
        """Guarda o WAV se a frase for do sistema e caber no limite."""
        if not self.is_cacheable(text) or not wav or len(wav) > self.max_bytes:
            return False
        key = text.strip()
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._total_bytes -= len(previous)
            self._items[key] = wav
            self._total_bytes += len(wav)
            while (
                len(self._items) > self.max_entries
                or self._total_bytes > self.max_bytes
            ):
                _, removed = self._items.popitem(last=False)
                self._total_bytes -= len(removed)
        return True

    def clear(self) -> None:
        """Invalida o cache inteiro."""
        with self._lock:
            self._items.clear()
            self._total_bytes = 0
