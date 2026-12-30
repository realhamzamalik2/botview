"""Command line: botview check, batch, serve and bots."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.table import Table

from botview import __version__, report
from botview.bots import BOTS, ROLE_MEANING, select
from botview.fetch import Fetcher
from botview.render import BrowserMissing, Renderer
from botview.service import Result, check

HARD_CAP = 200
console = Console()
errors = Console(stderr=True)


def _colour(value: float) -> str:
    return "green" if value >= 85 else "yellow" if value >= 60 else "red"


def show(result: Result) -> None:
    console.print()
    console.print(f"[bold]{escape(result.url)}[/]")
    if result.error:
        console.print(f"[red]{escape(result.error)}[/]")
    else:
        s, d = result.score, result.diff
        console.print(f"[bold {_colour(s.total)}]{s.total}/100[/]  {s.grade}")
        console.print(
            f"{d.kept_percent}% of visible text reaches the bot "
            f"({d.kept_words:,} of {d.browser_words:,} words)"
        )
        if s.cap:
            console.print(f"[dim]{s.cap}[/]")
    if result.bots:
        table = Table(box=None, padding=(0, 2, 0, 0), header_style="dim")
        for column in ("Bot", "robots.txt", "Rule", "Result"):
            table.add_column(column)
        for b in result.bots:
            verdict = "[green]allowed[/]" if b.allowed else "[red]blocked[/]"
            if not b.robots_known:
                verdict = "[dim]unknown[/]"
            table.add_row(b.name, verdict, escape(b.rule), b.outcome)
        console.print(table)
    if not result.error:
        for number, fix in enumerate(result.score.fixes[:3], 1):
            console.print(f"[bold]{number}. {escape(fix.title)}[/]\n   {escape(fix.detail)}")
    for warning in result.warnings:
        console.print(f"[dim]Note: {escape(warning)}[/]")


def _previous_scores(path: str) -> dict[str, int]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    pages = data if isinstance(data, list) else [data]
    return {p["url"]: p["score"]["total"] for p in pages if not p.get("error")}


def gate(results: list[Result], args: argparse.Namespace) -> int:
    """CI mode: exit 1 when a score is too low or has dropped."""
    failures = []
    before = _previous_scores(args.baseline) if args.baseline else {}
    gated = args.fail_under is not None or args.baseline
    for r in results:
        if r.error:
            if gated:
                failures.append(f"{r.url}: could not be checked. {r.error}")
            continue
        if args.fail_under is not None and r.score.total < args.fail_under:
            failures.append(f"{r.url}: score {r.score.total} is under {args.fail_under}")
        old = before.get(r.url)
        if old is not None and old - r.score.total > args.max_drop:
            failures.append(f"{r.url}: score dropped from {old} to {r.score.total}")
    for line in failures:
        errors.print(f"[red]FAIL[/] {escape(line)}")
    return 1 if failures else 0


def run(urls: list[str], args: argparse.Namespace) -> int:
    for target in args.out:
        if Path(target).suffix.lower().lstrip(".") not in report.FORMATS:
            errors.print(f"[red]Cannot write {escape(target)}: use .html, .json or .csv[/]")
            return 2
    bots = select(args.bots)
    pictures = any(t.lower().endswith(".html") for t in args.out) and not args.no_screenshots
    results = []
    with Fetcher(args.delay) as fetcher, Renderer() as renderer:
        for number, url in enumerate(urls, 1):
            label = f"[{number}/{len(urls)}] " if len(urls) > 1 else ""
            with console.status(f"{escape(label)}{escape(url)}") as status:
                result = check(
                    url, bots, fetcher, renderer, pictures,
                    lambda m, u=url, n=label: status.update(f"{escape(n)}{escape(u)}  [dim]{m}[/]"),
                )  # fmt: skip
            results.append(result)
            if len(urls) == 1:
                show(result)
            else:
                mark = "  n/a" if result.error else f"{result.score.total:>5}"
                colour = "dim" if result.error else _colour(result.score.total)
                kept = "" if result.error else f"{result.diff.kept_percent:>6.1f}% text kept"
                console.print(
                    f"[bold {colour}]{mark}[/]  {kept:<18}  {escape(result.url)}", soft_wrap=True
                )
                if result.error:
                    console.print(f"       [dim]{escape(result.error)}[/]")
    if len(urls) > 1:
        done = sum(not r.error for r in results)
        console.print(
            f"\n{done} of {len(results)} pages checked, average score {report.average(results)}"
        )
    for target in args.out:
        console.print(f"Saved {escape(str(report.save(results, target)))}")
    return gate(results, args)


def _read_urls(path: str, limit: int) -> list[str]:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig")
    lines = [line.strip() for line in text.splitlines()]
    urls = list(dict.fromkeys(line for line in lines if line and not line.startswith("#")))
    if len(urls) > limit:
        errors.print(
            f"[yellow]{len(urls)} URLs found. Checking the first {limit} (--max-pages).[/]"
        )
    return urls[:limit]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="botview", description="See your page the way AI crawlers do."
    )
    parser.add_argument("--version", action="version", version=f"botview {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--bots", default="core", help="core, all, or names such as GPTBot,ClaudeBot"
    )
    shared.add_argument(
        "--out", action="append", default=[], metavar="FILE",
        help="save a report as .html, .json or .csv (repeat for several)",
    )  # fmt: skip
    shared.add_argument(
        "--delay", type=float, default=1.0, help="seconds between requests to a site"
    )
    shared.add_argument(
        "--no-screenshots", action="store_true", help="smaller, faster HTML reports"
    )
    shared.add_argument("--fail-under", type=int, metavar="N", help="exit 1 if a score is below N")
    shared.add_argument("--baseline", metavar="JSON", help="earlier JSON report to compare against")
    shared.add_argument(
        "--max-drop", type=int, default=5, metavar="N",
        help="with --baseline, allow a drop of up to N points (default 5)",
    )  # fmt: skip

    one = commands.add_parser("check", parents=[shared], help="check one page")
    one.add_argument("url")
    many = commands.add_parser("batch", parents=[shared], help="check a list of pages")
    many.add_argument("file", help="text file with one URL per line, or - for standard input")
    many.add_argument("--max-pages", type=int, default=25, help=f"default 25, at most {HARD_CAP}")
    serve = commands.add_parser("serve", help="open the local web page")
    serve.add_argument("--port", type=int, default=8765)
    commands.add_parser("bots", help="list the bots BotView knows")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "bots":
        table = Table(box=None, padding=(0, 2, 0, 0), header_style="dim")
        for column in ("Bot", "Vendor", "Role", "Note"):
            table.add_column(column)
        for b in BOTS:
            table.add_row(b.name, b.vendor, b.role, b.note)
        console.print(table)
        for role, meaning in ROLE_MEANING.items():
            console.print(f"[dim]{role}: {meaning}[/]")
        return 0
    if args.command == "serve":
        import uvicorn

        from botview.web import create_app

        console.print(f"BotView is running at http://127.0.0.1:{args.port} (Ctrl+C to stop)")
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")
        return 0
    try:
        if args.command == "check":
            return run([args.url], args)
        urls = _read_urls(args.file, max(1, min(args.max_pages, HARD_CAP)))
        if not urls:
            errors.print("[red]No URLs found in the file.[/]")
            return 2
        return run(urls, args)
    except (ValueError, OSError, KeyError, BrowserMissing) as exc:
        errors.print(f"[red]{escape(str(exc))}[/]")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
