"""Compare what the bot received with what a person sees."""

from __future__ import annotations

from dataclasses import dataclass, field

from botview.extract import PageFacts
from botview.text import TokenIndex, normalise, pieces, tokens

KEPT, PARTIAL, MISSING = "kept", "partial", "missing"


@dataclass
class DiffBlock:
    tag: str
    status: str
    segments: list[tuple[str, bool]]  # (text, bot can see it)
    words: int
    source: str = ""  # for missing blocks: "script", "noscript" or "late"


@dataclass
class Comparison:
    kept_percent: float = 0.0
    bot_words: int = 0
    browser_words: int = 0
    kept_words: int = 0
    missing_by_source: dict[str, int] = field(default_factory=dict)
    blocks: list[DiffBlock] = field(default_factory=list)
    missing_headings: list[tuple[int, str]] = field(default_factory=list)
    missing_links: list[tuple[str, str]] = field(default_factory=list)
    missing_images: list[str] = field(default_factory=list)
    schema_only_after_js: list[str] = field(default_factory=list)
    bot_only_words: int = 0


def kept_percent(bot: PageFacts, browser: PageFacts) -> float:
    index = TokenIndex([tokens(b.text) for b in bot.blocks])
    total = kept = 0
    for block in browser.blocks:
        mask = index.mask(tokens(block.text))
        total += len(mask)
        kept += sum(mask)
    return round(100 * kept / total, 1) if total else 0.0


def _segments(text: str, mask: list[bool]) -> list[tuple[str, bool]]:
    """Colour the original text by word. Punctuation follows the word before it."""
    out: list[list] = []
    position = 0
    last = mask[0] if mask else True
    for piece, size in pieces(text):
        if size:
            last = all(mask[position : position + size])
            position += size
        if out and out[-1][1] == last:
            out[-1][0] += piece
        else:
            out.append([piece, last])
    return [(t, seen) for t, seen in out]


def compare(bot: PageFacts, browser: PageFacts) -> Comparison:
    index = TokenIndex([tokens(b.text) for b in bot.blocks])
    script = TokenIndex([tokens(bot.embedded_text)])
    noscript = TokenIndex([tokens(bot.noscript_text)])
    result = Comparison(bot_words=index.count)

    browser_streams = []
    for block in browser.blocks:
        toks = tokens(block.text)
        browser_streams.append(toks)
        if not toks:
            continue
        mask = index.mask(toks)
        seen = sum(mask)
        result.browser_words += len(toks)
        result.kept_words += seen
        share = seen / len(toks)
        status = KEPT if share >= 0.8 else PARTIAL if share >= 0.3 else MISSING
        source = ""
        if seen < len(toks):
            in_script, in_noscript = script.mask(toks), noscript.mask(toks)
            for i, found in enumerate(mask):
                if not found:
                    where = "script" if in_script[i] else "noscript" if in_noscript[i] else "late"
                    result.missing_by_source[where] = result.missing_by_source.get(where, 0) + 1
            if status != KEPT:
                if sum(in_script) >= 0.6 * len(toks):
                    source = "script"
                elif sum(in_noscript) >= 0.6 * len(toks):
                    source = "noscript"
                else:
                    source = "late"
        result.blocks.append(
            DiffBlock(block.tag, status, _segments(block.text, mask), len(toks), source)
        )

    if result.browser_words:
        result.kept_percent = round(100 * result.kept_words / result.browser_words, 1)

    reverse = TokenIndex(browser_streams)
    for block in bot.blocks:
        result.bot_only_words += sum(not found for found in reverse.mask(tokens(block.text)))

    bot_headings = {normalise(text) for _, text in bot.headings}
    for level, text in browser.headings:
        item = (level, text)
        if normalise(text) not in bot_headings and item not in result.missing_headings:
            result.missing_headings.append(item)
    result.missing_links = [(u, t) for u, t in browser.links.items() if u not in bot.links]
    result.missing_images = [alt for alt in browser.images if alt not in bot.images]
    result.schema_only_after_js = [t for t in browser.schema_types if t not in bot.schema_types]
    return result
