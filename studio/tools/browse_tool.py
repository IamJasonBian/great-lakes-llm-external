"""OpenAPI tool server for Open WebUI: drive a half-screen Safari window to search and read pages.

Listens on 127.0.0.1:8093. POST /search {"query": ...} opens the results in the Safari window
(top half of the screen) and returns the page's links; POST /open_page {"url": ...} navigates the
same window and returns the page text.
"""
import base64
import html
import json
import re
import subprocess
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8093
SEARCH_URL = "https://www.bing.com/search?q="  # server-rendered: results are in the page source
CHALLENGE = re.compile(r"confirm (this search was made by a human|you are human)|captcha|unusual traffic", re.I)
MAX_TEXT = 8000
WIN = {"id": None}  # the Safari window this tool owns; other Safari windows are left alone


def obj(props, required):
    return {"type": "object", "required": required, "properties": props}


def op(op_id, summary, props, required, out):
    return {"post": {"operationId": op_id, "summary": summary,
                     "requestBody": {"required": True, "content": {"application/json": {"schema": obj(props, required)}}},
                     "responses": {"200": {"description": "ok", "content": {"application/json": {"schema": out}}}}}}


SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "Browser", "version": "1.0.0",
             "description": "Search the web and read pages in a visible half-screen Safari window on the studio host."},
    "servers": [{"url": f"http://127.0.0.1:{PORT}"}],
    "paths": {
        "/search": op("search", "Search the web in the visible browser; returns result titles and URLs.",
                      {"query": {"type": "string", "description": "What to search for."}}, ["query"],
                      obj({"url": {"type": "string"}, "results": {"type": "array"}}, [])),
        "/open_page": op("open_page", "Open a URL in the visible browser and return its text.",
                         {"url": {"type": "string", "description": "Absolute http(s) URL, e.g. from search results."}},
                         ["url"], obj({"url": {"type": "string"}, "title": {"type": "string"},
                                       "text": {"type": "string"}}, [])),
    },
}


def osa(script):
    """Run AppleScript and return stdout.

    Raises:
        RuntimeError: osascript failed (e.g. Automation permission denied).
    """
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise RuntimeError(p.stderr.strip())
    return p.stdout.strip()


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def show(url):
    """Load url in the tool's Safari window (top half of the main screen), wait for it, return (title, html)."""
    w, h = (int(n) for n in osa('tell application "Finder" to get bounds of window of desktop').split(", ")[2:])
    WIN["id"] = int(osa(f'''tell application "Safari"
  set wid to {WIN["id"] or 0}
  if not (exists window id wid) then
    make new document
    set wid to id of front window
  end if
  set URL of current tab of window id wid to {q(url)}
  set bounds of window id wid to {{0, 25, {w}, {h // 2}}}
  return wid
end tell'''))
    deadline, src = time.time() + 20, ""
    time.sleep(1.5)
    while time.time() < deadline:  # page source is empty until the load finishes
        src = osa(f'tell application "Safari" to get source of current tab of window id {WIN["id"]}')
        if "</html>" in src.lower():
            break
        time.sleep(1)
    title = osa(f'tell application "Safari" to get name of current tab of window id {WIN["id"]}')
    return title, src


def unwrap(href):
    """Turn a Bing click-tracking link (bing.com/ck/a?...&u=a1<base64>) into the target URL."""
    m = re.search(r"[?&]u=a1([^&]+)", href)
    if "bing.com/ck/" in href and m:
        b = m.group(1)
        return base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode(errors="replace")
    return href


def links(src, base):
    """Result titles and URLs: the <h2><a> headings Bing uses for organic results."""
    out, seen = [], set()
    for href, label in re.findall(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', src, re.S | re.I):
        href = unwrap(urllib.parse.urljoin(base, html.unescape(href)))
        text = html.unescape(re.sub(r"<[^>]+>|\s+", " ", label)).strip()
        if text and href.startswith("http") and "bing.com/aclk" not in href and href not in seen:  # skip ads
            seen.add(href)
            out.append({"title": text[:200], "url": href})
    return out[:10]


def page_text():
    text = osa(f'tell application "Safari" to get text of current tab of window id {WIN["id"]}')
    return re.sub(r"\n\s*\n+", "\n\n", text)[:MAX_TEXT]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{time.strftime('%F %T')} {fmt % args}", flush=True)

    def _json(self, code, obj_):
        data = json.dumps(obj_).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/") in ("/openapi.json", ""):
            return self._json(200, SPEC)
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.rstrip("/")
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        try:
            if path == "/search":
                url = SEARCH_URL + urllib.parse.quote_plus(args.get("query", ""))
                _, src = show(url)
                if CHALLENGE.search(page_text()[:2000]):
                    return self._json(200, {"url": url, "results": [], "note":
                                            "The search page is asking for a human check. Ask the user to solve it "
                                            "in the Safari window on the studio host, then search again."})
                return self._json(200, {"url": url, "results": links(src, url)})
            if path == "/open_page":
                url = args.get("url", "")
                if not url.startswith(("http://", "https://")):
                    return self._json(400, {"error": "url must be http(s)"})
                title, _ = show(url)
                return self._json(200, {"url": url, "title": title, "text": page_text()})
            self._json(404, {"error": "not found"})
        except Exception as e:
            self._json(502, {"error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
