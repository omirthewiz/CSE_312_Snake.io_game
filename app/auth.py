# ===== JWT VERIFY (used by the game) - OWNER: Person 2 writes, app uses =====
"""Verify login tokens issued by the auth server.

The auth server signs a JWT with its RS256 *private* key and puts it in the
`auth_token` cookie. This module checks that token using only the *public* key,
which the auth server shares through the read-only `pubkey` volume at /pub.
There is no database lookup and no call to the auth server.

How to use it (Person 3, WebSocket connect):

    import auth

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        username = auth.get_username(sock)      # reads the auth_token cookie
        if username is None:
            await sock.close(code=1008)         # 1008 = policy violation
            return
        await sock.accept()
        pid = game.addplayer(sock, name=username)

Only trust the username returned here. Never take a name from a client message.
"""
import os
import re
import jwt

AUTH_COOKIE = "auth_token"          # must match auth/main.py
PUBLIC_KEY_PATH = os.environ.get("AUTH_PUBLIC_KEY_PATH", "/pub/public.pem")
USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,20}")   # same whitelist the auth server enforces

_key_cache = {"mtime": None, "pem": None}


def _public_key():
    """Load the public key, reloading if the file changed. Returns None if not there yet
    (the app can start a moment before the auth server has written it)."""
    try:
        mtime = os.stat(PUBLIC_KEY_PATH).st_mtime_ns
        if mtime != _key_cache["mtime"]:
            with open(PUBLIC_KEY_PATH, "rb") as f:
                _key_cache["pem"] = f.read()
            _key_cache["mtime"] = mtime
    except OSError:
        return None
    return _key_cache["pem"]


def verify_token(token: str) -> str | None:
    """Return the username from a valid login token, or None if it isn't valid.

    A token is only accepted if ALL of these hold:
      * it is signed with RS256 by the auth server's private key
        (algorithm is pinned, so `alg: none` and HS256 tokens, including HS256
        "signed" with the public key as the secret, are rejected)
      * it has `exp`, `iat`, and `sub` claims, and it is not expired
      * `sub` is a well-formed username

    Never raises; any problem just returns None.
    """
    if not token or not isinstance(token, str):
        return None
    key = _public_key()
    if key is None:
        return None
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],               # hard-coded: never trust the token's own header
            options={"require": ["exp", "iat", "sub"],
                     "verify_signature": True, "verify_exp": True, "verify_iat": True},
        )
    except jwt.PyJWTError:
        return None
    username = claims.get("sub")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        return None
    return username


def token_from_cookies(conn) -> str | None:
    """Pull the raw JWT out of the `auth_token` cookie.

    `conn` can be a FastAPI/Starlette `Request` or a `WebSocket` (both expose
    `.cookies`; for a WebSocket these are the cookies sent with the handshake).
    """
    return conn.cookies.get(AUTH_COOKIE)


def get_username(conn) -> str | None:
    """Shortcut: verified username for this Request/WebSocket, or None if not logged in."""
    return verify_token(token_from_cookies(conn))
