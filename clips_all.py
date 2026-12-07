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
            match[1] for line in lines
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
    selector = 'main [data-slot="card"] a[href^="' + profile + '/"]'
    collected = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(locale="en-US", timezone_id="UTC")
            page.route("**/*", lambda route: (
                route.abort() if route.request.resource_type in {"image", "font", "media"}
                else route.continue_()
            ))
            page.goto(ORIGIN + profile, wait_until="domcontentloaded", timeout=30000)
            page.locator(selector).first.wait_for(timeout=20000)
            totals = [int(text.strip()) for text in page.locator("main button").all_text_contents()
                      if text.strip().isdigit()]
            total = max(totals, default=page.locator(selector).count())
            page_size = 20
            sizes = page.get_by_role("combobox").filter(has_text=re.compile(r"^20$"))
            if sizes.count():
                sizes.first.click()
                page.get_by_role("option", name="100", exact=True).click()
                page.wait_for_function(
                    "([selector, count]) => document.querySelectorAll(selector).length >= count",
                    arg=[selector, min(total, 100)], timeout=20000,
                )
                page_size = 100
            for number in range(50):
                cards = page.locator('main [data-slot="card"]').evaluate_all(
                    """(cards, profile) => cards.flatMap(card => {
                        const link = [...card.querySelectorAll('a[href]')]
                            .find(a => a.getAttribute('href').startsWith(profile + '/'));
                        return link ? [{path: link.getAttribute('href'), text: card.innerText}] : [];
                    })""", profile,
                )
                if not cards:
                    raise RuntimeError("Reaction page contains no readable cards")
                for card in cards:
                    collected[card["path"]] = card
                next_page = page.get_by_role("link", name="Go to next page", exact=True).first
                if len(cards) < page_size or not next_page.count():
                    break
                disabled = next_page.evaluate(
                    "e => e.getAttribute('aria-disabled') === 'true' || getComputedStyle(e).pointerEvents === 'none'"
                )
                if disabled:
                    break
                old_first = page.locator(selector).first.get_attribute("href")
                next_page.click()
                page.wait_for_function(
                    "([selector, old]) => { const e=document.querySelector(selector); return e && e.getAttribute('href') !== old; }",
                    arg=[selector, old_first], timeout=20000,
                )
            else:
                raise RuntimeError("Reaction pagination exceeded its safety limit")
        finally:
            browser.close()
    parsed = parse_cards(list(collected.values()), profile)
    print(f"Clips: scanned {len(collected)} cards across {number + 1} pages", flush=True)
    if collected and not parsed:
        raise RuntimeError("Reaction card format changed")
    return parsed

