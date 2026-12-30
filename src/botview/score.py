"""The AI readability score. Every point is explainable, and lost points become fixes."""

from __future__ import annotations

from dataclasses import dataclass, field

from botview.compare import Comparison
from botview.extract import PageFacts

WEIGHTS = {"Text": 45, "Access": 20, "Structure": 15, "Metadata": 10, "Schema": 10}


@dataclass
class Fix:
    title: str
    detail: str
    points: float


@dataclass
class Score:
    total: int = 0
    parts: dict[str, float] = field(default_factory=dict)
    fixes: list[Fix] = field(default_factory=list)
    cap: str = ""  # why the total was limited, if it was
    kept_out: int = 0  # AI search bots shut out by robots.txt or noindex
    search_bots: int = 0

    @property
    def grade(self) -> str:
        if self.kept_out and self.kept_out == self.search_bots:
            return "No AI search bot may use this page"
        if self.kept_out and self.total >= 30:
            return f"{self.kept_out} of {self.search_bots} AI search bots are kept out"
        if self.total >= 85:
            return "AI bots can read this page"
        if self.total >= 60:
            return "AI bots miss some of this page"
        if self.total >= 30:
            return "AI bots miss most of this page"
        return "AI bots can barely read this page"


@dataclass
class BotAccess:
    name: str
    allowed: bool
    status: int | None
    readable: bool
    noindex: bool
    rule: str


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _framework_hint(framework: str) -> str:
    return {
        "Next.js": "In Next.js, fetch this data in a server component or getStaticProps.",
        "Nuxt": "In Nuxt, keep ssr: true and load this data with useFetch or useAsyncData.",
        "React": "For a plain React app, prerender the page at build time or move to a "
        "framework with server rendering.",
        "Vue": "For a plain Vue app, prerender the page or move to Nuxt.",
        "Angular": "In Angular, turn on server-side rendering with ng add @angular/ssr.",
        "SvelteKit": "In SvelteKit, remove ssr = false and load the data in +page.server.",
        "Ember": "In Ember, turn on server rendering with FastBoot.",
        "Gatsby": "In Gatsby, move this content into page queries so it is in the built HTML.",
    }.get(framework, "Render this content on the server, or prerender the page to static HTML.")


def score(
    bot: PageFacts, browser: PageFacts, diff: Comparison, search_bots: list[BotAccess]
) -> Score:
    parts: dict[str, float] = {}
    fixes: list[Fix] = []

    # Text: the share of visible words that the bot receives.
    parts["Text"] = WEIGHTS["Text"] * diff.kept_percent / 100
    lost = WEIGHTS["Text"] - parts["Text"]
    if diff.kept_percent < 90:
        missing = diff.browser_words - diff.kept_words
        if diff.missing_by_source.get("script", 0) > 0.5 * missing:
            fixes.append(
                Fix(
                    "Move text out of JavaScript data and into the HTML",
                    f"{missing:,} of {diff.browser_words:,} visible words are missing from the raw "
                    "HTML, but most of them are already in the file, locked inside <script> data. "
                    + _framework_hint(bot.framework),
                    lost,
                )
            )
        else:
            fixes.append(
                Fix(
                    "Render the main content on the server"
                    if diff.kept_percent < 60
                    else "Put the rest of the text in the raw HTML",
                    f"{missing:,} of {diff.browser_words:,} visible words only appear after "
                    "JavaScript runs, so most AI bots never see them. "
                    + _framework_hint(bot.framework),
                    lost,
                )
            )

    # Access: can the bots that feed AI answers open the page at all?
    open_bots = [b for b in search_bots if b.allowed and b.readable and not b.noindex]
    # A refused request costs half, not all: some servers turn away imitators by IP address but
    # let the vendor's real crawler in, and a test from your computer cannot tell the two apart.
    refused = [b for b in search_bots if b.allowed and not b.readable]
    per_bot = WEIGHTS["Access"] / max(1, len(search_bots))
    parts["Access"] = (
        per_bot * (len(open_bots) + len(refused) / 2) if search_bots else WEIGHTS["Access"]
    )
    blocked = [b for b in search_bots if not b.allowed]
    if blocked:
        # Opening the page again also lifts the limit on the total.
        everyone = len(blocked) == len(search_bots)
        lifted = 40 if everyone else 25 if len(blocked) * 2 >= len(search_bots) else 0
        fixes.append(
            Fix(
                f"Allow {_names([b.name for b in blocked])} in robots.txt",
                f'The rule "{blocked[0].rule}" stops '
                f"{'this bot' if len(blocked) == 1 else 'these bots'} from reading the page. "
                "These are search bots, so blocking them can remove you from AI answers.",
                per_bot * len(blocked) + lifted,
            )
        )
    if refused:
        codes = sorted({str(b.status) if b.status else "no answer" for b in refused})
        fixes.append(
            Fix(
                f"Check the firewall for {_names([b.name for b in refused])}",
                f"robots.txt allows {'it' if len(refused) == 1 else 'them'}, but the server "
                f"did not return a readable page ({', '.join(codes)}). A firewall may be turning "
                "AI crawlers away, or only turning away imitators like this test. Look for the "
                "real bot in your server or CDN logs.",
                per_bot * len(refused) / 2 + (40 if len(refused) == len(search_bots) else 0),
            )
        )
    noindex = [b for b in search_bots if b.noindex]
    if noindex:
        fixes.append(
            Fix(
                "Remove noindex if you want this page cited",
                f"A noindex rule applies to {_names([b.name for b in noindex])}.",
                per_bot * len(noindex) + (30 if len(noindex) == len(search_bots) else 0),
            )
        )

    # Structure: headings and links, which give the text its outline.
    h1 = [t for level, t in browser.headings if level == 1]
    lost_h1 = [t for level, t in diff.missing_headings if level == 1]
    sub = [t for level, t in browser.headings if level > 1]
    lost_sub = [t for level, t in diff.missing_headings if level > 1]
    h1_points = 5.0 * (1 - min(1, len(lost_h1) / len(h1))) if h1 else 1.0
    sub_points = 5.0 * (1 - min(1, len(lost_sub) / len(sub))) if sub else 5.0
    link_points = 5.0 * (1 - len(diff.missing_links) / len(browser.links)) if browser.links else 5.0
    parts["Structure"] = h1_points + sub_points + link_points
    if lost_h1 or lost_sub:
        example = (lost_h1 or lost_sub)[0]
        fixes.append(
            Fix(
                "Put headings in the raw HTML",
                f"{len(diff.missing_headings)} of {len(browser.headings)} headings "
                f"{'appears' if len(diff.missing_headings) == 1 else 'appear'} only "
                f'after JavaScript runs, for example "{example[:80]}".',
                (5 - h1_points) + (5 - sub_points),
            )
        )
    elif not h1:
        fixes.append(
            Fix("Add one H1 heading", "The page has no H1, so its topic is not stated.", 4)
        )
    if link_points < 4:
        fixes.append(
            Fix(
                "Use plain <a href> links in the raw HTML",
                f"{len(diff.missing_links)} of {len(browser.links)} links are invisible to bots, "
                "so the pages behind them are harder to discover.",
                5 - link_points,
            )
        )

    # Metadata.
    title, description = 4.0 if bot.title else 0.0, 3.0 if bot.description else 0.0
    canonical = 3.0 if bot.canonical else 0.0
    parts["Metadata"] = title + description + canonical
    absent = [
        name
        for name, value in (
            ("title", bot.title),
            ("meta description", bot.description),
            ("canonical link", bot.canonical),
        )
        if not value
    ]
    if absent:
        fixes.append(
            Fix(
                f"Add the {_names(absent)} to the raw HTML",
                "Bots use these to label the page and to pick the right URL to cite.",
                WEIGHTS["Metadata"] - parts["Metadata"],
            )
        )

    # Schema.
    if bot.schema_types:
        parts["Schema"] = 10.0
        if diff.schema_only_after_js:
            parts["Schema"] = 7.0
    elif bot.microdata_types:
        parts["Schema"] = 7.0
    elif browser.schema_types:
        parts["Schema"] = 0.0
    else:
        parts["Schema"] = 4.0
    if diff.schema_only_after_js:
        fixes.append(
            Fix(
                "Print JSON-LD schema in the raw HTML",
                f"{_names(diff.schema_only_after_js[:4])} schema is added by JavaScript, so bots "
                "that skip JavaScript never receive it.",
                WEIGHTS["Schema"] - parts["Schema"],
            )
        )
    elif not bot.schema_types and not bot.microdata_types:
        fixes.append(
            Fix(
                "Add JSON-LD schema",
                "No structured data was found. Article, Product, Organization or FAQPage markup "
                "helps search indexes understand the page.",
                WEIGHTS["Schema"] - parts["Schema"],
            )
        )

    total = sum(parts.values())
    shut_out = [b for b in search_bots if not b.allowed or b.noindex]
    limits = []
    if diff.kept_percent < 10:
        limits.append((25, "the bot receives almost none of the text"))
    if search_bots and len(refused) == len(search_bots):
        limits.append((50, "the server refused every AI search bot tested"))
    elif search_bots and not open_bots:
        limits.append((15, "no AI search bot can use this page"))
    elif shut_out and len(shut_out) * 2 >= len(search_bots):
        limits.append((60, "at least half of the AI search bots are kept out"))
    limit, reason = min(limits, default=(100, ""))
    cap = f"Limited to {limit} because {reason}." if total > limit else ""
    fixes.sort(key=lambda f: -f.points)
    rounded = {name: round(value, 1) for name, value in parts.items()}
    return Score(round(min(total, limit)), rounded, fixes, cap, len(shut_out), len(search_bots))
