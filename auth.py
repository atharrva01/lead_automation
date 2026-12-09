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
<title>Lead Desk · Sign in</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Manrope:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>
  * { box-sizing:border-box; }
  body { margin:0; min-height:100vh; display:grid; place-items:center; color:#14102b;
         font:14.5px/1.5 "Manrope", ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
         background:
           radial-gradient(800px 380px at 10% -5%, rgba(255,214,186,.6), transparent 70%),
           radial-gradient(800px 420px at 95% 0%, rgba(214,200,255,.6), transparent 70%),
           linear-gradient(180deg, #fffaf7 0%, #f6f1ff 55%, #e6dbff 100%); }
  form { width:min(400px, 92vw); background:rgba(255,255,255,.9); border:1px solid #ece7fb; border-radius:22px; padding:32px;
         box-shadow:0 18px 40px -24px rgba(58,18,184,.35); }
  .wm { font-weight:800; font-size:18px; color:#3a12b8; margin-bottom:18px; }
  .wm i { font-weight:400; }
  .wm small { margin-left:8px; font-size:12px; font-weight:600; color:#7a70a3; }
  h1 { font-family:"Instrument Serif", Georgia, serif; font-weight:400; font-size:40px; line-height:1.05; margin:0 0 6px; }
  h1 em { color:#f47b20; }
  p { color:#7a70a3; margin:0 0 22px; }
  label { display:block; font-weight:600; font-size:13px; margin-bottom:6px; }
  input { width:100%; padding:12px 14px; border:1px solid #ddd5f5; border-radius:12px; font:inherit; background:#fff; }
  input:focus { outline:none; border-color:#3a12b8; box-shadow:0 0 0 4px rgba(58,18,184,.15); }
  button { width:100%; margin-top:18px; padding:13px; border:0; border-radius:12px; color:#fff; font:inherit; font-weight:700;
           background:linear-gradient(180deg, #4a1fd6, #3a12b8); box-shadow:0 10px 22px -12px rgba(58,18,184,.75); cursor:pointer; }
  button:hover { background:linear-gradient(180deg, #3c16bf, #2b0b92); }
  .error { color:#b42318; background:#fef0ee; border-radius:10px; padding:9px 12px; margin-bottom:14px; }
</style></head>
<body>
<form method="post" action="/login">
  <div class="wm">LEAD<i>DESK</i><small>by BimaKavach</small></div>
  <h1>Welcome <em>back</em></h1>
  <p>Sign in to continue prospecting.</p>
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
