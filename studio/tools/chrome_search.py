"""Open WebUI "external" web search backed by a fresh Chromium instance per query.

Listens on 127.0.0.1:8094. POST /search {"query": str, "count": int} launches Chromium
(visible on the Studio screen unless HEADLESS=1), searches DuckDuckGo's HTML endpoint,
opens the top results, and returns [{"link", "title", "snippet"}] where snippet is the
page's visible text trimmed to PAGE_CHARS (Open WebUI uses it directly as context).
"""
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

HEADLESS = os.environ.get("HEADLESS") == "1"
PAGE_CHARS = int(os.environ.get("PAGE_CHARS", "2500"))
PAGE_TIMEOUT_MS = 12000
LOCK = threading.Lock()  # one browser at a time; searches are short


def real_url(href):
    """Unwrap DuckDuckGo's /l/?uddg= redirect links."""
    parsed = urllib.parse.urlparse(href if "://" in href else "https:" + href)
    target = urllib.parse.parse_qs(parsed.query).get("uddg")
    return target[0] if target else href


def search(query, count):
    """Run one search in a new Chromium instance.

    Args:
        query: Search terms from Open WebUI.
        count: Number of results wanted.

    Returns:
        List of {"link", "title", "snippet"} dicts.
    """
    with LOCK, sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        try:
            page = browser.new_page()
            page.goto("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(query),
                      timeout=PAGE_TIMEOUT_MS, wait_until="domcontentloaded")
            hits = page.eval_on_selector_all(
                ".result", """els => els.map(e => ({
                    href: e.querySelector('a.result__a')?.getAttribute('href') || '',
                    title: e.querySelector('a.result__a')?.innerText || '',
                    snippet: e.querySelector('.result__snippet')?.innerText || ''}))""")
            results = []
            for h in hits:
                if not h["href"] or "duckduckgo.com/y.js" in h["href"]:
                    continue  # skip ads
                results.append({"link": real_url(h["href"]), "title": h["title"].strip(), "snippet": h["snippet"].strip()})
                if len(results) >= count:
                    break
            for r in results:
                try:
                    page.goto(r["link"], timeout=PAGE_TIMEOUT_MS, wait_until="domcontentloaded")
                    text = " ".join(page.inner_text("body", timeout=5000).split())
                    if text:
                        r["snippet"] = (r["snippet"] + "\n\n" + text)[:PAGE_CHARS]
                except Exception as e:
                    print(f"{time.strftime('%F %T')} page failed {r['link']}: {type(e).__name__}", flush=True)
            return results
        finally:
            browser.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{time.strftime('%F %T')} {fmt % args}", flush=True)

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path.rstrip("/") != "/search":
            return self._json(404, {"error": "not found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        query, count = body.get("query", ""), int(body.get("count") or 3)
        t0 = time.time()
        try:
            results = search(query, count)
        except Exception as e:
            print(f"{time.strftime('%F %T')} search failed for {query!r}: {type(e).__name__}: {e}", flush=True)
            return self._json(502, [])
        print(f"{time.strftime('%F %T')} search {query!r}: {len(results)} results in {time.time() - t0:.1f}s", flush=True)
        self._json(200, results)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8094), Handler).serve_forever()
