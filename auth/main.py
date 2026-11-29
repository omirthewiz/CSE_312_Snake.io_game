# ===== AUTH SERVER (Objective 2) - OWNER: Person 2 =====
import os
import time
import psycopg2
from fastapi import FastAPI, Request
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

app = FastAPI()

# Make an RS256 key pair ONCE and keep it. Private key stays here (/keys);
# the public key is copied to the shared /pub volume so the app can verify tokens.
if not os.path.exists("/keys/private.pem"):
    os.makedirs("/keys", exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())
    pub = key.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)
    open("/keys/private.pem", "wb").write(priv)
    open("/keys/public.pem", "wb").write(pub)

os.makedirs("/pub", exist_ok=True)
open("/pub/public.pem", "wb").write(open("/keys/public.pem", "rb").read())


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
