"""The browser view: the page after JavaScript has run, as a person sees it."""

from __future__ import annotations

import base64
import os
from contextlib import suppress
from dataclasses import dataclass
from urllib.parse import urlsplit

from botview.bots import CHROME, TOOL_UA
from botview.extract import HIDDEN_ATTR
from botview.fetch import is_challenge

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    f"Chrome/{CHROME} Safari/537.36 {TOOL_UA}"
)
VIEWPORT = {"width": 1280, "height": 900}

# Scroll once through the page so lazy sections load, then return to the top.
_SCROLL = """async () => {
  const step = innerHeight * 0.9, limit = Math.min(document.body.scrollHeight, 20000);
  for (let y = 0; y < limit; y += step) {
    scrollTo(0, y);
    await new Promise(r => setTimeout(r, 60));
  }
  scrollTo(0, 0);
}"""

# Copy open shadow roots into the page and mark what a person cannot see, then read the HTML.
_SNAPSHOT = """(hiddenAttr) => {
  const unfold = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (!el.shadowRoot || el.dataset.botviewShadow) continue;
      el.dataset.botviewShadow = '1';
      const copy = document.createElement('div');
      for (const child of el.shadowRoot.childNodes) copy.append(child.cloneNode(true));
      const nested = [...el.shadowRoot.querySelectorAll('*')].filter(n => n.shadowRoot);
      const twins = [...copy.querySelectorAll('*')];
      const originals = [...el.shadowRoot.querySelectorAll('*')];
      for (const n of nested) {
        const twin = twins[originals.indexOf(n)];
        if (twin && !twin.shadowRoot) {
          const inner = document.createElement('div');
          for (const child of n.shadowRoot.childNodes) inner.append(child.cloneNode(true));
          twin.append(inner);
        }
      }
      copy.querySelectorAll('style').forEach(s => s.remove());
      copy.dataset.botviewCopy = '1';
      el.append(copy);
    }
  };
  if (document.body) {
    for (const el of document.body.querySelectorAll('*')) {
      const style = getComputedStyle(el);
      const gone = style.display === 'none' ||
        (style.visibility !== 'visible' && !el.children.length);
      if (gone) el.setAttribute(hiddenAttr, '');
    }
    unfold(document);
  }
  return document.documentElement.outerHTML;
}"""


@dataclass
class Rendered:
    url: str = ""
    html: str = ""
    status: int | None = None
    error: str = ""
    challenged: bool = False
    screenshot: str = ""  # data: URL


class BrowserMissing(RuntimeError):
    pass


def _data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()


def _proxy() -> dict[str, str] | None:
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        if os.environ.get(name):
            return {
                "server": os.environ[name],
                "bypass": os.environ.get("NO_PROXY", os.environ.get("no_proxy", "")),
            }
    return None


class Renderer:
    """A single headless Chromium that is reused for every page in a run."""

    def __init__(self, timeout: float = 30.0, settle: float = 6.0):
        self.timeout = timeout * 1000
        self.settle = settle * 1000
        self._playwright = None
        self._browser = None

    def __enter__(self) -> Renderer:
        return self

    def __exit__(self, *exc: object) -> None:
        if self._browser is not None:
            self._browser.close()
        if self._playwright is not None:
            self._playwright.stop()

    def _start(self):
        if self._browser is None:
            from playwright.sync_api import Error, sync_playwright

            self._playwright = sync_playwright().start()
            chromium = self._playwright.chromium
            custom = os.environ.get("BOTVIEW_BROWSER")
            # Playwright's own Chromium first, then a Chrome or Edge that is already installed.
            choices = (
                [{"executable_path": custom}]
                if custom
                else [{}, {"channel": "chrome"}, {"channel": "msedge"}]
            )
            for choice in choices:
                try:
                    self._browser = chromium.launch(proxy=_proxy(), **choice)
                    break
                except Error:
                    continue
            else:
                raise BrowserMissing(
                    "No usable browser was found. Run once: python -m playwright install chromium"
                )
        return self._browser

    def render(self, url: str, screenshot: bool = True) -> Rendered:
        browser = self._start()
        from playwright.sync_api import Error

        context = browser.new_context(
            user_agent=BROWSER_UA, viewport=VIEWPORT, locale="en-US", service_workers="block"
        )
        try:
            page = context.new_page()
            page.on("dialog", lambda d: d.dismiss())
            page.route(
                "**/*",
                lambda r: r.abort() if r.request.resource_type == "media" else r.fallback(),
            )
            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=self.timeout)
            except Error as exc:
                return Rendered(url=url, error=str(exc).splitlines()[0])
            for state in ("load", "networkidle"):
                # Chatty pages never go idle; then we use what has loaded.
                with suppress(Error):
                    page.wait_for_load_state(state, timeout=self.settle)
            try:
                page.evaluate(_SCROLL)
                page.wait_for_timeout(400)
                shot = ""
                if screenshot:
                    shot = _data_url(page.screenshot(type="jpeg", quality=70))
                html = page.evaluate(_SNAPSHOT, HIDDEN_ATTR)
            except Error as exc:
                return Rendered(url=url, error=str(exc).splitlines()[0])
            return Rendered(
                url=page.url,
                html=html,
                status=response.status if response else None,
                challenged=is_challenge(html),
                screenshot=shot,
            )
        finally:
            context.close()

    def picture_without_js(self, url: str, html: str) -> str:
        """Draw the exact HTML the bot received, with JavaScript off."""
        browser = self._start()
        from playwright.sync_api import Error

        context = browser.new_context(
            user_agent=BROWSER_UA, viewport=VIEWPORT, java_script_enabled=False
        )
        try:
            page = context.new_page()
            origin = urlsplit(url).netloc

            def handle(route):
                request = route.request
                if request.is_navigation_request() and urlsplit(request.url).netloc == origin:
                    route.fulfill(body=html, content_type="text/html; charset=utf-8")
                elif request.resource_type in ("media", "script"):
                    route.abort()
                else:
                    route.fallback()

            page.route("**/*", handle)
            with suppress(Error):  # a slow image must not cost us the picture
                page.goto(url, wait_until="load", timeout=self.settle * 2)
            try:
                return _data_url(page.screenshot(type="jpeg", quality=70))
            except Error:
                return ""
        finally:
            context.close()
