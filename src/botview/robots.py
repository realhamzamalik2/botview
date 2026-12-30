"""robots.txt matching (RFC 9309) that also reports which line made the decision."""

from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlsplit


@dataclass
class Rule:
    allow: bool
    path: str
    line: int

    @property
    def text(self) -> str:
        return f"{'Allow' if self.allow else 'Disallow'}: {self.path}"


@dataclass
class Group:
    agents: list[str]
    rules: list[Rule] = field(default_factory=list)
    crawl_delay: float | None = None


@dataclass
class Verdict:
    allowed: bool
    rule: str  # the deciding line, or a plain-language reason
    line: int | None = None
    group: str | None = None  # which User-agent group applied
    explicit: bool = False  # the bot is named in robots.txt, not only covered by *
    known: bool = True  # False when robots.txt could not be reached


def _normalise(path: str) -> str:
    """Percent-encode consistently so '/한국' and '/%ED%95%9C...' compare equal."""
    return quote(unquote(path), safe="/*$?&=;:@!+,~#%()'[]")


def _matches(pattern: str, path: str) -> bool:
    pattern = _normalise(pattern)
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    regex = ".*".join(re.escape(p) for p in re.split(r"\*+", pattern))
    return re.match(regex + ("$" if anchored else ""), path, re.S) is not None


class Robots:
    def __init__(self, text: str = "", status: int | None = 200):
        self.text = text
        self.status = status
        self.groups: list[Group] = []
        self.sitemaps: list[str] = []
        self.content_signals: list[str] = []
        if status is not None and 200 <= status < 300:
            self._parse(text)

    def _parse(self, text: str) -> None:
        current: Group | None = None
        collecting_agents = False
        for number, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if not collecting_agents or current is None:
                    current = Group([])
                    self.groups.append(current)
                current.agents.append(value.lower())
                collecting_agents = True
            elif key in ("allow", "disallow"):
                collecting_agents = False
                if current is not None and value:  # an empty Disallow means "no rule"
                    current.rules.append(Rule(key == "allow", value, number))
            elif key == "crawl-delay":
                collecting_agents = False
                if current is not None:
                    with suppress(ValueError):
                        current.crawl_delay = float(value)
            elif key == "sitemap":
                self.sitemaps.append(value)
            elif key == "content-signal":
                self.content_signals.append(value)

    def _groups_for(self, token: str) -> tuple[list[Group], str | None]:
        token = token.lower()
        named = [g for g in self.groups if token in (re.split(r"[/\s]", a)[0] for a in g.agents)]
        if named:
            return named, token
        star = [g for g in self.groups if "*" in g.agents]
        return star, "*" if star else None

    def crawl_delay(self, token: str) -> float | None:
        groups, _ = self._groups_for(token)
        return max((g.crawl_delay for g in groups if g.crawl_delay is not None), default=None)

    def verdict(self, token: str, url: str) -> Verdict:
        if self.status is None:
            return Verdict(
                True, "robots.txt could not be reached, so rules are unknown", known=False
            )
        if self.status >= 500:
            return Verdict(
                False, f"robots.txt returned {self.status}: crawlers must assume blocked"
            )
        if not 200 <= self.status < 300:
            if self.status in (404, 410):
                return Verdict(True, "no robots.txt file, so everything is allowed")
            return Verdict(True, f"robots.txt was refused ({self.status}), so no rules apply")
        parts = urlsplit(url)
        path = _normalise((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        groups, label = self._groups_for(token)
        explicit = label not in (None, "*")
        group = token if explicit else label
        if path == "/robots.txt":
            return Verdict(True, "robots.txt itself is always allowed", None, group, explicit)
        hits = [r for g in groups for r in g.rules if _matches(r.path, path)]
        if not hits:
            why = "no matching rule" if groups else "no group applies to this bot"
            return Verdict(True, why, None, group, explicit)
        # Longest path wins; on a tie, Allow wins.
        best = max(hits, key=lambda r: (len(_normalise(r.path)), r.allow))
        return Verdict(best.allow, best.text, best.line, group, explicit)
