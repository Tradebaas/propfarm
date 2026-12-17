"""Reuses the BYOS approach: an invisible Chromium logs in to Topstep and the JWT is intercepted from
the Authorization header. Same credentials as BYOS, no official API key. REST token only, never a hub.

Topstep's hosted login (login.topstep.com) uses email + password + a one-time code by e-mail. The code
can't be entered unattended, so: the first login is interactive (you type the e-mailed code once, at the
terminal) and the browser session is saved to ~/.propfarm/ts_state.json. Every later login reuses that
session silently, with no code. If the session expires, run `./executor.sh login` on the Mac to refresh it.
"""
import asyncio
import os
import sys

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
HOME_DIR = os.environ.get("PROPFARM_HOME") or os.path.join(os.path.expanduser("~"), ".propfarm")
STATE_FILE = os.path.join(HOME_DIR, "ts_state.json")

USER_SEL = ['input[type="email"]', 'input[name="userName"]', 'input[name="username"]', 'input[name="email"]',
            'input[autocomplete="username"]', 'input[autocomplete="email"]', 'input[id*="user" i]', 'input[id*="email" i]']
PASS_SEL = ['input[type="password"]', 'input[name="password"]', 'input[autocomplete="current-password"]', 'input[id*="pass" i]']
OTP_SEL = ['input[autocomplete="one-time-code"]', 'input[name*="code" i]', 'input[name*="otp" i]', 'input[name*="token" i]',
           'input[name*="verif" i]', 'input[id*="code" i]', 'input[id*="otp" i]', 'input[inputmode="numeric"]',
           'input[type="tel"]', 'input[maxlength="1"]']
REMEMBER_WORDS = ("remember", "trust", "device", "onthoud", "vertrouw")
# Primary submit controls only; never the social/SSO buttons (Google, Apple) that also match "Sign in".
SUBMIT_SEL = ['button[type="submit"]', 'input[type="submit"]', 'button:has-text("Continue")', 'button:has-text("Doorgaan")',
              'button:has-text("Next")', 'button:has-text("Volgende")', 'button:has-text("Verify")', 'button:has-text("Verifieer")']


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


async def _check_remember(page):
    for box in await page.locator('input[type="checkbox"]').all():
        try:
            ctx = (await box.evaluate(
                "e => (e.name||'')+' '+(e.id||'')+' '+(e.getAttribute('aria-label')||'')+' '+((e.closest('label')||{}).innerText||'')")).lower()
            if any(w in ctx for w in REMEMBER_WORDS) and not await box.is_checked():
                await box.check()
        except Exception:
            continue


async def _wait_jwt(get, seconds):
    for _ in range(seconds):
        if get():
            return True
        await asyncio.sleep(1)
    return False


async def _fetch(force=False):
    from playwright.async_api import async_playwright

    user, password = os.getenv("TOPSTEPX_USERNAME"), os.getenv("TOPSTEPX_PASSWORD")
    if not user or not password:
        raise RuntimeError("TOPSTEPX_USERNAME / TOPSTEPX_PASSWORD ontbreken in de omgeving")
    have_state = os.path.exists(STATE_FILE) and not force
    interactive = sys.stdin.isatty()
    jwt = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = await browser.new_context(user_agent=UA, storage_state=STATE_FILE if have_state else None)
        page = await context.new_page()

        async def intercept(route, request):
            nonlocal jwt
            auth = request.headers.get("authorization", "")
            if auth.startswith("Bearer ey") and len(auth) > 110:
                jwt = auth.split("Bearer ", 1)[1]
            await route.continue_()

        await page.route("**/*", intercept)
        try:
            # 1. Try the saved session first: load the app and see if a token flows.
            if have_state:
                try:
                    await page.goto("https://topstepx.com/trade", timeout=45000, wait_until="domcontentloaded")
                except Exception:
                    pass
                await _wait_jwt(lambda: jwt, 12)
            # 2. No valid session: log in. Only possible with someone at the terminal (the e-mail code).
            if not jwt:
                if not interactive:
                    raise RuntimeError("geen geldige TopStep-sessie; draai `./executor.sh login` op de Mac om opnieuw in te loggen")
                await page.goto("https://topstepx.com/login", timeout=45000, wait_until="domcontentloaded")
                user_field = await _first(page, USER_SEL, 20000)
                if user_field is None:
                    raise RuntimeError(f"e-mailveld niet gevonden — {await _seen(page)}")
                await _enter(page, user_field, user)
                pass_field = await _first(page, PASS_SEL, 2500)
                if pass_field is None:
                    pass_field = await _advance(page, user_field, PASS_SEL)
                if pass_field is None:
                    raise RuntimeError(f"wachtwoordveld niet gevonden — {await _seen(page)}")
                await _enter(page, pass_field, password)
                await _advance(page, pass_field, OTP_SEL + USER_SEL)  # move on; OTP step or straight through
                # 3. One-time e-mail code, if Topstep asks for it.
                if not jwt:
                    otp_field = await _first(page, OTP_SEL, 8000)
                    if otp_field is not None:
                        code = input("  Voer de code uit je TopStep-mail in: ").strip()
                        await _enter(page, otp_field, code)
                        await _check_remember(page)
                        try:
                            await otp_field.press("Enter")
                        except Exception:
                            pass
                        await _click_submit(page)
                # 4. Wait for the token, nudging to /trade once.
                for i in range(90):
                    if jwt:
                        break
                    if i == 20 and "topstepx.com" in page.url:
                        try:
                            await page.goto("https://topstepx.com/trade", timeout=30000, wait_until="domcontentloaded")
                        except Exception:
                            pass
                    await asyncio.sleep(1)
            # Save the session so later runs need no code.
            if jwt:
                try:
                    os.makedirs(HOME_DIR, exist_ok=True)
                    await context.storage_state(path=STATE_FILE)
                    os.chmod(STATE_FILE, 0o600)
                except Exception:
                    pass
            else:
                diag = await _seen(page)
        finally:
            await browser.close()
    if not jwt:
        raise RuntimeError(f"geen JWT ontvangen na login — {diag}")
    return jwt


def fetch_jwt(force=False):
    return asyncio.run(_fetch(force))
