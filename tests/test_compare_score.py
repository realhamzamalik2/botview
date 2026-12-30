import csv
import io
import json

import pytest

from botview import report
from botview.compare import compare, kept_percent
from botview.extract import extract
from botview.help import HELP
from botview.score import BotAccess, score
from botview.service import Result, directives_for

BASE = "https://example.com/"
FULL = """<html lang="en"><head><title>Lamp</title><meta name="description" content="d">
<link rel="canonical" href="/"><script type="application/ld+json">{"@type":"Product"}</script>
</head><body><h1>Desk lamp</h1><p>A warm lamp for late night reading at home.</p>
<a href="/more">More lamps</a></body></html>"""
SHELL = '<html lang="en"><head><title>Lamp</title></head><body><div id="root"></div></body></html>'


def access(**kwargs):
    base = dict(
        name="OAI-SearchBot", allowed=True, status=200, readable=True, noindex=False, rule=""
    )
    return BotAccess(**{**base, **kwargs})


def run(raw, rendered=FULL, bots=None):
    bot, browser = extract(raw, BASE), extract(rendered, BASE)
    diff = compare(bot, browser)
    return diff, score(bot, browser, diff, [access()] if bots is None else bots)


def test_identical_pages_score_100():
    diff, result = run(FULL)
    assert diff.kept_percent == 100
    assert result.total == 100
    assert result.fixes == []


def test_empty_shell_is_capped_and_explained():
    diff, result = run(SHELL)
    assert diff.kept_percent == 0
    assert diff.missing_headings == [(1, "Desk lamp")]
    assert diff.missing_links == [("https://example.com/more", "More lamps")]
    assert diff.schema_only_after_js == ["Product"]
    assert result.total <= 25
    assert result.fixes[0].title == "Render the main content on the server"


def test_text_locked_in_script_data_gets_its_own_advice():
    data = json.dumps({"t": "Desk lamp", "b": "A warm lamp for late night reading at home."})
    raw = f'<body><div id="__next"></div><script id="__NEXT_DATA__">{data}</script></body>'
    diff, result = run(raw)
    assert diff.missing_by_source["script"] >= 10
    assert diff.blocks[1].source == "script"
    assert result.fixes[0].title.startswith("Move text out of JavaScript data")
    assert "Next.js" in result.fixes[0].detail


def test_partial_block_marks_only_the_missing_words():
    raw = "<body><p>The price today is</p></body>"
    rendered = "<body><p>The price today is 49 dollars only</p></body>"
    diff, _ = run(raw, rendered)
    assert diff.blocks[0].status == "partial"
    assert diff.blocks[0].segments == [("The price today is ", True), ("49 dollars only", False)]


def test_moved_text_still_counts_as_kept():
    a = extract("<body><p>first part here</p><p>second part here</p></body>", BASE)
    b = extract("<body><p>second part here</p><p>first part here</p></body>", BASE)
    assert kept_percent(a, b) == 100


def test_blocked_search_bots_cap_the_score():
    blocked = [access(allowed=False, readable=False, status=None, rule="Disallow: /")]
    _, result = run(FULL, bots=blocked)
    assert result.total == 15
    assert result.fixes[0].title == "Allow OAI-SearchBot in robots.txt"


def test_half_blocked_is_never_called_readable():
    bots = [access(), access(name="PerplexityBot", allowed=False, readable=False, rule="x")]
    _, result = run(FULL, bots=bots)
    assert result.total == 60
    assert result.grade == "1 of 2 AI search bots are kept out"


def test_one_lost_h1_of_several_costs_only_its_share():
    two = FULL.replace("</h1>", "</h1><h1>Late title</h1>")
    diff, result = run(FULL, two)
    assert diff.missing_headings == [(1, "Late title")]
    assert result.parts["Structure"] == 12.5
    assert any("1 of 2 headings appears" in f.detail for f in result.fixes)


def test_firewall_block_is_not_blamed_on_robots():
    _, result = run(FULL, bots=[access(), access(name="PerplexityBot", status=403, readable=False)])
    assert result.total == 95
    assert result.fixes[0].title == "Check the firewall for PerplexityBot"
    _, result = run(FULL, bots=[access(status=403, readable=False)])
    assert result.total == 50


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("noindex", "noindex"),
        ("googlebot: noindex, nosnippet", ""),
        ("gptbot: noindex, nofollow", "noindex, nofollow"),
        ("max-snippet: 20, noarchive", "max-snippet: 20, noarchive"),
    ],
)
def test_x_robots_tag_scoping(header, expected):
    assert directives_for("GPTBot", extract("", BASE), header) == expected


def make_result(title="Lamp"):
    result = Result(url=BASE, checked_at="2026-01-01T00:00:00+00:00", reference="GPTBot")
    result.bot, result.browser = extract(SHELL, BASE), extract(FULL, BASE)
    result.bot.title = title
    result.diff = compare(result.bot, result.browser)
    result.score = score(result.bot, result.browser, result.diff, [access()])
    return result


def test_exports():
    result = make_result("=HYPERLINK(1)")
    rows = list(csv.DictReader(io.StringIO(report.to_csv([result]))))
    assert rows[0]["title"] == "'=HYPERLINK(1)"
    assert rows[0]["schema_only_after_js"] == "Product"
    data = json.loads(report.to_json([result]))
    assert data["score"]["total"] == result.score.total
    assert "embedded_text" not in data["bot"]


def test_html_report_escapes_page_text():
    result = make_result()
    result.browser.title = "<script>alert(1)</script>"
    html = report.to_html([result])
    assert "<script>alert(1)" not in html
    assert "&lt;script&gt;alert(1)" in html
    assert "2 pages, average score" in report.to_html([result, make_result()])


def test_every_help_button_has_text():
    page = report.to_html([make_result()]) + report.app_page()
    for name in ("score", "views", "data", "choose"):
        assert HELP[name][:40] in page
    assert 'data-tip=""' not in page
