"""Fatiador incremental de frases para TTS em streaming (Fase 2).

Recebe deltas de texto do LLM e devolve frases completas para sintetizar.
Corta em ``.``, ``!``, ``?`` e ``…`` seguidos de espaço ou do fim do texto,
com proteção para abreviações, decimais, milhares, reticências, aspas e
parênteses de fechamento. Frases muito longas sem pontuação são cortadas na
última vírgula, ponto e vírgula ou espaço. Blocos de código markdown viram a
frase fixa de ``clean_text_for_tts``.
"""

from __future__ import annotations

from jarvis.speech_text import CODE_BLOCK_SPEECH, clean_text_for_tts

#: Tamanho máximo de uma frase antes do corte antecipado.
DEFAULT_MAX_SENTENCE_CHARS = 120

_ABBREVIATIONS = frozenset(
    {
        "sr",
        "sra",
        "srta",
        "dr",
        "dra",
        "prof",
        "profa",
        "eng",
        "tec",
        "etc",
        "ex",
        "av",
        "pág",
        "pag",
        "nº",
        "no",
        "vs",
        "obs",
        "fig",
        "cap",
        "art",
        "cel",
        "tel",
    }
)

_TERMINATORS = ".!?…"
_CLOSERS = "\"'”’)]»"
_EARLY_BREAKS = ",;:"


class SentenceSplitter:
    """Acumula texto e emite frases faláveis em ordem.

    Args:
        max_chars: Limite para o corte antecipado de frases sem pontuação.
    """

    def __init__(self, max_chars: int = DEFAULT_MAX_SENTENCE_CHARS) -> None:
        self.max_chars = max_chars
        self._buffer = ""

    @property
    def pending(self) -> str:
        """Texto ainda sem frase completa."""
        return self._buffer

    def feed(self, delta: str) -> list[str]:
        """Acrescenta um delta e devolve as frases completas novas."""
        if delta:
            self._buffer += delta
        return self._extract()

    def flush(self) -> list[str]:
        """Emite o restante do texto no fim do stream."""
        sentences = self._extract()
        self._close_unclosed_fence()
        sentences.extend(self._extract())
        remainder = self._buffer.strip()
        self._buffer = ""
        if remainder:
            cleaned = self._clean(remainder)
            if cleaned:
                sentences.append(cleaned)
        return sentences

    # ------------------------------------------------------------------
    # Extração
    # ------------------------------------------------------------------
    def _extract(self) -> list[str]:
        sentences: list[str] = []
        while True:
            if not self._buffer.strip():
                self._buffer = ""
                break

            fence_at = self._buffer.find("```")
            if fence_at != -1:
                if fence_at > 0:
                    prefix = self._buffer[:fence_at]
                    cut = self._find_boundary(prefix)
                    if cut is None and len(prefix) > self.max_chars:
                        cut = self._early_cut_index(prefix)
                    if cut is None:
                        close_at = self._buffer.find("```", fence_at + 3)
                        if close_at == -1:
                            break
                        self._buffer = (
                            prefix
                            + CODE_BLOCK_SPEECH
                            + ". "
                            + self._buffer[close_at + 3 :]
                        )
                        continue
                    sentence = self._clean(prefix[:cut])
                    self._buffer = prefix[cut:] + self._buffer[fence_at:]
                    if sentence:
                        sentences.append(sentence)
                    continue
                close_at = self._buffer.find("```", 3)
                if close_at == -1:
                    break
                replaced = CODE_BLOCK_SPEECH + ". "
                self._buffer = replaced + self._buffer[close_at + 3 :]
                continue

            cut = self._find_boundary(self._buffer)
            if cut is None and len(self._buffer) > self.max_chars:
                cut = self._early_cut_index(self._buffer)
            if cut is None:
                break
            sentence = self._clean(self._buffer[:cut])
            self._buffer = self._buffer[cut:].lstrip()
            if sentence:
                sentences.append(sentence)
        return sentences

    def _close_unclosed_fence(self) -> None:
        fence_at = self._buffer.find("```")
        if fence_at == -1:
            return
        close_at = self._buffer.find("```", fence_at + 3)
        if close_at == -1:
            self._buffer = (
                self._buffer[:fence_at] + CODE_BLOCK_SPEECH + "."
            )

    def _find_boundary(self, text: str) -> int | None:
        """Índice exclusivo do fim da primeira frase completa, ou ``None``."""
        index = 0
        length = len(text)
        while index < length:
            char = text[index]
            if char not in _TERMINATORS:
                index += 1
                continue

            end = index
            # Reticências, "..." ou "?!" ficam no mesmo terminador.
            while end + 1 < length and text[end + 1] in _TERMINATORS:
                if char == "." and text[end + 1] != ".":
                    break
                end += 1

            if char == ".":
                dots = end - index + 1
                if dots == 1:
                    if self._is_abbreviation(text, index):
                        index = end + 1
                        continue
                    previous = text[index - 1] if index > 0 else ""
                    following = text[end + 1] if end + 1 < length else ""
                    # Decimal "3.14" ou milhar "1.000": não é fim de frase.
                    if previous.isdigit() and following.isdigit():
                        index = end + 1
                        continue
                    # Ponto depois de dígito no fim do buffer pode virar decimal
                    # no próximo delta; espera por mais texto.
                    if previous.isdigit() and not following:
                        return None

            following = text[end + 1] if end + 1 < length else ""
            if following and not (following.isspace() or following in _CLOSERS):
                index = end + 1
                continue

            cut = end + 1
            while cut < length and text[cut] in _CLOSERS:
                cut += 1
            if following and following in _CLOSERS and cut == length:
                # Fechamento no fim do buffer: espera o resto ou o espaço.
                pass
            if not text[:cut].strip():
                index = end + 1
                continue
            return cut
        return None

    @staticmethod
    def _is_abbreviation(text: str, dot_index: int) -> bool:
        start = dot_index - 1
        while start >= 0 and (text[start].isalpha() or text[start] == "."):
            start -= 1
        token = text[start + 1 : dot_index].strip(".").lower()
        if not token:
            return False
        return token in _ABBREVIATIONS

    def _early_cut_index(self, text: str) -> int:
        limit = min(self.max_chars, len(text))
        window = text[: limit + 1]
        for separator in (",", ";", ":"):
            position = window.rfind(separator)
            if position > 0:
                return position + 1
        space = window.rfind(" ")
        if space > 0:
            return space
        return limit

    @staticmethod
    def _clean(raw: str) -> str:
        cleaned = clean_text_for_tts(raw)
        return " ".join(cleaned.split())
