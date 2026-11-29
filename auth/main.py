# ===== AUTH SERVER (Objective 2) - OWNER: Person 2 =====
import html
import os
import re
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
import psycopg2
from fastapi import FastAPI, Form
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


def error_page(message, status):
    return HTMLResponse(f"<p>{html.escape(message)}</p>", status_code=status)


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


# ---------- routes ----------
@app.post("/register")
def register(username: str = Form(""), password: str = Form("")):
    error = validate_registration(username, password)
    if error:
        return error_page(error, 400)

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
    with closing(db()) as conn, conn, conn.cursor() as cur:
        # Parameterized query; ON CONFLICT catches duplicates on either unique index.
        cur.execute("INSERT INTO users (username, password_hash) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING RETURNING id",
                    (username, password_hash))
        created = cur.fetchone() is not None
    if not created:
        return error_page("That username is already taken.", 409)
    return logged_in_redirect(username)   # registering also logs you in


@app.post("/login")
def login(username: str = Form(""), password: str = Form("")):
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
        return error_page(LOGIN_FAILED, 401)
    stored_name, password_hash = row
    if not bcrypt.checkpw(pw, password_hash.encode("ascii")):
        return error_page(LOGIN_FAILED, 401)
    return logged_in_redirect(stored_name)   # use the name as stored, not as typed

@app.post("/logout")   # POST only: a GET logout could be triggered by any <img> tag
def logout():
    resp = RedirectResponse("/", status_code=303)
    # Same name/path/flags as when it was set, otherwise the browser keeps the old cookie.
    resp.delete_cookie(AUTH_COOKIE, path="/", httponly=True, samesite="strict",
                       secure=COOKIE_SECURE)
    return resp
