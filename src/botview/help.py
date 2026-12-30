"""Short explanations shown by the ? buttons. One place, so the page and the reports agree."""

HELP: dict[str, str] = {
    "choose": "Main bots tests the 6 most important crawlers. All bots adds the 3 that open a page "
    "live when a person asks about it. All bots takes a few seconds longer.",
    "score": "How much of this page AI bots can reach and read, from 0 to 100. 85 or more is good. "
    "Below 30 means bots get almost nothing.",
    "Text": "45 points. How many of the words you see are also in the raw HTML that the bot gets.",
    "Access": "20 points. Can the AI search bots open the page? robots.txt, noindex and the "
    "server's own answer all count. Training bots do not change this score.",
    "Structure": "15 points. Are the headings (H1 to H3) and links in the raw HTML?",
    "Metadata": "10 points. Are the title, meta description and canonical link in the raw HTML?",
    "Schema": "10 points. Is there JSON-LD in the raw HTML? This is a block of facts about the "
    "page, such as product, price or author, written for machines.",
    "framework": "The technology this website seems to be built with. BotView uses it to give a "
    "more exact fix.",
    "fixes": "The three changes that would win back the most points, biggest first.",
    "views": "Left is the page in a normal browser. Right is what the bot receives, because most "
    "AI bots do not run JavaScript. Hatched parts are missing for the bot.",
    "bots": "BotView asks for the page using each bot's name and shows what the server answers. "
    "If robots.txt blocks a bot, BotView respects that and does not fetch the page as that bot.",
    "roles": "AI search: finds pages for AI answers. Training: collects text to train models. "
    "Live visits: opens a page when a person asks. Usage control: only a robots.txt setting.",
    "robots": "robots.txt is a file where a website says which bots may visit. Allowed or Blocked "
    "is the decision for this exact page. Unknown means the file could not be reached.",
    "rule": "The line in robots.txt that made the decision. 'No matching rule' means nothing "
    "blocks this bot. Group * is the rule for all bots that are not named.",
    "outcome": "What happened when the page was requested with this bot's name. A 403 can mean the "
    "firewall blocks the bot, or only blocks copies of it such as this test.",
    "data": "Information about the page that is hidden from visitors but used by bots. 'Missing' "
    "means JavaScript adds it later, so most AI bots do not get it.",
    "Title": "The page name shown in search results and browser tabs.",
    "Meta description": "A short summary of the page. Search engines and bots can show or use it.",
    "Canonical": "The official address of this page. It tells bots which copy to use.",
    "JSON-LD schema": "The structured facts found on the page, such as Product or Article.",
    "Hreflang": "Links to the same page in other languages or countries.",
    "Meta robots": "Rules for bots inside the page. noindex means: do not show this page.",
    "Language": "The language the page says it uses, such as ko or en.",
    "X-Robots-Tag": "The same kind of rule as meta robots, but sent by the server.",
    "missing": "Open each list to see exactly what is added by JavaScript only.",
}  # fmt: skip
