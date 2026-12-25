"""Capture a reading path in Chrome for manual before/after comparison.

Install playwright, then run python scripts/reading_path.py BASE_URL OUTPUT_DIR.
Review screenshots alongside the same content. For each piece of UI copy,
ask what disappears if removed, what repeats, and when readers need it.
Positions describe the layout, not the value of copy.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright


def capture(page, out, name, selectors):
    page.evaluate("document.fonts.ready")
    page.screenshot(path=out / f"{name}.png")
    record = page.evaluate("""selectors => {
      const tab = document.querySelector('.tabbar')?.getBoundingClientRect();
      const bottom = tab?.height ? Math.min(tab.top, innerHeight) : innerHeight;
      const result = {url: location.pathname, bottom,
        sample: document.querySelector('main').innerText.slice(0, 350)};
      for (const [key, selector] of Object.entries(selectors)) {
        const el = document.querySelector(selector);
        if (!el) continue;
        const box = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        const line = parseFloat(style.lineHeight);
        result[key] = {
          text: el.innerText.slice(0, 100), size: style.fontSize,
          top: Math.round(box.top), end: Math.round(box.bottom),
          visibleLines: line ? Math.max(0, Math.floor(
            (Math.min(bottom, box.bottom) - Math.max(0, box.top) + .5) / line
          )) : null
        };
      }
      return result;
    }""", selectors)
    print(name, json.dumps(record, ensure_ascii=False), flush=True)
    (out / f"{name}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2))


def inspect(browser, base, out, width, height):
    page = browser.new_page(viewport=dict(width=width, height=height), is_mobile=width < 600)
    page.route("https://metrics.datahot.xiahongbin.com/**", lambda route: route.abort())
    for path, container in [('index', '#timeline'), ('hot', '.rank-list')]:
        page.goto(urljoin(base, path + '.html'), wait_until='domcontentloaded')
        card = container + ' .item'
        links = page.locator(card + ' h3 a')
        links.first.wait_for()
        capture(page, out, f'{width}-{path}', {
            'title': card + ' h3', 'summary': card + ' .sum', 'source': card + ' .card-source',
        })
        if path == 'index':
            candidates = links.evaluate_all("links => links.slice(0, 5).map(a => a.href)")
    for url in candidates:
        page.goto(url, wait_until='domcontentloaded')
        page.locator('.article-content h1').wait_for()
        if page.locator('.fulltext').is_visible():
            capture(page, out, f'{width}-detail', {
                'title': '.article-content h1', 'source': '.meta-source-link, .meta-source-text',
                'body': '.fulltext', 'opening': '.fulltext p',
            })
            break
    else:
        raise RuntimeError('No full article among first five items')
    for path, target in {
        'topics': '.tcard-main h3',
        'for-me': '.fm-signal-title',
        'favorites': '#favList .favorites-empty',
        'sources': '.source-name',
        'audio': '.audio-row-copy h2',
        'cases': '.case-card-body',
    }.items():
        page.goto(urljoin(base, path + '.html'), wait_until='domcontentloaded')
        page.locator(target).first.wait_for()
        capture(page, out, f'{width}-{path}', {'entry': target})
    page.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base')
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(channel='chrome')
        for viewport in ((390, 844), (1440, 900)):
            inspect(chrome, args.base.rstrip('/') + '/', args.out, *viewport)
        chrome.close()
