"""Runs one check from start to finish."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from botview import __version__
from botview.bots import BOTS, TOOL_TOKEN, TOOL_UA, Bot
from botview.compare import Comparison, compare, kept_percent
from botview.extract import PageFacts, extract
from botview.fetch import Fetched, Fetcher, clean_url
from botview.render import Renderer
from botview.score import BotAccess, Score, score
from botview.text import dominant_script

Progress = Callable[[str], None]


@dataclass
class BotRow:
    """One line of the per-bot table."""

    name: str
    vendor: str
    role: str
    note: str
    allowed: bool
    rule: str
    rule_line: int | None
    group: str | None
    explicit: bool
    robots_known: bool = True
    fetched: bool = False
    status: int | None = None
    challenged: bool = False
    error: str = ""
    words: int | None = None
    kept_percent: float | None = None
    bytes: int | None = None
    directives: str = ""
    noindex: bool = False
    outcome: str = ""


@dataclass
class Result:
    url: str
    final_url: str = ""
    checked_at: str = ""
    version: str = __version__
    error: str = ""
    reference: str = ""  # whose raw HTML the side-by-side view shows
    score: Score = field(default_factory=Score)
    bots: list[BotRow] = field(default_factory=list)
    diff: Comparison = field(default_factory=Comparison)
    bot: PageFacts = field(default_factory=PageFacts)
    browser: PageFacts = field(default_factory=PageFacts)
    warnings: list[str] = field(default_factory=list)
    x_robots_tag: str = ""
    content_signals: list[str] = field(default_factory=list)
    sitemaps: list[str] = field(default_factory=list)
    bot_screenshot: str = ""
    browser_screenshot: str = ""

    def to_dict(self) -> dict:
        data = asdict(self)
        for heavy in ("bot_screenshot", "browser_screenshot"):
            data.pop(heavy)
        for side in ("bot", "browser"):
            for heavy in ("embedded_text", "noscript_text", "blocks"):
                data[side].pop(heavy)
        data["score"]["grade"] = self.score.grade
        return data


_TAGGED = re.compile(r"^\s*([a-z][\w-]*)\s*:\s*(.*)$", re.I)
# Directives that themselves contain a colon and so must not be read as bot names.
_VALUED = {"max-snippet", "max-image-preview", "max-video-preview", "unavailable_after"}


def directives_for(bot: str, facts: PageFacts, header: str) -> str:
    """Combine meta robots and X-Robots-Tag rules that apply to one bot."""
    found: list[str] = []
    scope = "*"
    for part in header.split(","):
        tagged = _TAGGED.match(part)
        if tagged and tagged[1].lower() not in _VALUED:
            scope, part = tagged[1].lower(), tagged[2]
        if part.strip() and scope in ("*", bot.lower()):
            found.append(part.strip().lower())
    for name in ("robots", bot.lower()):
        found += [d.strip() for d in facts.robots_meta.get(name, "").split(",") if d.strip()]
    return ", ".join(dict.fromkeys(found))


def _is_noindex(directives: str) -> bool:
    return bool({"noindex", "none"} & {d.strip() for d in directives.split(",")})


def _outcome(row: BotRow, fetched: Fetched | None) -> str:
    if not row.robots_known and fetched is None:
        return "Not tested"
    if row.role == "control":
        return "Allowed to use your content" if row.allowed else "Told not to use your content"
    if fetched is None:
        return "Blocked by robots.txt, so not fetched" if not row.allowed else "Not tested"
    if fetched.error:
        return "No answer from the server"
    if fetched.challenged:
        return "Got a bot challenge instead of the page"
    if fetched.status and fetched.status >= 400:
        return f"Allowed by robots.txt, but the server said {fetched.status}"
    if not fetched.is_html:
        return "The address is not a web page"
    if row.noindex:
        return "Can read it, but noindex applies"
    return "Can read the page"


def _raw_problem(raw: Fetched) -> str:
    """Why there is no raw HTML to compare, in plain words. Never guess what bots would see."""
    if raw.error:
        if re.search(r"getaddrinfo|name or service|nodename|name resolution", raw.error, re.I):
            return "This website was not found. Check the address for typing mistakes."
        return f"The website did not answer ({raw.error})."
    if raw.status in (404, 410):
        return f"This page does not exist on the website (status {raw.status})."
    if not raw.is_html:
        return "This address is a file, not a web page."
    if not raw.readable:
        reason = "sent a bot check" if raw.challenged else f"answered with status {raw.status}"
        return (
            f"The server {reason} for every request made without a full browser, so the raw HTML "
            "could not be compared. Real AI bots may get the same answer. The site owner can "
            "check the firewall or CDN logs."
        )
    return ""


def _language_warnings(bot: PageFacts, browser: PageFacts, raw: Fetched) -> list[str]:
    out = []
    script = dominant_script(browser.text)
    names = {"ko": "Korean", "ja": "Japanese", "zh": "Chinese"}
    lang = bot.lang.lower()
    if not lang:
        out.append("The raw HTML has no lang attribute, so bots must guess the language.")
    elif script and not lang.startswith(script):
        out.append(f'The text is mostly {names[script]}, but the page says lang="{bot.lang}".')
    header = re.search(r"charset=\"?([\w-]+)", raw.headers.get("content-type", ""), re.I)
    declared = (header[1].lower() if header else "") or bot.charset
    if not declared:
        out.append("No character encoding is declared. Non-English text may be garbled for bots.")
    elif declared.replace("-", "") not in ("utf8", "usascii"):
        out.append(f"The page uses {declared} instead of UTF-8, which some bots decode badly.")
    if raw.html.count("\ufffd") > 5:
        out.append("Some characters could not be decoded with the declared encoding.")
    return out


def check(
    url: str,
    bots: list[Bot],
    fetcher: Fetcher,
    renderer: Renderer,
    screenshots: bool = True,
    progress: Progress = lambda message: None,
) -> Result:
    result = Result(url=url, checked_at=datetime.now(UTC).isoformat(timespec="seconds"))
    try:
        url = result.url = clean_url(url)
    except ValueError as exc:
        result.error = str(exc)
        return result

    progress("Reading robots.txt")
    robots = fetcher.robots(url)
    result.content_signals, result.sitemaps = robots.content_signals, robots.sitemaps
    own = robots.verdict(TOOL_TOKEN, url)
    if not own.allowed:
        result.error = (
            "robots.txt asks general crawlers to stay away from this page "
            f"({own.rule}), so BotView did not open it."
        )

    asked = {b.name for b in bots}
    raws: dict[str, Fetched] = {}
    facts: dict[str, PageFacts] = {}
    for bot in BOTS:
        if bot.name not in asked and bot.role != "control":
            continue
        verdict = robots.verdict(bot.name, url)
        row = BotRow(
            bot.name, bot.vendor, bot.role, bot.note, verdict.allowed, verdict.rule,
            verdict.line, verdict.group, verdict.explicit, verdict.known,
        )  # fmt: skip
        result.bots.append(row)
        fetched = None
        if bot.user_agent and verdict.allowed and not result.error:
            progress(f"Fetching as {bot.name}")
            fetched = raws[bot.name] = fetcher.get(url, bot.user_agent)
            row.fetched, row.status = True, fetched.status
            row.challenged, row.error, row.bytes = fetched.challenged, fetched.error, fetched.bytes
            if fetched.readable:
                facts[bot.name] = extract(fetched.html, fetched.url)
                row.directives = directives_for(
                    bot.name, facts[bot.name], fetched.headers.get("x-robots-tag", "")
                )
                row.noindex = _is_noindex(row.directives)
        row.outcome = _outcome(row, fetched)
    if result.error:
        return result

    # The side-by-side view uses the first AI bot that got through. Googlebot goes last because
    # some sites prepare special pages for it that AI bots do not receive.
    order = sorted(facts, key=lambda n: (n == "Googlebot", list(facts).index(n)))
    if order:
        result.reference = order[0]
        raw, raw_facts = raws[order[0]], facts[order[0]]
    else:
        progress("Fetching without JavaScript")
        raw = fetcher.get(url, TOOL_UA)
        result.reference = TOOL_TOKEN
        raw_facts = extract(raw.html, raw.url)
        result.warnings.append(
            "None of the tested bots got the page, so the side-by-side view shows the raw HTML "
            "that BotView itself received."
        )
    if problem := _raw_problem(raw):
        result.error, result.warnings = problem, []
        return result

    progress("Opening the page in a real browser")
    fetcher.wait(url)
    rendered = renderer.render(url, screenshots)
    if rendered.error:
        result.error = f"The browser could not open the page: {rendered.error}"
        return result
    if rendered.challenged or (rendered.status or 200) >= 400:
        result.error = (
            f"The site did not let BotView's browser in (status {rendered.status}), so the page "
            "text could not be compared. The robots.txt results below are still correct."
        )
        return result

    progress("Comparing the two views")
    result.final_url = rendered.url.split("#")[0]
    result.bot, result.browser = raw_facts, extract(rendered.html, rendered.url)
    result.diff = compare(result.bot, result.browser)
    result.x_robots_tag = raw.headers.get("x-robots-tag", "")

    access = []
    for row in result.bots:
        if row.name in facts:
            row.words = sum(len(b.text.split()) for b in facts[row.name].blocks)
            row.kept_percent = kept_percent(facts[row.name], result.browser)
            if row.kept_percent < 10 and not row.noindex:
                row.outcome = "Opens the page, but finds almost no text"
        if row.role == "search":
            access.append(
                BotAccess(
                    row.name, row.allowed, row.status, row.name in facts, row.noindex, row.rule
                )
            )
    result.score = score(result.bot, result.browser, result.diff, access)

    shares = {r.name: r.kept_percent for r in result.bots if r.kept_percent is not None}
    if len(shares) > 1 and max(shares.values()) - min(shares.values()) > 10:
        best, worst = max(shares, key=shares.get), min(shares, key=shares.get)
        result.warnings.append(
            f"The server sends different pages to different bots: {best} gets {shares[best]:.0f}% "
            f"of the visible text, {worst} only {shares[worst]:.0f}%."
        )
    if result.diff.browser_words < 50:
        result.warnings.append(
            f"The page shows only {result.diff.browser_words} words in a browser, so the score is "
            "less reliable."
        )
    if result.bot.schema_errors:
        result.warnings.append(f"{result.bot.schema_errors} JSON-LD block(s) contain broken JSON.")
    if result.browser.images_without_alt:
        count = result.browser.images_without_alt
        result.warnings.append(f"{count} image(s) have no alt attribute.")
    result.warnings += _language_warnings(result.bot, result.browser, raw)

    if screenshots:
        progress("Drawing the bot's view")
        result.browser_screenshot = rendered.screenshot
        result.bot_screenshot = renderer.picture_without_js(rendered.url, raw.html)
    return result
