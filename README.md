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


## Objective 4 — Game Client and AI Bots

### Game Client

The game client is implemented using HTML, CSS, and JavaScript with the HTML5 Canvas API. It connects to the game server through the `/ws` WebSocket endpoint using the existing JWT authentication system.

The server broadcasts the game state 20 times per second, and the client renders the updated state.

Implemented features:

- Real-time rendering of snake bodies, food, power-ups, and the shrinking safe zone.
- A player-following camera that allows navigation throughout the 2000 × 2000 game world.
- Mouse-based movement and Shift-based sprinting.
- A live leaderboard ranking active players by snake body length.
- Player statistics displaying score, active player count, and safe zone radius.
- Visual warnings when the player leaves the safe zone.
- A death screen displaying the cause of death and allowing players to respawn without refreshing the page.
- A neon-themed interface with glowing food, distinct snake colors, directional eyes, and recognizable power-up icons.

### Controls

| Control | Action |
|---|---|
| Mouse | Steer the snake |
| Hold Shift | Sprint |
| Play Again | Respawn after death |

### Power-ups

| Power-up | Effect |
|---|---|
| Speed | Temporarily doubles movement speed |
| Ghost | Temporarily allows passage through other snakes |
| Magnet | Attracts nearby food |

### AI Bots

The AI bots are implemented in `app/bots.py` using a rule-based decision-making algorithm with predictive collision avoidance.

Five automated players are created when the game server starts. Bots participate in the same game simulation as human players and use the existing game input handler to control their movement.

Each bot evaluates its surroundings and performs the following actions:

- **Food seeking:** Identifies nearby food within the safe zone.
- **Collision avoidance:** Detects nearby snake body segments and evaluates potential movement paths to reduce collision risk.
- **Zone avoidance:** Steers toward safer areas when approaching the shrinking zone boundary.
- **Power-up collection:** Prioritizes nearby power-ups when selecting targets.
- **Automatic respawning:** Rejoins the game after dying.

The AI evaluates candidate headings by predicting future positions and assigning penalties to dangerous paths. It selects the direction with the lowest combined movement cost, collision risk, and zone risk.

Bots operate server-side without requiring separate registered accounts or JWTs. Human player authentication remains unchanged.

### Implementation Files

| File | Responsibility |
|---|---|
| `app/public/index.html` | Game interface, leaderboard, statistics, and death screen |
| `app/public/style.css` | Interface styling and neon visual theme |
| `app/public/game.js` | WebSocket communication, canvas rendering, camera, controls, and leaderboard |
| `app/bots.py` | AI behavior, target selection, predictive steering, and respawning |
| `app/main.py` | Starts the AI bot task alongside the game simulation |

### Testing

The client and AI bots were tested locally using Docker Compose. Testing included player movement, sprinting, food collection, power-up rendering, zone damage, death and respawn, leaderboard updates, AI movement, collision avoidance, and human-bot interaction.

No additional dependencies or manual bot setup are required. The bots start automatically when the application is launched.
