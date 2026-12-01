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


## Objective 4 - AI Bots with Lookahead Planning

Objective 4 — AI Bots with Lookahead Planning
Category: AI and Machine Learning (an AI algorithm that powers bots playing against users)

SlitherStorm always has five AI-controlled snakes in the arena (app/bots.py). They play in the same
game as human players and under the same rules: they chase food, grab power-ups, stay inside the shrinking
safe zone, and avoid crashing into other snakes. Humans can kill them and they can kill humans.
What we learned and built
Each bot uses receding-horizon planning (sampling-based model predictive control), a technique from
robotics and game AI that is not covered in this course. Instead of fixed rules like "turn left if
something is close", the bot simulates several possible moves into the future, scores each one with a
cost function, and picks the best. It then plans again a moment later from its new position.

Each planning step for one bot works like this:
1. Choose a goal. The nearest food inside the safe zone, or a power-up within 250 px (power-ups count
   as about twice as close, so the bot prefers them). If the bot is near the zone edge, its goal becomes
   the zone center.
2. Generate candidate headings. 18 options: straight at the goal, keep the current direction, and 16
   evenly spaced compass directions.
3. Simulate each candidate 8 steps ahead (8 game ticks, about 0.4 s). The simulation uses the server's
   real movement rules: the same speed, the same speed-perk boost, and the same turn-rate limit. So a bot
   knows it cannot U-turn instantly, just like a human player.
4. Score each predicted path with a cost function:
   - Distance to the goal at the end of the path (lower is better)
   - Collision risk: +1000 for every predicted step that touches another snake (within both snakes'
     radii + 12 px), plus a smaller penalty for passing close (within another 25 px)
   - Zone risk: +500 plus 10 per pixel for steps outside the safe zone, and a small penalty within 45 px
     of the edge
   - Turn cost: a small penalty for sharp turns, so movement looks natural
5. Act on the lowest-cost heading by calling game.handleinput(). That is the same input handler a
   human's WebSocket messages go through, so bots cannot do anything a player can't.
Making it fast enough for a live server
- Only the 40 nearest body segments within 200 px count as obstacles, and only every 3rd segment is
  sampled. Segments are 4–8 px apart and the safety distance is 20 px or more, so no gap is missed.
- Bots re-plan 4 times per second, and the five bots are staggered across the game's ticks instead
  of all planning at once, so they never cause a lag spike for human players.
- Dead bots respawn automatically. Bots don't count toward the human player cap or the zone-size
  scaling.
How it connects to Objective 3
The bots are players in the same real-time world. Everything they do reaches every human player through
the WebSocket broadcast, and humans can trap and eliminate them (or get eliminated by them). Bots don't
need accounts or JWTs, because they never open a WebSocket: they are server-side players.
Evidence that it works
- Bots visibly steer around other snakes' bodies and back into the safe zone as it shrinks.
- Bots survive and grow long (often the longest snakes on the leaderboard) without any human input.
- choose_direction() in app/bots.py scores all 18 candidates; logging evaluate_direction() for each
  one shows dangerous headings getting the +1000 collision penalty.
Implementation files
File	Responsibility
app/bots.py	Goal selection, candidate generation, forward simulation, cost function, scheduling
app/main.py	Starts the bot task alongside the game loop
app/game.py	The shared game rules (speed, turn limit, zone) that bots simulate and obey