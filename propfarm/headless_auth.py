"""Reuses the BYOS headless-login: an invisible Chromium logs in to topstepx.com and the
JWT is intercepted from the Authorization header. Same mechanism and credentials as BYOS,
so no official API key is needed. Used only to mint a REST token; never opens a realtime hub."""
import asyncio
import os

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"


async def _fetch():
    from playwright.async_api import async_playwright

    user, password = os.getenv("TOPSTEPX_USERNAME"), os.getenv("TOPSTEPX_PASSWORD")
    if not user or not password:
        raise RuntimeError("TOPSTEPX_USERNAME / TOPSTEPX_PASSWORD ontbreken in de omgeving")
    jwt = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        page = await (await browser.new_context(user_agent=UA)).new_page()

        async def intercept(route, request):
            nonlocal jwt
            auth = request.headers.get("authorization", "")
            if auth.startswith("Bearer ey") and len(auth) > 110:
                jwt = auth.split("Bearer ", 1)[1]
            await route.continue_()

        await page.route("**/*", intercept)
        await page.goto("https://topstepx.com/login", timeout=30000)
        await page.wait_for_selector('input[name="userName"]', timeout=15000)
        await page.type('input[name="userName"]', user, delay=60)
        await page.type('input[name="password"]', password, delay=60)
        await page.press('input[name="password"]', "Enter")
        for _ in range(30):
            if jwt:
                break
            await asyncio.sleep(1)
        await browser.close()
    if not jwt:
        raise RuntimeError("Geen JWT ontvangen — login mislukt of selectors gewijzigd")
    return jwt


def fetch_jwt():
    return asyncio.run(_fetch())
