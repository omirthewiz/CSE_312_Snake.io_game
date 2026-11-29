# ===== AUTH SERVER (Objective 2) - OWNER: Person 2 =====
import os
import time
import psycopg2
from fastapi import FastAPI, Request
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


# TODO Person 2:
#   /register -> hash password (bcrypt), save user in Postgres
#   /login    -> check password, sign a JWT (RS256, include exp), set it as a cookie
#   /logout   -> clear the cookie
@app.post("/register")
async def register(req: Request):
    return "TODO: register"

@app.post("/login")
async def login(req: Request):
    return "TODO: login"

@app.get("/logout")
async def logout():
    return "TODO: logout"
