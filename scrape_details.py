import json
import time
from datetime import datetime
from typing import Optional
from playwright.sync_api import sync_playwright, Page

INPUT_FILE = "bib_gourmand_tokyo_20260716_195427.json"


def extract_restaurant_details(page: Page) -> Optional[dict]:
    return page.evaluate("""() => {
        // ── Name ──────────────────────────────────────────────────────────
        const name = document.querySelector('h1.data-sheet__title')?.textContent?.trim()
            ?? document.querySelector('.data-sheet .card--title')?.textContent?.trim()
            ?? null;

        // ── Address ───────────────────────────────────────────────────────
        const address = document.querySelector(
            '.data-sheet__block--text:not(.label), .data-sheet__block .data-sheet__block--text'
        )?.textContent?.trim() ?? null;

        // ── Structured detail rows (Cuisine / Price / Good for) ───────────
        const details = {};
        document.querySelectorAll('.data-sheet__block--row').forEach(row => {
            const label = row.querySelector('.data-sheet__block--text.label')?.textContent
                ?.trim().replace(/:$/, '') ?? null;
            if (!label) return;
            const full = row.textContent.trim();
            const labelText = row.querySelector('.data-sheet__block--text.label').textContent.trim();
            details[label] = full.replace(labelText, '').trim();
        });

        // ── Editorial description ─────────────────────────────────────────
        const description = document.querySelector('.js-poool__content')?.innerText?.trim() ?? null;

        // ── Phone ─────────────────────────────────────────────────────────
        const phoneEl = document.querySelector('a[href^="tel:"]');
        const phone = phoneEl ? phoneEl.textContent.trim() : null;

        // ── Website ───────────────────────────────────────────────────────
        let website = null;
        document.querySelectorAll('a[href]').forEach(a => {
            if (website) return;
            const h = a.href;
            if (h.startsWith('http') && !h.includes('michelin.com') && !h.startsWith('tel:')) {
                const cls = a.className || '';
                if (cls.includes('website') || cls.includes('url') || cls.includes('link')) {
                    website = h;
                }
            }
        });

        // ── Opening hours ─────────────────────────────────────────────────
        const hours = {};
        document.querySelectorAll('.card-borderline').forEach(card => {
            const day   = card.querySelector('.card--title')?.textContent?.trim();
            const times = card.querySelector('.card--content')?.textContent?.trim();
            if (day) hours[day] = times ?? null;
        });

        // ── Michelin distinction tags ─────────────────────────────────────
        const distinctions = [...document.querySelectorAll(
            '.distinctions-item, [class*="distinction__badge"], .bib-gourmand'
        )].map(el => el.textContent.trim()).filter(Boolean);

        return { name, address, details, description, phone, website, hours, distinctions };
    }""")


def scrape_details(restaurants: list) -> list:
    results = []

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

        for i, restaurant in enumerate(restaurants, 1):
            url = restaurant["link"]
            name = restaurant["name"]
            print(f"[{i}/{len(restaurants)}] {name}")

            try:
                page.goto(url, wait_until="networkidle", timeout=30000)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                time.sleep(0.5)

                data = extract_restaurant_details(page)
                result = {**restaurant, "details": data}
                cuisine = (data.get("details") or {}).get("Cuisine") if data else None
                print(f"  cuisine={cuisine} phone={data.get('phone') if data else None}")

            except Exception as e:
                print(f"  [ERROR] {e}")
                result = {**restaurant, "details": None, "error": str(e)}

            results.append(result)

            if i < len(restaurants):
                time.sleep(1.5)

        browser.close()

    return results


def main():
    print("=== Michelin Detail Page Scraper ===")

    with open(INPUT_FILE, encoding="utf-8") as f:
        restaurants = json.load(f)

    print(f"Loaded {len(restaurants)} restaurants\n")

    results = scrape_details(restaurants)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = f"bib_gourmand_tokyo_details_{timestamp}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    ok = sum(1 for r in results if r.get("details"))
    print(f"\nDone. {ok}/{len(results)} pages extracted.")
    print(f"Saved → {out_path}")


if __name__ == "__main__":
    main()
