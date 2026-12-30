from botview.extract import HIDDEN_ATTR, extract
from botview.text import dominant_script, tokens

BASE = "https://example.com/dir/page"


def test_blocks_keep_inline_text_together():
    facts = extract("<body><p>Hello <b>big</b> world</p><div>Next<br>line</div></body>", BASE)
    assert [b.text for b in facts.blocks] == ["Hello big world", "Next line"]


def test_code_and_hidden_text_are_not_visible():
    html = f"""<body><script>var a='secret'</script><style>p{{}}</style>
    <noscript>Turn on JavaScript</noscript><template><p>later</p></template>
    <p {HIDDEN_ATTR}>closed menu</p><p>shown</p></body>"""
    facts = extract(html, BASE)
    assert facts.text == "shown"
    assert "Turn on JavaScript" in facts.noscript_text
    assert "secret" in facts.embedded_text


def test_declarative_shadow_dom_counts_as_text():
    html = "<body><x-a><template shadowrootmode='open'><p>inside</p></template></x-a></body>"
    assert extract(html, BASE).text == "inside"


def test_head_facts():
    html = """<html lang="ko"><head><meta charset="UTF-8"><title> A  title </title>
    <meta name="description" content="About"><link rel="canonical" href="/real">
    <link rel="alternate" hreflang="en" href="/en"><meta name="robots" content="NoIndex">
    </head><body></body></html>"""
    facts = extract(html, BASE)
    assert (facts.title, facts.description, facts.lang) == ("A title", "About", "ko")
    assert facts.canonical == "https://example.com/real"
    assert facts.hreflang == {"en": "https://example.com/en"}
    assert facts.robots_meta == {"robots": "noindex"}
    assert facts.charset == "utf-8"


def test_links_images_headings():
    html = """<body><h1>One</h1><h2>Two</h2><h4>Four</h4><a href="next#x">n</a>
    <a href="mailto:a@b.c">m</a><img src="a.png" alt="A cat"><img src="b.png">
    <img src="c.png" alt=""></body>"""
    facts = extract(html, BASE)
    assert facts.headings == [(1, "One"), (2, "Two")]
    assert list(facts.links) == ["https://example.com/dir/next"]
    assert facts.images == {"A cat": "a.png"}
    assert facts.images_without_alt == 1


def test_schema_types_graph_and_broken_json():
    html = """<script type="application/ld+json">{"@graph":[{"@type":"Product",
    "offers":{"@type":["Offer","https://schema.org/Thing"]}}]}</script>
    <script type="application/ld+json">{oops</script>"""
    facts = extract(html, BASE)
    assert facts.schema_types == ["Product", "Offer", "Thing"]
    assert facts.schema_errors == 1


def test_empty_and_odd_documents():
    assert extract("", BASE).blocks == []
    assert extract("plain words", BASE).text == "plain words"
    assert extract("<div>" * 5000 + "deep", BASE).text == "deep"


def test_tokens_for_asian_languages():
    assert tokens("Hello, WORLD 3.5") == ["hello", "world", "3", "5"]
    assert tokens("서울 여행 가이드") == ["서울", "여행", "가이드"]
    assert tokens("東京タワー") == list("東京タワー")
    assert dominant_script("안녕하세요 " * 20) == "ko"
    assert dominant_script("これは日本語の文章です。" * 10) == "ja"
    assert dominant_script("这是一个中文句子" * 10) == "zh"
    assert dominant_script("plain english text " * 10) is None
