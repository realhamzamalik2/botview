"""Write results as HTML, JSON or CSV."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from botview.help import HELP
from botview.score import WEIGHTS
from botview.service import Result

FORMATS = ("html", "json", "csv")

_env = Environment(
    loader=PackageLoader("botview", "templates"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)
_env.globals.update(weights=WEIGHTS, limit=400, help=HELP)


def average(results: list[Result]) -> int:
    scores = [r.score.total for r in results if not r.error]
    return round(sum(scores) / len(scores)) if scores else 0


def to_html(results: list[Result]) -> str:
    template = _env.get_template("report.html")
    return template.render(results=results, average=average(results))


def fragment(result: Result) -> str:
    """Only the result, for the web page."""
    return str(_env.get_template("_result.html").make_module().result(result))


def app_page() -> str:
    return _env.get_template("app.html").render()


def to_json(results: list[Result]) -> str:
    data = [r.to_dict() for r in results]
    return json.dumps(data[0] if len(data) == 1 else data, ensure_ascii=False, indent=2)


def _safe(value: object) -> object:
    """Stop spreadsheets from running page text as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_csv(results: list[Result]) -> str:
    bot_names = list(dict.fromkeys(b.name for r in results for b in r.bots))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        ["url", "score", "text_kept_percent", "words_in_browser", "words_reaching_bot",
         "missing_headings", "missing_links", "missing_images", "schema_in_raw_html",
         "schema_only_after_js", "title", "framework", "fix_1", "fix_2", "fix_3", "error"]
        + [f"{name}_{column}" for name in bot_names for column in ("robots", "status")]
    )  # fmt: skip
    for r in results:
        ok = not r.error
        fixes = [f.title for f in r.score.fixes[:3]] + ["", "", ""]
        row: list[object] = [
            r.url, r.score.total if ok else "", r.diff.kept_percent if ok else "",
            r.diff.browser_words if ok else "", r.diff.kept_words if ok else "",
            len(r.diff.missing_headings), len(r.diff.missing_links), len(r.diff.missing_images),
            " ".join(r.bot.schema_types), " ".join(r.diff.schema_only_after_js),
            r.bot.title, r.bot.framework, *fixes[:3], r.error,
        ]  # fmt: skip
        by_name = {b.name: b for b in r.bots}
        for name in bot_names:
            bot = by_name.get(name)
            verdict = ""
            if bot:
                verdict = "allowed" if bot.allowed else "blocked"
                verdict = verdict if bot.robots_known else "unknown"
            row += [verdict, (bot.status or "") if bot else ""]
        writer.writerow([_safe(v) for v in row])
    return out.getvalue()


RENDERERS = {"html": to_html, "json": to_json, "csv": to_csv}


def save(results: list[Result], path: str | Path) -> Path:
    path = Path(path)
    kind = path.suffix.lower().lstrip(".")
    if kind not in RENDERERS:
        raise ValueError(f"Cannot write {path.name}: use a name ending in .html, .json or .csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = "utf-8-sig" if kind == "csv" else "utf-8"  # Excel needs the marker for Korean
    path.write_text(RENDERERS[kind](results), encoding=encoding, newline="\n")
    return path
