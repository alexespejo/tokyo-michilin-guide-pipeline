import json
import csv
import sys
import time
from datetime import datetime
from typing import Optional, List, Dict
from playwright.sync_api import sync_playwright, Page, TimeoutError as PlaywrightTimeout

BASE_URL = "https://guide.michelin.com"
START_PATH = "/us/en/tokyo-region/restaurants/bib-gourmand/page/1"
RESTAURANT_PREFIX = "/restaurant/"


def wait_for_restaurants(page: Page) -> bool:
    try:
        page.wait_for_selector(
            "div.card__menu, article.card--restaurant, .card.restaurant",
            timeout=20000,
        )
        return True
    except PlaywrightTimeout:
        return False


def parse_restaurants(page: Page) -> List[Dict]:
    return page.evaluate("""() => {
        const results = [];
        const cards = [...document.querySelectorAll('div.card__menu')];

        for (const card of cards) {
            // Name
            const nameEl = card.querySelector('h3.card__menu-content--title a, h3.card__menu-content--title');
            const name = nameEl ? nameEl.textContent.trim() : null;

            // Link — only restaurant detail pages (prefix .../en/.../restaurant/)
            const linkEl = card.querySelector(
                'a[href*="/en/"][href*="/restaurant/"]'
            );
            const link = linkEl ? linkEl.href : null;
            // Skip cards that resolved to a non-restaurant URL
            if (!link || !/\/en\/.+\/restaurant\//.test(link)) continue;

            // The two .card__menu-footer--score divs hold location and "price · cuisine"
            const scores = [...card.querySelectorAll('.card__menu-footer--score')];
            const location = scores[0] ? scores[0].textContent.trim() : null;
            const priceCuisineRaw = scores[1] ? scores[1].textContent.trim() : null;

            // Parse "¥¥ · Yakitori" style string
            let price = null;
            let cuisine = null;
            if (priceCuisineRaw) {
                const parts = priceCuisineRaw.split('·').map(s => s.trim());
                price = parts[0] || null;
                cuisine = parts.slice(1).join('·').trim() || null;
            }

            // data-dtm-* attributes on bookmark icon carry structured metadata
            const bookmarkEl = card.querySelector('.js-bookmark-restaurant');
            const city = bookmarkEl ? bookmarkEl.dataset.dtmCity : null;
            const region = bookmarkEl ? bookmarkEl.dataset.dtmRegion : null;
            const district = bookmarkEl ? bookmarkEl.dataset.dtmDistrict || null : null;
            const michelinId = bookmarkEl ? bookmarkEl.dataset.pid : null;
            const distinction = bookmarkEl ? bookmarkEl.dataset.dtmDistinction : null;

            // Photo from ci-bg-url on the image anchor
            const imgAnchor = card.querySelector('a.image-wrapper[ci-bg-url]');
            const image = imgAnchor ? imgAnchor.getAttribute('ci-bg-url') : null;

            results.push({
                name, link, cuisine, price, location, city, region, district,
                distinction, michelin_id: michelinId, image,
            });
        }
        return results;
    }""")


def get_next_page_url(page: Page) -> Optional[str]:
    return page.evaluate("""() => {
        // Last <li> in pagination is the arrow (next page) when it exists
        const arrowEl = document.querySelector('ul.pagination li.arrow a');
        if (arrowEl) return arrowEl.href;
        // Fallback: rel=next link tag
        const relNext = document.querySelector('link[rel="next"]');
        return relNext ? relNext.href : null;
    }""")


def auto_scroll(page: Page) -> None:
    """Scroll to bottom to trigger lazy loading."""
    page.evaluate("""async () => {
        await new Promise(resolve => {
            let totalHeight = 0;
            const timer = setInterval(() => {
                window.scrollBy(0, 400);
                totalHeight += 400;
                if (totalHeight >= document.body.scrollHeight) {
                    clearInterval(timer);
                    resolve();
                }
            }, 80);
        });
    }""")


def scrape_all(start_urls: List[str]) -> List[Dict]:
    all_restaurants: List[Dict] = []
    seen_links: set = set()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 900},
            locale="en-US",
        )
        page = context.new_page()

        for start_url in start_urls:
            url = start_url
            page_num = 1
            print(f"\n── Starting from: {start_url}")

            while url:
                print(f"  Fetching page {page_num}: {url}")
                page.goto(url, wait_until="networkidle", timeout=30000)

                found = wait_for_restaurants(page)
                if not found:
                    snap_path = f"debug_page_{page_num}.html"
                    with open(snap_path, "w", encoding="utf-8") as f:
                        f.write(page.content()[:80000])
                    print(f"  [WARN] No restaurant cards — snapshot saved to {snap_path}")
                    break

                auto_scroll(page)
                time.sleep(0.5)

                restaurants = parse_restaurants(page)
                new = [r for r in restaurants if r["link"] not in seen_links]
                seen_links.update(r["link"] for r in new if r["link"])
                print(f"  Parsed {len(restaurants)} cards, {len(new)} new")
                all_restaurants.extend(new)

                if not new:
                    print("  No new restaurants — stopping.")
                    break

                next_url = get_next_page_url(page)
                url = next_url
                page_num += 1

                if url:
                    time.sleep(1.0)

        browser.close()

    return all_restaurants


def save_json(data: List[Dict], path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Saved JSON → {path}")


def save_csv(data: List[Dict], path: str) -> None:
    if not data:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)
    print(f"Saved CSV  → {path}")


if __name__ == "__main__":
    print("=== Michelin Tokyo Bib Gourmand Scraper (Playwright) ===")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # Accept page URLs as CLI args; default to page 1
    start_urls = sys.argv[1:] if len(sys.argv) > 1 else [BASE_URL + START_PATH]
    print(f"Start URLs: {start_urls}")

    results = scrape_all(start_urls)
    print(f"\nTotal restaurants scraped: {len(results)}")

    if results:
        save_json(results, f"bib_gourmand_tokyo_{timestamp}.json")
        save_csv(results, f"bib_gourmand_tokyo_{timestamp}.csv")
    else:
        print("No data collected — check debug HTML files.")

    print("Done.")
