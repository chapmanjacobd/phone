#!/usr/bin/python3
"""Scrape laptop product pages with Selenium and dump structured raw data.

Follows the ~/bin reference pattern: arggroups.requests + arggroups.selenium,
then web.load_selenium()/web.quit_selenium().
"""

import json
import time
from pathlib import Path

from library.utils import arggroups, argparse_utils, web
from selenium.webdriver.support.ui import WebDriverWait

EXTRACT_JS = r"""
const txt = (el) => (el ? el.innerText.replace(/\s+/g, ' ').trim() : '');
const first = (sels) => { for (const s of sels) { const el = document.querySelector(s); if (el && txt(el)) return txt(el); } return ''; };
const all = (sels) => {
  const out = [];
  for (const s of sels) for (const el of document.querySelectorAll(s)) {
    const t = txt(el); if (t) out.push(t);
  }
  return [...new Set(out)];
};
const rows = [];
for (const tr of document.querySelectorAll('table tr')) {
  const cells = [...tr.querySelectorAll('th,td')].map(txt).filter(Boolean);
  if (cells.length >= 1 && cells.join(' ').length < 300) rows.push(cells);
}
const bullets = all(['#feature-bullets li', '#productFactsDesktopExpander li', '.product-bullets li', '#product-details li']);
const priceCandidates = all(['.a-price .a-offscreen', '.price-current', '[data-testid="price"]', '.product-price']);
const buyBox = document.querySelector('.product-buy-box');
const buyBoxPrice = buyBox ? ((buyBox.innerText.match(/\$[\d,]+\.\d{2}/) || [''])[0]) : '';
return {
  title: first(['#productTitle', 'h1.product-title', 'h1[data-testid="product-title"]', 'h1']),
  brand: first(['#bylineInfo', '.product-brand']),
  price: (buyBoxPrice || first([
    '#corePriceDisplay_desktop_feature_div .priceToPay .a-offscreen',
    '#corePriceDisplay_desktop_feature_div .a-price .a-offscreen',
    '#corePrice_feature_div .a-offscreen',
    '#price_inside_buybox', '#newBuyBoxPrice',
    '#buybox .a-price .a-offscreen',
    '.price-current', '.product-price .price', '[data-testid="price"]'
  ])),
  priceCandidates: priceCandidates.slice(0, 15),
  availability: first(['#availability', '.product-inventory', '[data-testid="availability"]']),
  conditionBadge: first(['#zeitgeistBadge_feature_div', '#dealBadge_feature_div', '.product-condition']),
  rating: first(['#acrPopover .a-icon-alt', '.rating-number', '[data-testid="rating"]']),
  reviewCount: first(['#acrCustomerReviewText', '.rating-count']),
  bullets: bullets.slice(0, 30),
  rows: rows.slice(0, 400),
  jsonLd: [...document.querySelectorAll('script[type="application/ld+json"]')].map(s => s.textContent).filter(t => t.includes('"price"')).slice(0, 3),
  metaPrice: (document.querySelector('meta[itemprop="price"]') || {}).content || '',
  mainPriceText: txt(buyBox) || txt(document.querySelector('.product-price') || document.querySelector('#product-price')),
  bodyText: document.body.innerText.slice(0, 120000)
};
"""


def main() -> int:
    parser = argparse_utils.ArgumentParser()
    arggroups.requests(parser)
    arggroups.selenium(parser)
    arggroups.debug(parser)
    parser.add_argument("--sleep", type=float, default=2.0, help="Seconds to wait between page loads")
    parser.add_argument("--output", default="laptops_raw.json")
    parser.add_argument("urls", nargs="+")
    parser.set_defaults(selenium=True, cookies_from_browser="firefox")
    args = parser.parse_args()

    arggroups.selenium_post(args)
    driver = args.driver
    driver.set_page_load_timeout(90)
    driver.set_script_timeout(60)

    results = []
    try:
        for i, url in enumerate(args.urls):
            if i:
                time.sleep(args.sleep)
            print(f"[{i + 1}/{len(args.urls)}] {url}", flush=True)
            rec = {"url": url}
            try:
                driver.get(url)
                WebDriverWait(driver, 30).until(
                    lambda d: d.execute_script("return document.readyState") == "complete"
                )
                time.sleep(3)  # let price/spec widgets settle
                rec.update(driver.execute_script(EXTRACT_JS))
                rec["final_url"] = driver.current_url
                rec["ok"] = True
            except Exception as exc:
                rec["ok"] = False
                rec["error"] = repr(exc)
            results.append(rec)
            print(f"    ok={rec['ok']} title={rec.get('title', '')[:90]!r}", flush=True)
    finally:
        web.quit_selenium(args)

    out = Path(args.output)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
