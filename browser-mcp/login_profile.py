"""Open the EDM Food browser profile with a visible window so you can sign in by hand.

Run on the studio host (at its screen or over Screen Sharing):
    ~/llm/browser-mcp/.venv/bin/python ~/llm/browser-mcp/login_profile.py

Type your own passwords in the window; nothing here reads or stores them. Chromium keeps the
resulting session cookies in ~/llm/browser-profiles/food, which the guarded food agents reuse.
Close the window when done. Do not run while an order is searching (the profile is single-use).
"""
import asyncio
import os

from patchright.async_api import async_playwright

PROFILE = os.path.expanduser("~/llm/browser-profiles/food")
SITES = ["https://www.doordash.com/", "https://www.ubereats.com/", "https://www.grubhub.com/"]


async def main():
    os.makedirs(PROFILE, mode=0o700, exist_ok=True)
    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(PROFILE, headless=False, no_viewport=True, locale="en-US")
        for i, url in enumerate(SITES):
            page = ctx.pages[0] if i == 0 and ctx.pages else await ctx.new_page()
            await page.goto(url)
        print("Sign in to each tab, then close the browser window to save the profile.")
        closed = asyncio.Event()
        ctx.on("close", lambda *_: closed.set())
        await closed.wait()
    print(f"Saved session in {PROFILE}")


asyncio.run(main())
