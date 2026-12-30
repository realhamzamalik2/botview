"""Plain HTTP fetching: what a crawler that does not run JavaScript receives."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import httpx

from botview.bots import TOOL_UA
from botview.robots import Robots

MAX_BYTES = 6_000_000
ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

_CHALLENGE = re.compile(
    r"<title>\s*(just a moment|attention required|access denied|pardon our interruption|"
    r"are you a robot|robot check|security check|human verification)|cf-browser-verification|"
    r"/cdn-cgi/challenge-platform/h/|px-captcha|_Incapsula_Resource|awsWafCookieDomainList",
    re.I,
)


@dataclass
class Fetched:
    url: str
    status: int | None = None
    html: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    bytes: int = 0
    seconds: float = 0.0
    error: str = ""
    challenged: bool = False

    @property
    def is_html(self) -> bool:
        kind = self.headers.get("content-type", "text/html").lower()
        return "html" in kind or "xml" in kind

    @property
    def readable(self) -> bool:
        return (
            self.status is not None and self.status < 300 and not self.challenged and self.is_html
        )


def clean_url(url: str) -> str:
    """Accept 'example.com/page' and reject anything that is not a web address."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"Not a web address: {url}")
    host = parts.hostname
    if re.search(r"\s", parts.netloc) or not ("." in host or ":" in host or host == "localhost"):
        raise ValueError("This is not a web address. Example: https://example.com/page")
    _ = parts.port  # raises ValueError when the port is not a number
    if parts.username or parts.password:
        raise ValueError("Web addresses with a user name or password are not supported.")
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))


def is_challenge(html: str) -> bool:
    return bool(_CHALLENGE.search(html[:60_000]))


def _decode(body: bytes, response: httpx.Response) -> str:
    declared = response.charset_encoding
    if not declared:
        found = re.search(rb"charset=[\"']?\s*([\w-]+)", body[:4096], re.I)
        declared = found[1].decode("ascii", "ignore") if found else "utf-8"
    try:
        return body.decode(declared, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


class Fetcher:
    """One HTTP client that waits between requests to the same host."""

    def __init__(
        self, delay: float = 1.0, timeout: float = 20.0, client: httpx.Client | None = None
    ):
        self.delay = delay
        self.client = client or httpx.Client(
            follow_redirects=True, timeout=timeout, max_redirects=8
        )
        self._last: dict[str, float] = {}
        self._robots: dict[str, Robots] = {}

    def __enter__(self) -> Fetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.client.close()

    def wait(self, url: str) -> None:
        host = urlsplit(url).netloc
        previous = self._last.get(host)
        if previous is not None:
            time.sleep(max(0.0, self.delay - (time.monotonic() - previous)))
        self._last[host] = time.monotonic()

    def get(self, url: str, user_agent: str = TOOL_UA) -> Fetched:
        self.wait(url)
        started = time.monotonic()
        headers = {"User-Agent": user_agent, "Accept": ACCEPT, "Accept-Language": "en,*;q=0.5"}
        try:
            with self.client.stream("GET", url, headers=headers) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) >= MAX_BYTES:
                        break
                html = _decode(bytes(body[:MAX_BYTES]), response)
                return Fetched(
                    url=str(response.url),
                    status=response.status_code,
                    html=html,
                    headers={k.lower(): v for k, v in response.headers.items()},
                    bytes=len(body),
                    seconds=round(time.monotonic() - started, 2),
                    challenged=response.headers.get("cf-mitigated") == "challenge"
                    or is_challenge(html),
                )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            return Fetched(url=url, error=f"{type(exc).__name__}: {exc}".strip(": "))

    def robots(self, url: str) -> Robots:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            got = self.get(origin + "/robots.txt")
            self._robots[origin] = Robots(got.html if got.status else "", got.status)
        return self._robots[origin]
