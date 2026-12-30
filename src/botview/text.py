"""Tokenising that treats Korean, Japanese and Chinese fairly."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence

_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f"
# Han and kana have no spaces, so each character is a token. Hangul uses spaces like English.
_TOKEN = re.compile(rf"[{_CJK}]|[^\W_{_CJK}]+")
_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_LETTER = re.compile(r"[^\W\d_]")

SHINGLE = 3


def normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(normalise(text))


def pieces(text: str) -> list[tuple[str, int]]:
    """Split original text into (piece, number of tokens it holds), keeping every character."""
    return [(p, len(tokens(p))) for p in re.findall(rf"[{_CJK}]|[^\s{_CJK}]+|\s+", text)]


class TokenIndex:
    """Answers "does this run of words also appear over there?" in linear time."""

    def __init__(self, streams: Iterable[Sequence[str]]):
        self.grams: list[set[tuple[str, ...]]] = [set() for _ in range(SHINGLE + 1)]
        self.count = 0
        for stream in streams:
            self.count += len(stream)
            for n in range(1, SHINGLE + 1):
                self.grams[n].update(zip(*(stream[i:] for i in range(n)), strict=False))

    def mask(self, toks: Sequence[str]) -> list[bool]:
        """True for each token that is part of a matching run of up to three words."""
        n = min(SHINGLE, len(toks))
        found = [False] * len(toks)
        if n == 0:
            return found
        for i in range(len(toks) - n + 1):
            if tuple(toks[i : i + n]) in self.grams[n]:
                found[i : i + n] = [True] * n
        return found


def dominant_script(text: str) -> str | None:
    """Best guess of 'ko', 'ja' or 'zh' when that script dominates, else None."""
    letters = len(_LETTER.findall(text))
    if letters < 40:
        return None
    hangul, kana, han = (len(p.findall(text)) for p in (_HANGUL, _KANA, _HAN))
    if hangul / letters > 0.3:
        return "ko"
    if (kana + han) / letters > 0.3:
        return "ja" if kana > han * 0.1 else "zh"
    return None
