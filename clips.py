import re
from datetime import datetime, timezone
from urllib.parse import quote

ORIGIN = "https://pubgclips.com"
DATE_FORMAT = "%m/%d/%Y, %I:%M:%S %p"


def parse_cards(cards, profile):
    reactions = {}
    for card in cards:
        path = card["path"]
        if not re.fullmatch(re.escape(profile) + r"/[A-Za-z0-9_-]+", path):
            continue
        lines = card["text"].splitlines()
        if not lines:
            continue
        heading = lines[0].strip().casefold()
        death = heading in {"died", "death", "killed by"}
        if heading != "killed" and not death:
            continue
        pattern = r"^(?:You (?:were killed|died|got killed) by|Killed by) ([A-Za-z0-9_-]+)(?:\s|$)" if death else r"^You killed ([A-Za-z0-9_-]+)(?:\s|$)"
        victim_first_pattern = r"^([A-Za-z0-9_-]+)\s+killed\s+you(?:\s|$)"
        victim = next((
            match[1].casefold() for line in lines
            if (match := re.match(pattern, line.strip(), re.IGNORECASE)
                or (death and re.match(victim_first_pattern, line.strip(), re.IGNORECASE)))
        ), None)
        date = next((
            line for line in lines
            if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}, \d{1,2}:\d{2}:\d{2} [AP]M", line)
        ), None)
        if victim and date:
            try:
                timestamp = datetime.strptime(date, DATE_FORMAT).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            reactions[path] = (victim, timestamp, ORIGIN + path, death)
    return list(reactions.values())


def read_reactions(account):
    from playwright.sync_api import sync_playwright

    profile = f"/pubg/{quote(account, safe='')}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(locale="en-US", timezone_id="UTC")
        page.route("**/*", lambda route: (
            route.abort() if route.request.resource_type in {"image", "font", "media"}
            else route.continue_()
        ))
        page.goto(ORIGIN + profile, wait_until="domcontentloaded", timeout=20000)
        page.locator('main [data-slot="card"] a[href^="' + profile + '/"]').first.wait_for(timeout=15000)
        cards = page.locator('main [data-slot="card"]').evaluate_all(
            """(cards, profile) => cards.flatMap(card => {
                const link = [...card.querySelectorAll('a[href]')]
                    .find(a => a.getAttribute('href').startsWith(profile + '/'));
                return link ? [{path: link.getAttribute('href'), text: card.innerText}] : [];
            })""",
            profile,
        )
        return parse_cards(cards, profile)


def unique_link(reactions, victim, event_time, *, death=False):
    try:
        timestamp = datetime.fromisoformat(event_time)
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        return None
    urls = {
        url for player, time, url, is_death in reactions
        if is_death == death and player == victim.casefold() and abs((time - timestamp).total_seconds()) <= 1
    }
    return next(iter(urls)) if len(urls) == 1 else None

