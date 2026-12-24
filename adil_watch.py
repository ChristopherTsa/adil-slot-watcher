"""Watch ADIL 75 visio booking page and push a phone notification (ntfy) on new slots.

Usage:
    NTFY_TOPIC=my-secret-topic uv run --with playwright adil_watch.py [--test]
"""

import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://www.adil75.org/contact/consultation-visio-juriste-logement/"
TOPIC = os.environ.get("NTFY_TOPIC", "")
STATE = Path(os.environ.get("ADIL_STATE", Path(__file__).with_name("state.json")))
CAL = ".fieldCalendarfieldname1_1"
SLOTS = ".slotsCalendarfieldname1_1"
# the site hides the calendar from "HeadlessChrome" user agents (user-approved override)
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)

JS_OPEN_DAYS = f"""() => [...document.querySelectorAll('{CAL} td')]
  .filter(td => !td.classList.contains('ui-datepicker-unselectable'))
  .map(td => (td.className.match(/\\d{{4}}-\\d\\d-\\d\\d/) || [null])[0])
  .filter(Boolean)"""

JS_SLOT_TIMES = f"""() => [...document.querySelectorAll('{SLOTS} .availableslot')]
  .map(e => e.innerText.trim()).filter(Boolean)"""


def scrape() -> dict[str, list[str]]:
    """Return {date: [times]} for every bookable day over the next 2 months."""
    found: dict[str, list[str]] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        # the calendar opens new days at midnight browser time; CI runners are in UTC
        page = browser.new_page(
            locale="fr-FR", user_agent=UA, timezone_id="Europe/Paris"
        )
        page.goto(URL, wait_until="networkidle", timeout=60_000)
        page.wait_for_selector(f"{CAL} td", state="attached", timeout=30_000)
        for _ in range(2):  # current month + next one
            for day in page.evaluate(JS_OPEN_DAYS):
                if day in found:
                    continue
                page.click(f"{CAL} td.d{day} a")
                page.wait_for_timeout(800)
                times = page.evaluate(JS_SLOT_TIMES)
                if not times:  # unknown markup: keep raw text so we still notice
                    raw = page.inner_text(SLOTS).strip()
                    times = [raw[:200]] if raw and "complets" not in raw else []
                found[day] = times
            page.click(f"{CAL} .ui-datepicker-next")
            page.wait_for_timeout(500)
        browser.close()
    return {d: t for d, t in found.items() if t} or {d: ["?"] for d in found}


def notify(title: str, body: str) -> None:
    if not TOPIC:
        print("NTFY_TOPIC not set, would notify:", title, body)
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{TOPIC}",
        data=body.encode(),
        headers={"Title": title, "Click": URL, "Priority": "high", "Tags": "calendar"},
    )
    urllib.request.urlopen(req, timeout=20)


def main() -> None:
    if "--test" in sys.argv:
        notify("ADIL test", "Les notifs marchent.")
        return
    prev = json.loads(STATE.read_text()) if STATE.exists() else {}
    cur = scrape()
    new = {d: [t for t in ts if t not in prev.get(d, [])] for d, ts in cur.items()}
    new = {d: ts for d, ts in new.items() if ts}
    stamp = datetime.now().isoformat(timespec="seconds")
    print(stamp, "open:", cur or "none", "| new:", new or "none")
    if new:
        lines = [f"{d}: {', '.join(ts)}" for d, ts in sorted(new.items())]
        notify("Nouveaux creneaux ADIL", "\n".join(lines))
    STATE.write_text(json.dumps(cur, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
