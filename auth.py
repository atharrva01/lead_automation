"""Email and password login for when the app is on the internet (APP_PASSWORD is set).
Only the one account in APP_EMAIL and APP_PASSWORD can sign in.

Without APP_PASSWORD the app only answers on this computer (localhost), as before.
A signed cookie keeps you logged in for a week; changing the password logs everyone out.
"""

import hashlib
import hmac
import threading
import time

import research

COOKIE = "ld_session"
WEEK = 7 * 24 * 3600
MAX_FAILS = 5
LOCK_SECONDS = 15 * 60

_fails = {}
_fails_lock = threading.Lock()


def password():
    return research.setting("APP_PASSWORD")


def email():
    return research.setting("APP_EMAIL").lower()


def enabled():
    return bool(password())


def _key():
    # Sessions are signed with the password itself, so no second secret is needed.
    return hashlib.sha256(f"lead-desk-session:{email()}:{password()}".encode()).digest()


def _sign(text):
    return hmac.new(_key(), text.encode(), hashlib.sha256).hexdigest()


def new_session():
    expires = str(int(time.time()) + WEEK)
    return f"{expires}.{_sign(expires)}"


def valid_session(value):
    expires, _, signature = (value or "").partition(".")
    if not expires.isdigit() or not hmac.compare_digest(signature, _sign(expires)):
        return False
    return int(expires) > time.time()


def _over(key, limit):
    count, since = _fails.get(key, (0, 0.0))
    if time.time() - since >= LOCK_SECONDS:
        _fails.pop(key, None)
        return False
    return count >= limit


def locked(ip):
    # Per address, plus an overall cap in case someone rotates addresses.
    with _fails_lock:
        return _over(ip, MAX_FAILS) or _over("*", MAX_FAILS * 4)


def _record_fail(key):
    count, since = _fails.get(key, (0, time.time()))
    _fails[key] = (count + 1, since)


def check_login(ip, typed_email, typed_password):
    """True if right. Wrong guesses are slowed down and locked out after a few tries."""
    if locked(ip):
        return False
    # Both are compared every time, so timing does not reveal which one was wrong.
    email_ok = hmac.compare_digest(typed_email.strip().lower().encode(), email().encode())
    password_ok = hmac.compare_digest(typed_password.encode(), password().encode())
    if email_ok and password_ok and email():
        with _fails_lock:
            _fails.pop(ip, None)
        return True
    with _fails_lock:
        _record_fail(ip)
        _record_fail("*")
    time.sleep(1)
    return False


LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bima Bridge · Sign in</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg%20xmlns%3D%27http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%27%20viewBox%3D%270%200%2032%2032%27%3E%3Crect%20width%3D%2732%27%20height%3D%2732%27%20rx%3D%278%27%20fill%3D%27%235b3fd6%27%2F%3E%3Cpath%20d%3D%27M5%2021%20Q16%204%2027%2021%27%20fill%3D%27none%27%20stroke%3D%27white%27%20stroke-width%3D%272.4%27%20stroke-linecap%3D%27round%27%2F%3E%3Cpath%20d%3D%27M3.5%2021h25%27%20stroke%3D%27white%27%20stroke-width%3D%273%27%20stroke-linecap%3D%27round%27%2F%3E%3Cpath%20d%3D%27M11%2021v-6M16%2021v-8M21%2021v-6M9%2025h14%27%20stroke%3D%27white%27%20stroke-width%3D%271.8%27%20stroke-linecap%3D%27round%27%2F%3E%3C%2Fsvg%3E">
<style>
  * { box-sizing:border-box; }
  body { margin:0; min-height:100vh; display:grid; place-items:center; background:#f6f7fb; color:#0f1424;
         font:14px/1.5 "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  form { width:min(360px, 92vw); background:#fff; border:1px solid #e7e9f0; border-radius:16px; padding:28px;
         box-shadow:0 1px 3px rgba(15,20,36,.06), 0 12px 32px -12px rgba(15,20,36,.15); }
  .logo { width:40px; height:40px; border-radius:11px; display:grid; place-items:center; color:#fff; font-weight:700;
          background:linear-gradient(135deg, #5b3fd6, #8b5cf6); margin-bottom:16px; }
  .logo svg { width:28px; height:28px; }
  h1 { font-size:20px; margin:0 0 4px; letter-spacing:-.01em; }
  p { color:#5b6478; margin:0 0 20px; }
  label { display:block; font-weight:600; font-size:13px; margin-bottom:6px; }
  input { width:100%; padding:10px 12px; border:1px solid #d3d8e3; border-radius:9px; font:inherit; }
  input:focus { outline:none; border-color:#5b3fd6; box-shadow:0 0 0 4px rgba(91,63,214,.2); }
  button { width:100%; margin-top:16px; padding:10px; border:0; border-radius:9px; background:#5b3fd6; color:#fff;
           font:inherit; font-weight:600; cursor:pointer; }
  button:hover { background:#4a2fc0; }
  .error { color:#b42318; background:#fef0ee; border-radius:9px; padding:9px 12px; margin-bottom:14px; }
</style></head>
<body>
<form method="post" action="/login">
  <div class="logo"><svg viewBox="0 0 32 32" width="22" height="22" fill="none" stroke="#fff" stroke-linecap="round"><path d="M5 21Q16 4 27 21" stroke-width="2.4"/><path d="M3.5 21h25" stroke-width="3"/><path d="M11 21v-6M16 21v-8M21 21v-6M9 25h14" stroke-width="1.8"/></svg></div>
  <h1>Bima Bridge</h1>
  <p>BimaKavach ABM prospecting. Sign in to continue.</p>
  {error}
  <label for="email">Email</label>
  <input id="email" name="email" type="email" autocomplete="username" required autofocus>
  <label for="password" style="margin-top:14px">Password</label>
  <input id="password" name="password" type="password" autocomplete="current-password" required>
  <button>Sign in</button>
</form>
</body></html>"""


def login_page(error=""):
    box = f'<div class="error">{error}</div>' if error else ""
    return LOGIN_PAGE.replace("{error}", box).encode()
