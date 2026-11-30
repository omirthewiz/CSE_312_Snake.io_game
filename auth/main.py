# ===== AUTH SERVER (Objective 2) - OWNER: Person 2 =====
import hmac
import html
import os
import re
import secrets
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
import psycopg2
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

app = FastAPI()

# ---------- RS256 keys ----------
# The key pair is made ONCE and kept in the `authkeys` named volume (/keys), which
# only this container mounts, so it survives `docker compose down && up`.
# Only the PUBLIC key is written to the shared `pubkey` volume (/pub); the app
# mounts that read-only and uses it to verify tokens.
KEYS_DIR = os.environ.get("KEYS_DIR", "/keys")
PUB_DIR = os.environ.get("PUB_DIR", "/pub")
PRIVATE_KEY = None  # set on startup


def write_file(path, data, mode):
    """Write atomically (tmp file + rename) so readers never see a half-written key."""
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def load_or_create_keys():
    priv_path = os.path.join(KEYS_DIR, "private.pem")
    if not os.path.exists(priv_path):
        os.makedirs(KEYS_DIR, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        write_file(priv_path, pem, 0o600)
        print("[auth] generated new RS256 key pair", flush=True)
    with open(priv_path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)

    # Always re-derive the public key from the private key so the two can't drift apart.
    pub = key.public_key().public_bytes(serialization.Encoding.PEM,
                                        serialization.PublicFormat.SubjectPublicKeyInfo)
    os.makedirs(PUB_DIR, exist_ok=True)
    write_file(os.path.join(PUB_DIR, "public.pem"), pub, 0o644)
    return key


# ---------- database ----------
DB_PARAMS = {
    "host": os.environ.get("POSTGRES_HOST", "db"),
    "dbname": os.environ.get("POSTGRES_DB", "snake"),
    "user": os.environ.get("POSTGRES_USER", "postgres"),
    "password": os.environ.get("POSTGRES_PASSWORD", ""),
}


def db():
    """Open a new Postgres connection. Callers close it (use `with closing(db())`)."""
    return psycopg2.connect(connect_timeout=5, **DB_PARAMS)


def wait_for_db(attempts=60, delay=1.0):
    """Postgres can take a few seconds to boot, so keep retrying until it answers."""
    for i in range(1, attempts + 1):
        try:
            return db()
        except psycopg2.OperationalError as e:
            print(f"[auth] waiting for Postgres ({i}/{attempts}): {e}".strip(), flush=True)
            time.sleep(delay)
    raise RuntimeError("could not connect to Postgres")


def create_tables():
    conn = wait_for_db()
    try:
        with conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id            SERIAL PRIMARY KEY,
                    username      TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
                )""")
            # "Bob" and "bob" count as the same name, so nobody can impersonate by case.
            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower "
                        "ON users (lower(username))")
    finally:
        conn.close()


@app.on_event("startup")
def startup():
    global PRIVATE_KEY
    PRIVATE_KEY = load_or_create_keys()
    create_tables()
    print("[auth] users table ready", flush=True)


# ---------- input validation ----------
USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,20}")   # whitelist: letters, digits, underscore
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_BYTES = 72   # bcrypt only looks at the first 72 bytes; reject longer, don't truncate


def validate_registration(username, password):
    """Return an error message, or None if the username/password are acceptable."""
    if not USERNAME_RE.fullmatch(username):
        return "Username must be 3-20 characters: letters, digits, or underscore."
    if len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters."
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return f"Password must be at most {MAX_PASSWORD_BYTES} bytes."
    if "\x00" in password:
        return "Password contains an invalid character."
    return None


# ---------- JWT cookie ----------
AUTH_COOKIE = "auth_token"
TOKEN_TTL = timedelta(hours=24)
# Secure cookies only work over HTTPS, so it's opt-in; local http://localhost:8080 needs it off.
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "").lower() == "true"
LOGIN_FAILED = "Invalid username or password."   # same message whichever field was wrong
# Compared against when the user doesn't exist, so a login takes the same time either way.
DUMMY_HASH = bcrypt.hashpw(b"timing-equalizer", bcrypt.gensalt())


def issue_token(username):
    now = datetime.now(timezone.utc)
    claims = {"sub": username, "username": username, "iat": now, "exp": now + TOKEN_TTL}
    return jwt.encode(claims, PRIVATE_KEY, algorithm="RS256")


def logged_in_redirect(username):
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(AUTH_COOKIE, issue_token(username),
                    max_age=int(TOKEN_TTL.total_seconds()), path="/",
                    httponly=True, samesite="strict", secure=COOKIE_SECURE)
    return resp


# ---------- XSRF protection (double-submit cookie) ----------
# Each form carries a random token in a hidden field AND in a cookie. Another site can
# make the browser send our cookie, but it can't read it to copy into the form, so a
# forged POST never has matching values. The app's logout form uses the same cookie.
CSRF_COOKIE = "csrf_token"
CSRF_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")   # shape of secrets.token_urlsafe(32)
CSRF_FAILED = "Your form expired. Please try again."


def csrf_token_for(request):
    """Reuse the browser's current token if it has one, so open tabs keep working."""
    token = request.cookies.get(CSRF_COOKIE, "")
    return token if CSRF_TOKEN_RE.fullmatch(token) else secrets.token_urlsafe(32)


def csrf_ok(request, form_token):
    cookie = request.cookies.get(CSRF_COOKIE, "")
    return bool(cookie) and bool(form_token) and \
        hmac.compare_digest(cookie.encode("utf-8"), form_token.encode("utf-8"))


# ---------- pages ----------
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                               "form-action 'self'; frame-ancestors 'none'",
}

FORMS = {
    "register": {"title": "Create an account", "button": "Register",
                 "other": ("/login", "Already have an account? Log in"),
                 "pw_hint": f"at least {MIN_PASSWORD_LEN} characters",
                 "autocomplete": "new-password"},
    "login": {"title": "Log in", "button": "Log in",
              "other": ("/register", "New here? Create an account"),
              "pw_hint": "", "autocomplete": "current-password"},
}


def render_form(request, kind, error="", username="", status=200):
    """Render the register/login form. Every user-supplied value is HTML-escaped."""
    f = FORMS[kind]
    token = csrf_token_for(request)
    error_html = f'<p class="error">{html.escape(error)}</p>' if error else ""
    body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(f["title"])} - SlitherStorm</title>
  <style>
    /* Neon theme matching the game. Inline only: the CSP blocks external files. */
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
           padding: 24px 16px; color: #e2e8f0; font-family: "Trebuchet MS", system-ui, sans-serif;
           background: radial-gradient(ellipse at top, #17263b, #080e19 75%) fixed;
           background-color: #080e19; }}
    body::before {{ content: ""; position: fixed; inset: 0; pointer-events: none; opacity: .35;
           background-image: linear-gradient(#1c2b3e 1px, transparent 1px),
                             linear-gradient(90deg, #1c2b3e 1px, transparent 1px);
           background-size: 50px 50px; }}
    .card {{ position: relative; width: 100%; max-width: 380px; padding: 32px 30px 26px;
            background: rgba(14, 26, 43, .94); border: 1px solid #30445b; border-radius: 18px;
            box-shadow: 0 0 60px rgba(85, 255, 193, .08), 0 20px 50px rgba(0, 0, 0, .45); }}
    .brand {{ display: flex; flex-direction: column; align-items: center; gap: 6px; margin-bottom: 18px; }}
    .wordmark {{ margin: 0; color: #55ffc1; font-size: 26px; letter-spacing: 6px; text-transform: uppercase;
                text-shadow: 0 0 22px rgba(85, 255, 193, .45); }}
    h1 {{ margin: 0 0 18px; text-align: center; font-size: 18px; font-weight: normal; color: #cbd5e1; }}
    label {{ display: block; margin-top: 14px; font-size: 13px; letter-spacing: 1px;
            text-transform: uppercase; color: #94a3b8; }}
    input {{ display: block; width: 100%; margin-top: 6px; padding: 11px 13px; font: inherit; font-size: 15px;
            color: #f1f5f9; background: #0a1422; border: 1px solid #30445b; border-radius: 10px;
            outline: none; transition: border-color .15s, box-shadow .15s; }}
    input:focus {{ border-color: #55ffc1; box-shadow: 0 0 0 3px rgba(85, 255, 193, .18); }}
    small {{ display: block; margin-top: 6px; font-size: 12px; color: #64748b; }}
    button {{ width: 100%; margin-top: 22px; padding: 12px; font: inherit; font-size: 16px; font-weight: bold;
             letter-spacing: 1px; color: #08121a; background: #55ffc1; border: none; border-radius: 10px;
             cursor: pointer; box-shadow: 0 0 22px rgba(85, 255, 193, .3); }}
    button:hover {{ background: #a7f3d0; }}
    .error {{ margin: 0 0 6px; padding: 10px 12px; border-radius: 10px; font-size: 14px; color: #fecaca;
             background: rgba(127, 29, 29, .35); border: 1px solid #7f1d1d; }}
    .links {{ margin: 20px 0 0; text-align: center; font-size: 14px; color: #64748b; }}
    a {{ color: #55ffc1; text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
  </style>
</head>
<body>
  <main class="card">
    <div class="brand">
      <svg width="120" height="44" viewBox="0 0 120 44" aria-hidden="true">
        <path d="M8 30 C 24 6, 40 6, 52 22 S 80 40, 96 18" fill="none" stroke="#1eae83"
              stroke-width="12" stroke-linecap="round"/>
        <path d="M8 30 C 24 6, 40 6, 52 22 S 80 40, 96 18" fill="none" stroke="#55ffc1"
              stroke-width="7" stroke-linecap="round"/>
        <circle cx="99" cy="16" r="9" fill="#55ffc1"/>
        <circle cx="102" cy="13" r="2.6" fill="#fff"/><circle cx="103" cy="13" r="1.3" fill="#08121a"/>
        <circle cx="12" cy="10" r="3" fill="#fbbf24"/><circle cx="66" cy="8" r="3" fill="#fb7185"/>
        <circle cx="112" cy="36" r="3" fill="#38bdf8"/>
      </svg>
      <p class="wordmark">SlitherStorm</p>
    </div>
    <h1>{html.escape(f["title"])}</h1>
    {error_html}
    <form method="post" action="/{kind}">
      <input type="hidden" name="csrf_token" value="{html.escape(token)}">
      <label>Username
        <input name="username" value="{html.escape(username)}" required
               minlength="3" maxlength="20" pattern="[A-Za-z0-9_]+" autocomplete="username">
      </label>
      <small>3-20 letters, digits, or underscores</small>
      <label>Password
        <input name="password" type="password" required autocomplete="{f["autocomplete"]}">
      </label>
      <small>{html.escape(f["pw_hint"])}</small>
      <button type="submit">{html.escape(f["button"])}</button>
    </form>
    <p class="links"><a href="{f["other"][0]}">{html.escape(f["other"][1])}</a> &middot; <a href="/">Home</a></p>
  </main>
</body>
</html>"""
    resp = HTMLResponse(body, status_code=status, headers=SECURITY_HEADERS)
    resp.set_cookie(CSRF_COOKIE, token, path="/", httponly=True, samesite="strict",
                    secure=COOKIE_SECURE)
    return resp


# ---------- routes ----------
@app.get("/register")
def register_page(request: Request):
    return render_form(request, "register")


@app.post("/register")
def register(request: Request, username: str = Form(""), password: str = Form(""),
             csrf_token: str = Form("")):
    if not csrf_ok(request, csrf_token):
        return render_form(request, "register", CSRF_FAILED, username, 403)
    error = validate_registration(username, password)
    if error:
        return render_form(request, "register", error, username, 400)

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
    with closing(db()) as conn, conn, conn.cursor() as cur:
        # Parameterized query; ON CONFLICT catches duplicates on either unique index.
        cur.execute("INSERT INTO users (username, password_hash) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING RETURNING id",
                    (username, password_hash))
        created = cur.fetchone() is not None
    if not created:
        return render_form(request, "register", "That username is already taken.", username, 409)
    return logged_in_redirect(username)   # registering also logs you in


@app.get("/login")
def login_page(request: Request):
    return render_form(request, "login")


@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""),
          csrf_token: str = Form("")):
    if not csrf_ok(request, csrf_token):
        return render_form(request, "login", CSRF_FAILED, username, 403)
    row = None
    pw = password.encode("utf-8")
    # Bad-shaped input can't match a real account, but still goes through bcrypt below.
    well_formed = USERNAME_RE.fullmatch(username) and 0 < len(pw) <= MAX_PASSWORD_BYTES \
        and b"\x00" not in pw
    if well_formed:
        with closing(db()) as conn, conn.cursor() as cur:
            cur.execute("SELECT username, password_hash FROM users "
                        "WHERE lower(username) = lower(%s)", (username,))
            row = cur.fetchone()

    if row is None:
        bcrypt.checkpw(b"wrong-password", DUMMY_HASH)
        return render_form(request, "login", LOGIN_FAILED, username, 401)
    stored_name, password_hash = row
    if not bcrypt.checkpw(pw, password_hash.encode("ascii")):
        return render_form(request, "login", LOGIN_FAILED, username, 401)
    return logged_in_redirect(stored_name)   # use the name as stored, not as typed


@app.post("/logout")   # POST only: a GET logout could be triggered by any <img> tag
def logout(request: Request, csrf_token: str = Form("")):
    if not csrf_ok(request, csrf_token):
        return HTMLResponse('<p>Request could not be verified. <a href="/">Back to home</a></p>',
                            status_code=403, headers=SECURITY_HEADERS)
    resp = RedirectResponse("/", status_code=303)
    # Same name/path/flags as when it was set, otherwise the browser keeps the old cookie.
    resp.delete_cookie(AUTH_COOKIE, path="/", httponly=True, samesite="strict",
                       secure=COOKIE_SECURE)
    return resp
