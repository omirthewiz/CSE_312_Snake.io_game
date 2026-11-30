# CSE_312_Snake.io_game

CSE 312 team project: a multiplayer Snake.io game with power-ups scattered around the map, a "storm" that shrinks the play area over time, and AI enemies.

**Live app:** https://slitherstorm.xyz

## Running locally (how graders run it)

```bash
git clone https://github.com/omirthewiz/CSE_312_Snake.io_game.git
cd CSE_312_Snake.io_game
docker compose up --build
```

Then open http://localhost:8080/. No extra setup is needed. nginx runs inside docker compose as the reverse proxy, and a dev-only database password is used if no `.env` file exists. To use your own password, copy `.env.example` to `.env` and edit it.

## Architecture

| Container | Role |
|-----------|------|
| `nginx` | Reverse proxy. Sends `/register`, `/login`, `/logout` to `auth`, upgrades `/ws` to a WebSocket on `app`, and sends everything else to `app`. |
| `auth` | Auth server (FastAPI). Registers users (bcrypt), logs them in, and issues RS256-signed JWTs in an HttpOnly cookie. Only this container can read the private key. |
| `app` | Game server (FastAPI + WebSockets). Verifies JWTs using only the public key, with no database lookup or call to `auth`. |
| `db` | Postgres 16. No ports are published, so it is only reachable from the other containers. |

Named volumes keep data across `docker compose down && up`: `dbdata` (users), `authkeys` (private key, mounted only by `auth`), and `pubkey` (public key, mounted read-only by `app`).

## Deploying (production with HTTPS)

Production uses the same images plus `docker-compose.prod.yml`, which:

- serves on ports 80 and 443, with port 80 redirecting to the same path on https,
- uses `nginx/prod.conf.template` (TLS + WSS),
- mounts the Let's Encrypt certificate from the server's `/etc/letsencrypt` (it is never committed to this repo),
- turns on `Secure` cookies (`COOKIE_SECURE=true`).

These steps were run on an Ubuntu VM with Docker Compose v2.24 or newer, after pointing the domain's DNS A record at the VM's IP.

```bash
# 1. Install Docker and Certbot
curl -fsSL https://get.docker.com | sh
sudo apt install -y certbot

# 2. Get the code and create the production .env
git clone https://github.com/omirthewiz/CSE_312_Snake.io_game.git
cd CSE_312_Snake.io_game
cp .env.example .env
#    edit .env: set DOMAIN=your-domain and POSTGRES_PASSWORD=$(openssl rand -hex 24)

# 3. Get the certificate (nothing may be using port 80 during this step)
sudo certbot certonly --standalone -d your-domain

# 4. Start everything
sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

To update the live site: `git pull`, then rerun step 4.

Certificate renewal (certificates last 90 days) uses the webroot that nginx already serves:
`sudo certbot certonly --webroot -w /var/www/certbot -d your-domain`, then
`sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml exec nginx nginx -s reload`.

## Objective 4

_TODO (Person 4): explain the AI bots here._
