"""Turn an HTML document into the facts BotView compares."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser, LexborNode

SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object", "canvas", "head"}
SKIP |= {"datalist", "math", "audio", "video"}
INLINE = set(
    """a abbr acronym b bdi bdo big cite code data del dfn em font i img ins kbd label mark output
    q rp rt ruby s samp slot small span strike strong sub sup time tt u var wbr""".split()  # noqa: SIM905
)
# Set by the renderer on elements a person cannot see.
HIDDEN_ATTR = "data-botview-hidden"


@dataclass
class Block:
    text: str
    tag: str


@dataclass
class PageFacts:
    blocks: list[Block] = field(default_factory=list)
    headings: list[tuple[int, str]] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)  # absolute URL -> anchor text
    images: dict[str, str] = field(default_factory=dict)  # alt text -> src
    images_without_alt: int = 0
    title: str = ""
    description: str = ""
    canonical: str = ""
    hreflang: dict[str, str] = field(default_factory=dict)
    robots_meta: dict[str, str] = field(default_factory=dict)  # meta name -> content
    og: dict[str, str] = field(default_factory=dict)
    lang: str = ""
    charset: str = ""
    schema_types: list[str] = field(default_factory=list)
    schema_errors: int = 0
    microdata_types: list[str] = field(default_factory=list)
    embedded_text: str = ""  # page data shipped inside <script> tags
    noscript_text: str = ""
    framework: str = ""

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks)


def _squash(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _collect_blocks(root: LexborNode) -> list[Block]:
    """Walk the tree without recursion, cutting text at block-level elements."""
    blocks: list[Block] = []
    buffer: list[str] = []

    def flush(tag: str) -> None:
        text = _squash("".join(buffer))
        buffer.clear()
        if text:
            blocks.append(Block(text, tag))

    # Entries are (node, owner tag) to visit, or (None, tag) meaning "block ends here".
    stack: list[tuple[LexborNode | None, str]] = [(root, "body")]
    while stack:
        node, owner = stack.pop()
        if node is None:
            flush(owner)
            continue
        tag = node.tag
        if tag == "-text":
            buffer.append(node.text_content or "")
            continue
        if not tag or tag.startswith("-") or tag.startswith("!") or tag == "_comment":
            continue
        attrs = node.attributes
        if tag == "br":
            buffer.append(" ")
            continue
        if tag in SKIP or HIDDEN_ATTR in attrs:
            continue
        if tag in INLINE:
            inner = owner
        else:
            flush(owner)
            inner = tag
            stack.append((None, tag))
        children = []
        child = node.child
        while child is not None:
            children.append((child, inner))
            child = child.next
        stack.extend(reversed(children))
    flush("body")
    return blocks


def _visible(node: LexborNode) -> bool:
    current: LexborNode | None = node
    while current is not None:
        if current.tag in ("template", "noscript") or HIDDEN_ATTR in (current.attributes or {}):
            return False
        current = current.parent
    return True


def _schema_types(data: object, out: list[str]) -> None:
    if isinstance(data, list):
        for item in data:
            _schema_types(item, out)
    elif isinstance(data, dict):
        kind = data.get("@type")
        for name in kind if isinstance(kind, list) else [kind]:
            if isinstance(name, str):
                short = re.split(r"[/#]", name)[-1]
                if short not in out:
                    out.append(short)
        for key, value in data.items():
            if key != "@type":
                _schema_types(value, out)


def _unescape_js(text: str) -> str:
    """Make text inside JSON or JS strings comparable with page text."""
    for _ in range(2):  # frameworks often double-escape
        text = re.sub(
            r"\\+u([0-9a-fA-F]{4})",
            lambda m: chr(int(m[1], 16)) if not 0xD800 <= int(m[1], 16) < 0xE000 else " ",
            text,
        )
        text = re.sub(r'\\+(["/\'])', r"\1", text)
    text = re.sub(r"\\+[nrt]", " ", text)
    return re.sub(r"<[^<>]{0,300}>", " ", text)


FRAMEWORKS: tuple[tuple[str, str], ...] = (
    ("Next.js", r"__NEXT_DATA__|self\.__next_f|/_next/static"),
    ("Nuxt", r"__NUXT__|/_nuxt/"),
    ("Gatsby", r'id="___gatsby"'),
    ("SvelteKit", r"__sveltekit|/_app/immutable/"),
    ("Remix", r"__remixContext|__reactRouterContext"),
    ("Astro", r"<astro-island|/_astro/"),
    ("Angular", r"ng-version=|<app-root"),
    ("Ember", r"/config/environment\"|ember-application"),
    ("Shopify", r"cdn\.shopify\.com"),
    ("WordPress", r"/wp-content/|/wp-includes/"),
    ("Wix", r"static\.wixstatic\.com|wix-warmup-data"),
    ("React", r'<div id="root"[^>]*>|data-reactroot'),
    ("Vue", r"data-v-app|data-server-rendered"),
)


def extract(html: str, base_url: str) -> PageFacts:
    facts = PageFacts()
    # Declarative shadow DOM is real page text, but parsers set <template> content aside.
    # The leftover </template> tags are ignored by the parser.
    opened = re.sub(
        r"<template\b[^>]*\bshadowrootmode\b[^>]*>", "<botview-shadow>", html, flags=re.I
    )
    tree = LexborHTMLParser(opened or "<html></html>")
    if tree.body is not None:
        facts.blocks = _collect_blocks(tree.body)

    root = tree.css_first("html")
    if root is not None:
        facts.lang = _squash(root.attributes.get("lang"))
    base = tree.css_first("base[href]")
    if base is not None:
        base_url = urljoin(base_url, base.attributes.get("href") or "")

    for node in tree.css("title"):
        if node.parent is not None and node.parent.tag != "svg":
            facts.title = _squash(node.text())
            break

    for meta in tree.css("meta"):
        attrs = meta.attributes
        if attrs.get("charset"):
            facts.charset = (attrs["charset"] or "").strip().lower()
        content = _squash(attrs.get("content"))
        if (attrs.get("http-equiv") or "").lower() == "content-type" and not facts.charset:
            found = re.search(r"charset=([\w-]+)", content, re.I)
            facts.charset = found[1].lower() if found else ""
        name = (attrs.get("name") or attrs.get("property") or "").strip().lower()
        if not name or not content:
            continue
        if name == "description" and not facts.description:
            facts.description = content
        elif name == "robots" or name in ("googlebot", "google-extended") or name.endswith("bot"):
            facts.robots_meta[name] = content.lower()
        elif name.startswith("og:"):
            facts.og.setdefault(name, content)

    for link in tree.css("link[rel]"):
        rel = (link.attributes.get("rel") or "").lower().split()
        href = link.attributes.get("href")
        if not href:
            continue
        if "canonical" in rel and not facts.canonical:
            facts.canonical = urljoin(base_url, href.strip())
        elif "alternate" in rel and link.attributes.get("hreflang"):
            facts.hreflang[link.attributes["hreflang"].lower()] = urljoin(base_url, href.strip())

    for node in tree.css("h1, h2, h3"):
        text = _squash(node.text(separator=" "))
        if text and _visible(node):
            facts.headings.append((int(node.tag[1]), text))

    for node in tree.css("a[href]"):
        try:
            href = urldefrag(urljoin(base_url, (node.attributes["href"] or "").strip()))[0]
            scheme = urlsplit(href).scheme
        except ValueError:
            continue
        if scheme in ("http", "https") and href not in facts.links and _visible(node):
            facts.links[href] = _squash(node.text(separator=" "))

    for node in tree.css("img"):
        if not _visible(node):
            continue
        alt = _squash(node.attributes.get("alt"))
        if alt:
            facts.images.setdefault(alt, node.attributes.get("src") or "")
        elif "alt" not in node.attributes:
            facts.images_without_alt += 1

    embedded: list[str] = []
    for script in tree.css("script"):
        kind = (script.attributes.get("type") or "").lower().strip()
        body = script.text() or ""
        if kind == "application/ld+json":
            try:
                _schema_types(json.loads(body, strict=False), facts.schema_types)
            except (ValueError, RecursionError):
                facts.schema_errors += 1
        if body and not script.attributes.get("src"):
            embedded.append(body)
    facts.embedded_text = _unescape_js("\n".join(embedded))[:3_000_000]

    for node in tree.css("[itemtype]"):
        name = re.split(r"[/#]", (node.attributes.get("itemtype") or "").strip())[-1]
        if name and name not in facts.microdata_types:
            facts.microdata_types.append(name)

    # Parsers keep <noscript> content as raw text or as nodes depending on scripting mode.
    noscript = " ".join(node.html or "" for node in tree.css("noscript"))
    facts.noscript_text = _squash(re.sub(r"<[^>]*>", " ", noscript))

    for name, pattern in FRAMEWORKS:
        if re.search(pattern, html or ""):
            facts.framework = name
            break
    return facts
