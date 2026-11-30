"""Patchright (undetected Playwright) browser as an MCP stdio server for Claude Code.

One headless Chromium per server process; Claude Code starts a fresh server per
`claude -p` run, so each Open WebUI request gets a clean browser.

Pages are described by `snapshot`: visible text plus numbered interactive
elements ([ref]) that `click` / `type_text` accept.
"""
import os
import re

from mcp.server.mcpserver import Image, MCPServer
from patchright.async_api import async_playwright

HEADLESS = os.environ.get("BROWSER_HEADLESS", "1") != "0"
TEXT_LIMIT = 12000
ELEMENT_LIMIT = 150
TIMEOUT_MS = 30000
# Opt-in (set per MCP config; see mcp.example.json):
#   BROWSER_PROFILE  persistent Chromium profile dir (the user logs in there by hand; no passwords stored)
#   BROWSER_GUARD    "search" = read-only; "cart" = may add to cart. Both block sign-in, checkout and payment.
PROFILE = os.path.expanduser(os.environ.get("BROWSER_PROFILE", "")) or None
GUARD = os.environ.get("BROWSER_GUARD", "")
BLOCK_URL = re.compile(r"/(checkout|payment|payments|pay|billing|wallet|place-?order|order-?confirm\w*|login|log-in|signin|sign-in|"
                       r"signup|sign-up|register|auth|identity)(?=[/?#.]|$)|//(auth|login|identity|accounts?)\.", re.I)
BLOCK_LABEL = re.compile(r"check ?out|place (your )?order|pay( now|\b)|confirm (order|payment|purchase)|submit order|buy now|"
                         r"sign ?(in|up)|log ?in|continue to payment|add (a )?(card|payment)", re.I)
CART_LABEL = re.compile(r"add (to (cart|order|bag)|item)|add \d+ to|\+ ?add\b", re.I)
SECRET_FIELD = re.compile(r"pass|card|cc-|cvv|cvc|csc|expir|ssn|security.?code|otp|one.?time", re.I)

server = MCPServer("browser", instructions=(
    "Real Chromium browser (Patchright). Use it for JS-heavy or bot-protected pages that "
    "WebFetch cannot read. Call navigate, read the snapshot, then click/type_text by [ref]."))
_state = {}

# Tag visible interactive elements with data-mcp-ref and list them.
LIST_ELEMENTS_JS = """(limit) => {
  const sel = 'a[href],button,input:not([type=hidden]),textarea,select,[role=button],[role=link],[onclick],[contenteditable=true]';
  document.querySelectorAll('[data-mcp-ref]').forEach(e => e.removeAttribute('data-mcp-ref'));
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    if (!r.width || !r.height || s.visibility === 'hidden' || s.display === 'none') continue;
    const ref = out.length + 1;
    el.setAttribute('data-mcp-ref', ref);
    const label = (el.innerText || el.value || el.getAttribute('aria-label') || el.placeholder ||
                   el.title || el.name || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
    const tag = el.tagName.toLowerCase() + (el.type ? ':' + el.type : '');
    out.push(`[${ref}] ${tag} ${label}` + (el.href ? ` -> ${el.href.slice(0, 120)}` : ''));
    if (out.length >= limit) break;
  }
  return out;
}"""


async def page():
    """Return the current page, launching the browser on first use."""
    if "page" not in _state:
        pw = await async_playwright().start()
        if PROFILE:  # logged-in profile; fails fast if another process holds it
            ctx = await pw.chromium.launch_persistent_context(PROFILE, headless=HEADLESS,
                                                              viewport={"width": 1280, "height": 900}, locale="en-US")
        else:
            browser = await pw.chromium.launch(headless=HEADLESS)
            ctx = await browser.new_context(viewport={"width": 1280, "height": 900}, locale="en-US")
        ctx.set_default_timeout(TIMEOUT_MS)
        if GUARD:
            await ctx.route("**/*", _route)
        _state.update(pw=pw, ctx=ctx, page=ctx.pages[0] if ctx.pages else await ctx.new_page())
    return _state["page"]


async def _route(route):
    """Guard: abort top-level/frame navigations to sign-in, checkout or payment URLs."""
    req = route.request
    if req.is_navigation_request() and BLOCK_URL.search(req.url.split("?")[0]):
        _state["blocked"] = req.url
        return await route.abort("blockedbyclient")
    await route.continue_()


def guard_note(r=""):
    b = _state.pop("blocked", None)
    return (f"GUARD: blocked navigation to {b[:120]} (sign-in, checkout and payment are not allowed; stop here)\n\n" if b else "") + r


async def check_target(el, typing=False):
    """Guard: refuse clicks on sign-in / checkout / pay controls (and add-to-cart in search mode), and secret fields."""
    if not GUARD:
        return None
    info = await el.evaluate("""e => [e.innerText || e.value || '', e.getAttribute('aria-label') || '', e.title || '',
        e.type || '', e.name || '', e.id || '', e.getAttribute('autocomplete') || '', e.getAttribute('href') || '',
        (e.closest('form') || {}).action || ''].join(' | ')""")
    if typing and SECRET_FIELD.search(info):
        return f"GUARD: refusing to type into a password / payment field ({info[:100]})"
    if BLOCK_LABEL.search(info) or BLOCK_URL.search(info):
        return f"GUARD: refusing to click a sign-in / checkout / payment control ({info[:100]})"
    if GUARD == "search" and CART_LABEL.search(info):
        return f"GUARD: search mode cannot add to cart ({info[:100]})"
    return None


async def describe(p):
    """Title, URL, visible text and numbered interactive elements of the page."""
    try:
        await p.wait_for_load_state("domcontentloaded")
        text = await p.inner_text("body")
    except Exception as e:  # page mid-navigation, no body, etc.
        text = f"(could not read page text: {e})"
    text = "\n".join(line for line in (l.strip() for l in text.splitlines()) if line)
    if len(text) > TEXT_LIMIT:
        text = text[:TEXT_LIMIT] + f"\n… (truncated, {len(text):,} chars total)"
    elements = await p.evaluate(LIST_ELEMENTS_JS, ELEMENT_LIMIT)
    return (f"Title: {await p.title()}\nURL: {p.url}\n\n--- Text ---\n{text}\n\n"
            f"--- Interactive elements ---\n" + "\n".join(elements))


def locate(p, target):
    """A [ref] number from the last snapshot, otherwise a CSS selector or visible text."""
    t = str(target).strip().strip("[]")
    if t.isdigit():
        return p.locator(f'[data-mcp-ref="{t}"]')
    if t[:1] in "#.[" or "=" in t or ">" in t:
        return p.locator(t).first
    return p.get_by_text(t, exact=False).first


@server.tool()
async def navigate(url: str) -> str:
    """Open a URL and return a page snapshot."""
    p = await page()
    url = url if "://" in url else "https://" + url
    if GUARD and BLOCK_URL.search(url.split("?")[0]):
        return f"GUARD: navigation to {url[:120]} is blocked (sign-in, checkout and payment are not allowed)"
    try:
        await p.goto(url, wait_until="domcontentloaded")
    except Exception as e:
        if not _state.get("blocked"):
            raise
    return guard_note(await describe(p))


@server.tool()
async def snapshot() -> str:
    """Re-read the current page (text plus numbered interactive elements)."""
    return await describe(await page())


@server.tool()
async def click(target: str) -> str:
    """Click an element: a [ref] number from the snapshot, a CSS selector, or visible text."""
    p = await page()
    el = locate(p, target)
    if msg := await check_target(el):
        return msg
    await el.click()
    await p.wait_for_timeout(800)
    return guard_note(await describe(p))


@server.tool()
async def type_text(target: str, text: str, submit: bool = False) -> str:
    """Fill an input ([ref], selector, or label text); press Enter afterwards if submit."""
    p = await page()
    el = locate(p, target)
    if msg := await check_target(el, typing=True):
        return msg
    await el.fill(text)
    if submit:
        await el.press("Enter")
        await p.wait_for_timeout(1500)
    return guard_note(await describe(p))


@server.tool()
async def press_key(key: str) -> str:
    """Press a key on the page, e.g. Enter, Escape, PageDown, ArrowDown."""
    p = await page()
    if GUARD and key.lower() in ("enter", "space", " ") and (msg := await check_target(await p.evaluate_handle("document.activeElement || document.body"))):
        return msg
    await p.keyboard.press(key)
    await p.wait_for_timeout(500)
    return guard_note(await describe(p))


@server.tool()
async def go_back() -> str:
    """Go back in history."""
    p = await page()
    await p.go_back()
    return await describe(p)


@server.tool()
async def screenshot(full_page: bool = False) -> Image:
    """PNG screenshot of the current page."""
    p = await page()
    return Image(data=await p.screenshot(full_page=full_page), format="png")


if __name__ == "__main__":
    server.run("stdio")
