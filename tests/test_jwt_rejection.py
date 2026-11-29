"""Check that app/auth.py rejects every kind of bad token.

Uses a throwaway key pair in a temp dir, so it never touches the real keys.

Run inside the app image (it already has pyjwt + cryptography):
    docker compose run --rm --no-deps -v ./tests:/tests -e APP_DIR=/app app python /tests/test_jwt_rejection.py
Or locally (pip install "pyjwt[crypto]"):
    python tests/test_jwt_rejection.py
"""
import base64
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def make_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def hand_made(header, claims, sign=None):
    """Build a JWT by hand, the way an attacker would (pyjwt refuses to make some of these)."""
    signing_input = b64(json.dumps(header).encode()) + "." + b64(json.dumps(claims).encode())
    sig = sign(signing_input.encode()) if sign else b""
    return signing_input + "." + b64(sig)


# --- set up a temp public key and point app/auth.py at it ---
real_key, attacker_key = make_key(), make_key()
pub_pem = real_key.public_key().public_bytes(serialization.Encoding.PEM,
                                             serialization.PublicFormat.SubjectPublicKeyInfo)
tmp = tempfile.mkdtemp()
with open(os.path.join(tmp, "public.pem"), "wb") as f:
    f.write(pub_pem)
os.environ["AUTH_PUBLIC_KEY_PATH"] = os.path.join(tmp, "public.pem")
sys.path.insert(0, os.environ.get("APP_DIR")
                or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import auth  # noqa: E402  (must come after AUTH_PUBLIC_KEY_PATH is set)

now = int(time.time())
good = {"sub": "alice", "username": "alice", "iat": now, "exp": now + 3600}
without = lambda k: {c: v for c, v in good.items() if c != k}  # noqa: E731
valid = jwt.encode(good, real_key, algorithm="RS256")
h, p, s = valid.split(".")
evil_payload = b64(json.dumps({**good, "sub": "admin", "username": "admin"}).encode())

cases = [
    # (description, token, expected result)
    ("valid RS256 token", valid, "alice"),
    ("forged signature (signed by a different RSA key)",
     jwt.encode(good, attacker_key, algorithm="RS256"), None),
    ("tampered payload (sub changed, original signature)", f"{h}.{evil_payload}.{s}", None),
    ("signature stripped", f"{h}.{p}.", None),
    ("alg=none", hand_made({"alg": "none", "typ": "JWT"}, good), None),
    ("alg=None (case variant)", hand_made({"alg": "None", "typ": "JWT"}, good), None),
    ("HS256 using the public key PEM as the HMAC secret",
     hand_made({"alg": "HS256", "typ": "JWT"}, good,
               lambda m: hmac.new(pub_pem, m, hashlib.sha256).digest()), None),
    ("HS256 using the public key PEM (stripped) as the secret",
     hand_made({"alg": "HS256", "typ": "JWT"}, good,
               lambda m: hmac.new(pub_pem.strip(), m, hashlib.sha256).digest()), None),
    ("RS512 with the real key (only RS256 is allowed)",
     jwt.encode(good, real_key, algorithm="RS512"), None),
    ("missing exp", jwt.encode(without("exp"), real_key, algorithm="RS256"), None),
    ("expired (exp 1 minute ago)",
     jwt.encode({**good, "iat": now - 7200, "exp": now - 60}, real_key, algorithm="RS256"), None),
    ("missing iat", jwt.encode(without("iat"), real_key, algorithm="RS256"), None),
    ("missing sub", jwt.encode(without("sub"), real_key, algorithm="RS256"), None),
    ("sub with HTML in it",
     jwt.encode({**good, "sub": "<script>"}, real_key, algorithm="RS256"), None),
    ("garbage string", "not.a.jwt", None),
    ("empty string", "", None),
    ("None", None, None),
]

failures = 0
for desc, token, expected in cases:
    got = auth.verify_token(token)
    ok = got == expected
    failures += not ok
    want = "accepted as " + expected if expected else "rejected"
    print(f"[{'PASS' if ok else 'FAIL'}] {desc}: expected {want}, got {got!r}")

print(f"\n{len(cases) - failures}/{len(cases)} passed")
sys.exit(1 if failures else 0)
