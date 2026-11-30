# CSE_312_Snake.io_game

**SlitherStorm** is our CSE 312 team project: a multiplayer snake game with power-ups scattered around the map, a "storm" that shrinks the play area over time, and AI enemies.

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
| `nginx` | Reverse proxy. Sends `/register`, `/login`, `/logout` to `auth`, upgrades `/ws` to a WebSocket on `app`, and sends everything else to `app`. Looks up the containers through Docker's DNS at request time, so rebuilt containers never cause 502s. Adds `X-Content-Type-Options: nosniff` to every response and hides its version. |
| `auth` | Auth server (FastAPI). Registers users (bcrypt), logs them in, and issues RS256-signed JWTs in an HttpOnly cookie. Only this container can read the private key. |
| `app` | Game server (FastAPI + WebSockets). Verifies JWTs using only the public key, with no database lookup or call to `auth`. |
| `db` | Postgres 16. No ports are published, so it is only reachable from the other containers. |

Named volumes keep data across `docker compose down && up`: `dbdata` (users), `authkeys` (private key, mounted only by `auth`), and `pubkey` (public key, mounted read-only by `app`).

## Gameplay

| Control | Action |
|---|---|
| Mouse | Steer |
| Hold Shift | Sprint (costs length) |
| Esc / ⚙ | Settings: show/hide kill feed, leaderboard and names, glow effects, fullscreen, log out, and a how-to-play list |

- **The storm:** the safe zone shrinks over a ~7-minute round, then resets to full size. It starts at radius 2700 and ends at 900 with one player; for every 4 extra human players it grows by 300 (end circle by 100), up to 5400 / 1800, smoothly even mid-round, with a banner announcing it. Leaving the zone costs 30% of your length, then 12% every second you stay outside.
- **Storm loot:** rare gold pickups that spawn just outside the zone (risk vs. reward). 💎 gives +50 length, loot perks last longer and each gives +10 length, and ☂️ Storm Suit (loot only) blocks zone damage for 5 s.
- **Kills and bounty:** if a snake crashes into your body, you get the kill (kill feed, ⚔ count on the leaderboard and a hitmarker). The longest snake wears a 👑; eliminating it gives +20 length and double food.
- **Spawning:** you spawn at the spot farthest from other snakes with 2 s of protection.
- **Very long snakes** (over 500) slowly lose length (length/400 per second), so no snake grows forever.
- **Up to 35 human players** per game (bots don't count); anyone beyond that sees "Game is full" with a retry button.

| Perk | Effect (normal / storm loot) |
|---|---|
| ⚡ Speed | Move twice as fast (10 s / 25 s) |
| 👻 Ghost | Pass through other snakes (4 s / 8 s). Others see you very faint; you see yourself flickering |
| 🧲 Magnet | Pull nearby food toward you (10 s / 25 s) |
| 🍔 Frenzy | Food is worth double (10 s / 20 s) |
| 🔭 Scout | Zoom out to see more of the map (15 s / 25 s) |
| 📡 Radar | Arrows at the screen edge point to off-screen players and loot (15 s / 25 s) |

## Networking & performance

- **The game runs 20 ticks per second** at an exact rate. Updates are sent 20 times per second; under heavy load (big crowd + long snakes) the server measures its own cost and drops to 10 or ~7 updates per second so it never falls behind.
- **Each player only receives what is near them:** the parts of snakes and the food inside their view, plus every snake's name, length and head for the leaderboard and radar. Long bodies are checked in 16-segment chunks, positions are sent as compact number lists, and thick snakes send every 2nd/3rd segment. With 1300-1800-long snakes this cut updates from ~100 KB to ~11 KB.
- **Cheap to build:** body chunks and food go into a grid of squares each tick, so each player's update only looks at the squares around their view; each body chunk is encoded once per tick and shared by everyone who can see it. WebSocket compression is off because compressing every update cost more CPU than the bandwidth it saved.
- **Smooth over Wi-Fi:** the browser keeps recent updates and draws slightly in the past (adaptive: ~50 ms on a clean connection, more when updates arrive late), so late packets don't make the screen stall and jump.
- **Robustness:** player input is validated (bad messages can't freeze the server), the drawing loop can't be stopped by an error, and the page reconnects by itself if updates stop (e.g. after a redeploy).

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

Certificate renewal (certificates last 90 days) is automatic: Certbot's timer renews through the webroot that nginx already serves, then reloads nginx. This was set up once with:

```bash
sudo certbot reconfigure --cert-name your-domain --webroot -w /var/www/certbot \
  --deploy-hook "docker compose -f /path/to/repo/docker-compose.yml -f /path/to/repo/docker-compose.prod.yml exec -T nginx nginx -s reload"
sudo certbot renew --dry-run   # check that renewal works
```


## Objective 4 — Game Client and AI Bots

### Game Client

The game client is implemented using HTML, CSS, and JavaScript with the HTML5 Canvas API. It connects to the game server through the `/ws` WebSocket endpoint using the existing JWT authentication system.

The server broadcasts the game state 20 times per second, and the client renders the updated state.

Implemented features:

- Real-time rendering of snake bodies, food, power-ups, and the shrinking safe zone.
- A player-following camera that allows navigation throughout the 4800 × 4800 game world.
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

See the perk table in the [Gameplay](#gameplay) section above (speed, ghost, magnet, frenzy, scout, radar and storm loot).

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
