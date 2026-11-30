# Notes for AI assistants

CSE 312 team project (snake.io). Graded by: fresh clone → `docker compose up` →
http://localhost:8080, with NO .env file. Graded per person by commit authorship.

## Rules
- Only edit files the user owns. Ask before touching another objective's files:
  - Obj 1 (deployment): docker-compose*.yml, nginx/, .env.example, .gitignore, README (except Obj 4 section)
  - Obj 2 (auth): auth/
  - Obj 3/4 (game): app/
- Never commit .env, *.pem, *.key, or certificates.
- Never add `ports:` to the db service (exposes the DB = security fail on all objectives).
- Don't change nginx routing: /register, /login, /logout → auth:3001; /ws → app:3000 (websocket); everything else → app:3000.
  nginx resolves app/auth at request time (resolver 127.0.0.11 + `$app_server`/`$auth_server`); keep it that way.
- Keep it working without TLS locally (COOKIE_SECURE=false) and with TLS in prod.
- No AI attribution (Co-Authored-By etc.) in commits.

## Architecture
- auth: FastAPI, bcrypt, issues RS256 JWT in HttpOnly cookie `auth_token`. Private key in volume
  `authkeys` (/keys), public key written to volume `pubkey` (/pub).
- app: FastAPI + WebSockets, verifies JWT with /pub/public.pem only (no DB/auth calls), alg pinned, exp enforced.
  - game.py: 20 ticks/s on a fixed schedule. Each player is sent only what's near their view (`snapshot()`:
    body stretches as `r: [[startIndex, [x,y,...]], ...]`, `s` = segment step, plus every snake's `head`/`len`).
    Every update has a tick number `t`. Validate all client input in `handleinput()`.
  - game.js: decodes that format, keeps a jitter buffer (draws slightly behind the server), render loop must never
    be able to stop (it schedules the next frame first and catches errors). Set user text with textContent only.
  - Perks: speed, ghost, magnet, frenzy, scout, radar (+ storm-suit loot). Freeze and shield were removed on purpose.
- db: Postgres 16, no published ports.
- Production: docker-compose.prod.yml + nginx/prod.conf.template (HTTPS, live at https://slitherstorm.xyz).
  The server is deployed manually by Person 1. Don't edit the prod files to fix local issues.

## Before pushing
`docker compose down -v && docker compose up --build`, then test register → "Logged in as" →
`docker compose restart` → still logged in.
