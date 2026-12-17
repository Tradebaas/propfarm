"""Reuses the BYOS approach: an invisible Chromium logs in to Topstep and the JWT is intercepted from
the Authorization header. Same credentials as BYOS, no official API key. REST token only, never a hub.

Topstep moved login to a hosted page (login.topstep.com) whose field names differ per flow, so this
discovers the username and password fields instead of hard-coding them, handles a two-step login, and on
failure reports the fields it saw so the selectors can be fixed in one go."""
import asyncio
import os

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
USER_SEL = ['input[type="email"]', 'input[name="userName"]', 'input[name="username"]', 'input[name="email"]',
            'input[autocomplete="username"]', 'input[autocomplete="email"]', 'input[id*="user" i]', 'input[id*="email" i]']
PASS_SEL = ['input[type="password"]', 'input[name="password"]', 'input[autocomplete="current-password"]', 'input[id*="pass" i]']
# Primary submit controls only; never the social/SSO buttons (Google, Apple) that also match "Sign in".
SUBMIT_SEL = ['button[type="submit"]', 'input[type="submit"]', 'button:has-text("Continue")',
              'button:has-text("Doorgaan")', 'button:has-text("Next")', 'button:has-text("Volgende")']


async def _first(page, selectors, timeout=15000):
    deadline = asyncio.get_event_loop().time() + timeout / 1000
    while asyncio.get_event_loop().time() < deadline:
        for sel in selectors:
            loc = page.locator(sel).first
            try:
                if await loc.is_visible():
                    return loc
            except Exception:
                continue
        await asyncio.sleep(0.4)
    return None


async def _seen(page):
    data = await page.evaluate(
        "() => ({"
        "inputs:[...document.querySelectorAll('input')].map(e=>({name:e.name,type:e.type,id:e.id,ph:e.placeholder,val:e.value?('len'+e.value.length):''})),"
        "buttons:[...document.querySelectorAll('button,input[type=submit],[role=button]')].map(b=>({t:(b.innerText||b.value||'').trim().slice(0,30),type:b.type,dis:!!b.disabled})),"
        "errs:[...document.querySelectorAll('[role=alert],[class*=error i],[class*=invalid i]')].map(e=>(e.innerText||'').trim().slice(0,90)).filter(Boolean).slice(0,4)"
        "})")
    return f"url={page.url} {data}"


async def _enter(page, field, value):
    """Type a value with real keystrokes so React registers it, then blur to trigger validation."""
    try:
        await field.click()
        await field.fill("")
        await field.type(value, delay=25)
        await page.keyboard.press("Tab")
        await asyncio.sleep(0.6)
    except Exception:
        await field.fill(value)


async def _click_submit(page):
    for sel in SUBMIT_SEL:
        btn = page.locator(sel).first
        try:
            if await btn.is_visible() and await btn.is_enabled():
                await btn.click()
                return True
        except Exception:
            continue
    return False


async def _advance(page, field, next_selectors):
    """Move past a step: Enter first (submits the form, never an SSO button), then the submit button."""
    try:
        await field.press("Enter")
    except Exception:
        pass
    found = await _first(page, next_selectors, 6000)
    if found is None:
        await _click_submit(page)
        found = await _first(page, next_selectors, 15000)
    return found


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
        try:
            await page.goto("https://topstepx.com/login", timeout=45000, wait_until="domcontentloaded")
            user_field = await _first(page, USER_SEL, 20000)
            if user_field is None:
                raise RuntimeError(f"gebruikersnaamveld niet gevonden — {await _seen(page)}")
            await _enter(page, user_field, user)
            pass_field = await _first(page, PASS_SEL, 2500)
            if pass_field is None:
                pass_field = await _advance(page, user_field, PASS_SEL)
            if pass_field is None:
                raise RuntimeError(f"wachtwoordveld niet gevonden — {await _seen(page)}")
            await _enter(page, pass_field, password)
            try:
                await pass_field.press("Enter")
            except Exception:
                pass
            await _click_submit(page)
            for i in range(90):
                if jwt:
                    break
                if i == 25 and "topstepx.com" in page.url:
                    try:
                        await page.goto("https://topstepx.com/trade", timeout=30000, wait_until="domcontentloaded")
                    except Exception:
                        pass
                await asyncio.sleep(1)
        finally:
            if not jwt:
                try:
                    diag = await _seen(page)
                except Exception:
                    diag = f"url={page.url}"
            await browser.close()
    if not jwt:
        raise RuntimeError(f"geen JWT ontvangen na login — {diag}")
    return jwt


def fetch_jwt():
    return asyncio.run(_fetch())
