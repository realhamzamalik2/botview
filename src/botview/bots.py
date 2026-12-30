"""The AI crawlers BotView knows about.

User-Agent strings come from each vendor's own documentation, checked on 2026-12-30:

* OpenAI      https://developers.openai.com/api/docs/bots
* Anthropic   https://support.claude.com/en/articles/8896518
* Perplexity  https://docs.perplexity.ai/docs/resources/perplexity-crawlers
* Google      https://developers.google.com/crawling/docs/crawlers-fetchers/google-common-crawlers

Anthropic documents only the bot names, so the full strings for its three bots follow the
pattern the other vendors use. Servers match on the name, which is the documented part.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from botview import __version__

Role = Literal["search", "training", "user", "control"]

CHROME = "140.0.0.0"
TOOL_TOKEN = "BotView"
TOOL_UA = f"{TOOL_TOKEN}/{__version__} (+https://github.com/realhamzamalik2/botview)"

ROLE_MEANING: dict[str, str] = {
    "search": "Builds the index that AI answers cite. Blocking it removes you from those answers.",
    "training": "Collects text for model training. Blocking it is a policy choice, not a GEO loss.",
    "user": "Opens a page live because a person asked about it.",
    "control": "Only a robots.txt switch. No crawler visits under this name.",
}


@dataclass(frozen=True)
class Bot:
    name: str
    vendor: str
    role: Role
    user_agent: str | None  # None: exists only as a robots.txt token
    note: str = ""
    ignores_robots: bool = False
    renders_js: bool = False


def _anthropic(name: str) -> str:
    return f"Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; {name}/1.0)"


def _openai(name: str, version: str, path: str) -> str:
    return (
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
        f"compatible; {name}/{version}; +https://openai.com/{path}"
    )


BOTS: tuple[Bot, ...] = (
    Bot(
        "OAI-SearchBot",
        "OpenAI",
        "search",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36; compatible; "
        "OAI-SearchBot/1.4; +https://openai.com/searchbot",
        "Decides whether you can appear in ChatGPT search answers.",
    ),
    Bot(
        "GPTBot",
        "OpenAI",
        "training",
        _openai("GPTBot", "1.4", "gptbot"),
        "Training only. Blocking it does not remove you from ChatGPT search.",
    ),
    Bot(
        "ChatGPT-User",
        "OpenAI",
        "user",
        _openai("ChatGPT-User", "1.0", "bot"),
        "OpenAI says robots.txt rules may not apply to it.",
        ignores_robots=True,
    ),
    Bot(
        "Claude-SearchBot",
        "Anthropic",
        "search",
        _anthropic("Claude-SearchBot"),
        "Improves Claude's search results.",
    ),
    Bot("ClaudeBot", "Anthropic", "training", _anthropic("ClaudeBot"), "Training only."),
    Bot(
        "Claude-User",
        "Anthropic",
        "user",
        _anthropic("Claude-User"),
        "Fetches a page when a Claude user asks. Honours robots.txt.",
    ),
    Bot(
        "PerplexityBot",
        "Perplexity",
        "search",
        "Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
        "Decides whether you can be linked in Perplexity answers.",
    ),
    Bot(
        "Perplexity-User",
        "Perplexity",
        "user",
        "Mozilla/5.0 (compatible; Perplexity-User/1.0; +https://perplexity.ai/perplexity-user)",
        "Perplexity says it generally ignores robots.txt.",
        ignores_robots=True,
    ),
    Bot(
        "Googlebot",
        "Google",
        "search",
        "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{CHROME} Mobile Safari/537.36 "
        "(compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        "Runs JavaScript in a later pass, so this raw view is only its first look.",
        renders_js=True,
    ),
    Bot(
        "Google-Extended",
        "Google",
        "control",
        None,
        "Controls Gemini training and grounding. Does not affect Google Search.",
    ),
    Bot(
        "Applebot-Extended",
        "Apple",
        "control",
        None,
        "Controls use of Applebot data for Apple's AI training.",
    ),
)

BY_NAME = {b.name.lower(): b for b in BOTS}

# The bots in the original idea, plus the search twin of ClaudeBot.
CORE = ("OAI-SearchBot", "GPTBot", "Claude-SearchBot", "ClaudeBot", "PerplexityBot", "Googlebot")


def select(spec: str | None) -> list[Bot]:
    """Turn 'core', 'all' or 'GPTBot,ClaudeBot' into bots that can be fetched."""
    spec = (spec or "core").strip()
    if spec.lower() == "all":
        return [b for b in BOTS if b.user_agent]
    names = CORE if spec.lower() == "core" else [s.strip() for s in spec.split(",") if s.strip()]
    chosen: list[Bot] = []
    for name in names:
        bot = BY_NAME.get(name.lower())
        if bot is None:
            known = ", ".join(b.name for b in BOTS if b.user_agent)
            raise ValueError(f"Unknown bot '{name}'. Choose from: {known}, or use core / all.")
        if bot.user_agent is None:
            raise ValueError(
                f"{bot.name} is only a robots.txt token and never fetches pages. "
                "Its robots.txt verdict is always in the report."
            )
        if bot not in chosen:
            chosen.append(bot)
    if not chosen:
        raise ValueError("No bots selected.")
    return chosen
