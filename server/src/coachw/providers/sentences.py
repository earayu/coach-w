"""Cuts the brain's streamed reply into pieces for the TTS as early as it can (COCH-28).

The first piece goes out at the first pause mark once it has at least FIRST_MIN_CHARS characters
(a comma is enough), so the athlete hears the coach while the rest is still being written; after
that only whole short sentences go, which keeps the voice's intonation natural. A very long
sentence without an end is cut at its last pause mark, or hard at MAX_CHARS.
"""

from __future__ import annotations

FIRST_MIN_CHARS = 10
FIRST_BREAKS = frozenset("。！？；，、!?;,\n")
SENTENCE_ENDS = frozenset("。！？；!?;\n")
# closing marks that belong to the piece before them: 好吗？」 / 对！！ / 慢一点……
TRAILING = frozenset("。！？；，、!?;,…）)」』”’\"'")
MAX_CHARS = 60


class SentenceChunker:
    def __init__(self) -> None:
        self._buffer = ""
        self._first = True

    def push(self, text: str) -> list[str]:
        """Pieces ready to speak after `text` arrived."""
        self._buffer += text
        out: list[str] = []
        while piece := self._next():
            out.append(piece)
        return out

    def flush(self) -> list[str]:
        """Whatever is left when the reply ends."""
        rest, self._buffer = self._buffer.strip(), ""
        if rest:
            self._first = False
            return [rest]
        return []

    def _next(self) -> str | None:
        buf = self._buffer
        breaks = FIRST_BREAKS if self._first else SENTENCE_ENDS
        start = len(buf) - len(buf.lstrip())
        for i in range(start, len(buf)):
            if buf[i] not in breaks:
                continue
            end = self._after_trailing(buf, i)
            if end == len(buf):
                # the mark may still be followed by more of its kind ("？！", "……")
                return None
            if self._first and len(buf[start:end].strip()) < FIRST_MIN_CHARS:
                continue
            return self._take(end)
        if len(buf) - start > MAX_CHARS:
            pauses = [i for i in range(start, start + MAX_CHARS) if buf[i] in FIRST_BREAKS]
            return self._take(pauses[-1] + 1 if pauses else start + MAX_CHARS)
        return None

    @staticmethod
    def _after_trailing(buf: str, i: int) -> int:
        end = i + 1
        while end < len(buf) and buf[end] in TRAILING:
            end += 1
        return end

    def _take(self, end: int) -> str:
        piece, self._buffer = self._buffer[:end].strip(), self._buffer[end:]
        self._first = False
        return piece
