"""Runs the whole tool against a small local website."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from botview.bots import select
from botview.cli import main
from botview.fetch import Fetcher, clean_url
from botview.render import BrowserMissing, Renderer
from botview.report import to_html
from botview.service import check

ROBOTS = """User-agent: GPTBot
Disallow: /

User-agent: *
Disallow: /private
"""
SSR = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>서울</title></head><body>
<h1>서울 여행 가이드</h1><p>경복궁은 조선 시대에 지어진 궁궐이며 많은 사람들이 찾는 곳입니다.</p>
<p>북촌 한옥마을은 전통 가옥이 모여 있는 동네이고 골목길을 걸으며 구경할 수 있습니다.</p>
<p style="display:none">숨은 글</p></body></html>"""
CSR = """<!doctype html><html lang="en"><head><title>App</title></head><body><div id="root"></div>
<script>setTimeout(() => { document.getElementById("root").innerHTML =
"<h1>Late heading</h1><p>This text was written by a script after loading.</p><x-card></x-card>";
const card = document.querySelector("x-card").attachShadow({mode: "open"});
card.innerHTML = "<p>Shadow words here</p>"; }, 50)</script></body></html>"""


class Site(BaseHTTPRequestHandler):
    seen: list[tuple[str, str]] = []

    def do_GET(self):
        agent = self.headers["User-Agent"]
        Site.seen.append((self.path, agent))
        status, body, kind = 200, {"/ssr": SSR, "/csr": CSR}.get(self.path, ""), "text/html"
        if self.path == "/robots.txt":
            body, kind = ROBOTS, "text/plain"
        elif self.path == "/picky":
            status, body = (403, "no") if "PerplexityBot" in agent else (200, SSR)
        elif self.path == "/refuse":
            status, body = 403, "no"
        elif self.path == "/file":
            body, kind = "%PDF", "application/pdf"
        elif not body:
            status = 404
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def run(site):
    with Fetcher(delay=0) as fetcher, Renderer(settle=2) as renderer:
        try:
            renderer._start()
        except BrowserMissing:
            pytest.skip("Chromium is not installed")
        yield lambda path, bots="core": check(site + path, select(bots), fetcher, renderer, False)


def row(result, name):
    return next(b for b in result.bots if b.name == name)


@pytest.mark.browser
def test_server_rendered_korean_page(run):
    result = run("/ssr")
    assert result.error == ""
    assert result.diff.kept_percent == 100
    assert "숨은" not in result.browser.text
    assert not any("lang" in w for w in result.warnings)


@pytest.mark.browser
def test_client_rendered_page_and_shadow_dom(run):
    result = run("/csr")
    assert result.diff.missing_headings == [(1, "Late heading")]
    assert "Shadow words here" in result.browser.text
    assert result.score.total <= 25


@pytest.mark.browser
def test_robots_block_is_respected(run):
    Site.seen.clear()
    result = run("/ssr")
    gpt = row(result, "GPTBot")
    assert (gpt.allowed, gpt.fetched, gpt.rule_line) == (False, False, 2)
    assert not any("GPTBot" in agent for _, agent in Site.seen)


@pytest.mark.browser
def test_firewall_block_is_noticed(run):
    result = run("/picky")
    assert "403" in row(result, "PerplexityBot").outcome
    assert any("PerplexityBot" in f.title for f in result.score.fixes)


def test_private_page_is_never_opened(site):
    Site.seen.clear()
    with Fetcher(delay=0) as fetcher:
        result = check(site + "/private", select("core"), fetcher, renderer=None)
    assert "robots.txt" in result.error
    assert {path for path, _ in Site.seen} == {"/robots.txt"}


def test_not_a_web_page(site):
    with Fetcher(delay=0) as fetcher:
        assert (
            "a file, not a web page" in check(site + "/file", select("core"), fetcher, None).error
        )


@pytest.mark.browser
def test_cli_gate_and_exports(run, site, tmp_path, capsys):
    out = tmp_path / "r.json"
    args = ["check", site + "/csr", "--delay", "0", "--no-screenshots", "--out", str(out)]
    # Playwright's sync API allows one instance per thread, so the CLI gets its own.
    codes = []

    def call(extra):
        worker = threading.Thread(target=lambda: codes.append(main(args + extra)))
        worker.start()
        worker.join()

    call(["--fail-under", "10"])
    call(["--fail-under", "90"])
    data = json.loads(out.read_text(encoding="utf-8"))
    data["score"]["total"] = 95
    old = tmp_path / "old.json"
    old.write_text(json.dumps(data), encoding="utf-8")
    call(["--baseline", str(old)])
    assert codes == [0, 1, 1]


def test_no_claims_about_html_that_was_never_received(site):
    with Fetcher(delay=0) as fetcher:
        refused = check(site + "/refuse", select("core"), fetcher, None)
        missing = check(site + "/missing", select("core"), fetcher, None)
    assert "could not be compared" in refused.error
    assert refused.score.fixes == []
    assert "does not exist" in missing.error


def test_unreachable_robots_is_unknown():
    with Fetcher(delay=0) as fetcher:
        result = check("http://127.0.0.1:9/", select("core"), fetcher, None)
    assert result.error and not any(b.robots_known for b in result.bots)
    assert "Unknown" in to_html([result]) and "Allowed</span>" not in to_html([result])


def test_url_and_bot_validation():
    assert clean_url("example.com") == "https://example.com/"
    for bad in (
        "ftp://example.com",
        "javascript:alert(1)",
        "https://user:pw@example.com",
        "not a url",
        "word",
    ):
        with pytest.raises(ValueError):
            clean_url(bad)
    with pytest.raises(ValueError, match="only a robots.txt token"):
        select("Google-Extended")
    with pytest.raises(ValueError, match="Unknown bot"):
        select("FooBot")


def test_web_page_answers_only_local_names():
    from fastapi.testclient import TestClient

    from botview.web import create_app

    client = TestClient(create_app())
    assert "Can AI bots read your page?" in client.get("/").text
    assert "How BotView works" in client.get("/").text
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    assert client.post("/api/check", json={"url": "ftp://x"}).status_code == 422
    assert client.get("/api/report/nope.html").status_code == 404
