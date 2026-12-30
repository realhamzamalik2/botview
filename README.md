# BotView

[![CI](https://github.com/realhamzamalik2/botview/actions/workflows/ci.yml/badge.svg)](https://github.com/realhamzamalik2/botview/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

See your page the way AI crawlers do. BotView downloads a page as GPTBot, ClaudeBot, PerplexityBot and others, opens the same page in a real browser, and shows you what the bots miss.

![A package page as a person sees it, next to the nearly empty page a bot receives](docs/screenshots-view.png)

## Why it matters for GEO

Generative engine optimization (GEO) is about being read and cited by AI answers. Most AI crawlers read the raw HTML and [do not run JavaScript](https://vercel.com/blog/the-rise-of-the-ai-crawler). If your headings, product details or schema are added by JavaScript, the page looks fine to you and empty to them.

Access rules cause quieter problems. OpenAI uses `OAI-SearchBot` for ChatGPT search and `GPTBot` for training, so blocking the wrong one can remove a site from AI answers by accident.

## What it checks

- **Text:** the share of visible words that reach the bot, with every missing word marked
- **Reason for missing text:** loaded late by JavaScript, or already in the file but locked inside script data (common with Next.js)
- **Access:** the robots.txt verdict for each bot, with the exact rule and line number, and whether the server really returns the page
- **Bot roles:** AI search, training, live visits and usage controls are kept apart. Blocking a training bot does not lower the score.
- **Different pages for different bots:** a warning when the server sends some bots less than others
- **Page data:** title, description, canonical, hreflang, meta robots, X-Robots-Tag, headings, links, image alt text and JSON-LD, before and after JavaScript
- **Language:** the `lang` attribute and encoding, with fair word matching for Korean, Japanese and Chinese

The result is a score from 0 to 100 and the top three fixes in plain language. Every item in the web page has a **?** button that explains it, and **How it works** opens a short guide.

![Score card with 25 out of 100 and three fixes](docs/score.png)

## Quick start

You need Python 3.11 or newer. It runs on an ordinary laptop, with no GPU, API key or LLM.

```bash
git clone https://github.com/realhamzamalik2/botview
cd botview
python -m venv .venv
.venv\Scripts\activate          # macOS and Linux: source .venv/bin/activate
pip install -e .
python -m playwright install chromium
```

If Chrome or Edge is already installed, you can skip the last line and BotView will use it.

```bash
botview serve                   # then open http://127.0.0.1:8765
botview check https://example.com/page --bots all --out report.html
botview batch urls.txt --out report.html --out report.csv
```

`--out` accepts `.html`, `.json` and `.csv`, and can be repeated. `botview bots` lists every bot and what it is for.

## Example output

A run on ten public pages on 30 December 2026. The full [HTML report](examples/sample-report.html) (download it to open it) and [CSV](examples/sample-report.csv) are in `examples/`.

| Page | Score | Visible text the bot receives |
| --- | ---: | ---: |
| realhamzamalik.com | 100 | 100% |
| nodejs.org/en/about | 97 | 99.8% |
| pypi.org/project/httpx | 94 | 100% |
| MDN: HTML | 93 | 97.2% |
| MDN: JavaScript | 93 | 98.1% |
| Wikipedia: Web crawler | 92 | 99.8% |
| Wikipedia: Search engine optimization | 92 | 99.3% |
| react.dev/learn | 89 | 94.8% |
| crates.io/crates/serde | 25 | 0% |
| crates.io/crates/tokio | 25 | 0% |

These sites are neutral examples. A low score describes how a page is delivered, not its quality.

## Use it in CI

Fail a build when a page becomes harder for bots to read:

```bash
botview check http://localhost:3000/ --fail-under 80
botview batch urls.txt --baseline last-week.json --max-drop 5
```

The exit code is 1 when a check fails, and 2 when the command itself could not run.

## How it works

```mermaid
flowchart LR
  U[URL] --> R[robots.txt]
  R -->|allowed bots| B[Raw HTML as each bot<br>no JavaScript]
  R --> C[Chromium<br>JavaScript on]
  B --> X[Extract text, headings,<br>links and schema]
  C --> X
  X --> D[Compare word runs]
  D --> S[Score and top 3 fixes]
  S --> O[Web page, HTML, JSON, CSV]
```

Each page is cut into blocks of text. A word counts as received when the run of three words around it also appears somewhere in the raw HTML, so moved sections still match and stray single words do not.

| Part | Points | Based on |
| --- | ---: | --- |
| Text | 45 | Share of visible words in the raw HTML |
| Access | 20 | AI search bots that can open and index the page |
| Structure | 15 | H1, H2 and H3 headings, and links |
| Metadata | 10 | Title, description, canonical |
| Schema | 10 | JSON-LD in the raw HTML |

Serious problems limit the total:

- **15** when robots.txt or noindex shuts out every AI search bot tested
- **25** when almost no text reaches the bot
- **50** when the server refuses every AI search bot tested
- **60** when at least half of the AI search bots are shut out

The weights and limits are my own judgement, not an industry standard. If the server refuses every plain request, BotView gives no score, because it never saw the raw HTML.

## Being polite

- A bot that robots.txt blocks is reported as blocked and never imitated on that page.
- BotView's own requests carry the name `BotView` and also follow robots.txt.
- It waits one second between requests to the same site. A batch checks 25 pages by default and 200 at most.

## Limitations

- BotView sends each bot's User-Agent from your computer, not from the vendor's network. Some servers refuse such imitations but let the real crawler in. Wikipedia refused three of the six bot names in the run above. BotView reports this as something to confirm in your server logs and removes only half the access points.
- Anthropic documents its bot names but not full User-Agent strings, so those strings follow the common pattern.
- Googlebot does run JavaScript in a later pass. Its row shows only the first look.
- A high score means bots can read the page. It does not promise that an AI answer will cite it.
- Content inside iframes, behind a login or after a click is not compared.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

The tests run the whole tool against a small local website, so they need no internet access.

## License

[MIT](LICENSE)
