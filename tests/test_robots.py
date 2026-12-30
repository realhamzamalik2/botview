import pytest

from botview.robots import Robots

URL = "https://example.com"


def verdict(text, bot="GPTBot", path="/page"):
    return Robots(text).verdict(bot, URL + path)


def test_named_group_replaces_star_group():
    text = "User-agent: *\nDisallow: /\n\nUser-agent: GPTBot\nAllow: /\n"
    assert verdict(text).allowed
    assert verdict(text).explicit
    blocked = verdict(text, "ClaudeBot")
    assert not blocked.allowed
    assert (blocked.rule, blocked.line, blocked.group) == ("Disallow: /", 2, "*")


def test_shared_group_and_case_insensitive_names():
    text = "User-Agent: gptbot\nUser-agent: ClaudeBot\nDisallow: /private\n"
    for bot in ("GPTBot", "ClaudeBot"):
        assert not verdict(text, bot, "/private/x").allowed
        assert verdict(text, bot, "/public").allowed


def test_split_groups_for_one_bot_are_merged():
    text = "User-agent: GPTBot\nDisallow: /a\n\nUser-agent: GPTBot\nDisallow: /b\n"
    assert not verdict(text, path="/a").allowed
    assert not verdict(text, path="/b").allowed


def test_similar_names_do_not_match():
    text = "User-agent: Claude\nDisallow: /\n"
    assert verdict(text, "ClaudeBot").allowed
    assert verdict("User-agent: Claude-SearchBot\nDisallow: /", "ClaudeBot").allowed


@pytest.mark.parametrize(
    ("rules", "path", "allowed"),
    [
        ("Disallow: /shop\nAllow: /shop/sale", "/shop/sale/1", True),
        ("Disallow: /shop\nAllow: /shop", "/shop", True),
        ("Disallow: /*.pdf$", "/a/file.pdf", False),
        ("Disallow: /*.pdf$", "/a/file.pdf?x=1", True),
        ("Disallow: /search?q=", "/search?q=hi", False),
        ("Disallow:", "/anything", True),
        ("Disallow: /한국", "/%ED%95%9C%EA%B5%AD/seoul", False),
        ("Disallow: / # everyone", "/", False),
    ],
)
def test_path_matching(rules, path, allowed):
    assert verdict("User-agent: *\n" + rules, path=path).allowed is allowed


def test_missing_and_broken_robots_files():
    assert Robots("", 404).verdict("GPTBot", URL).allowed
    assert not Robots("", 503).verdict("GPTBot", URL).allowed
    assert "refused (403)" in Robots("", 403).verdict("GPTBot", URL).rule
    assert Robots("", None).verdict("GPTBot", URL).allowed


def test_extras():
    robots = Robots(
        "User-agent: *\nCrawl-delay: 2.5\nContent-Signal: ai-train=no\nSitemap: https://e.com/s.xml"
    )
    assert robots.crawl_delay("GPTBot") == 2.5
    assert robots.content_signals == ["ai-train=no"]
    assert robots.sitemaps == ["https://e.com/s.xml"]
