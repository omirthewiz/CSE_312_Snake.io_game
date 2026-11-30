# ===== AI BOTS (Objective 4) - OWNER: You (Person 4) =====
# A bot is a fake player. Each tick it looks at the game state, picks a dir,
# then calls game.handleinput(botid, {"type":"input","dir":dir}) - just like a human.
#
# Plan for each bot, each tick:
#   1. find the nearest food -> steer toward it
#   2. if another snake's body is close -> steer away
#   3. if outside / near the edge of the shrinking zone -> steer back in
#   4. if a power-up is close -> grab it
#
# import game
# def spawnbot():
#     ...  # add a fake player, run a loop that sets its dir each tick



# ===== AI BOTS - Objective 4 =====

import asyncio
import math
import game

BOT_COUNT = 5
# Bots re-plan 4 times/second. Planning every tick (0.05) blocked the game
# loop once snakes got long, which lagged the game for every player.
# Slower reactions (0.25s) and a shorter look-ahead (8 steps) also make the
# bots a bit easier to trap now that snakes turn faster.
BOT_UPDATE_INTERVAL = 0.25
LOOKAHEAD_STEPS = 8
ZONE_MARGIN = 45


class BotSocket:
    """Internal connection used by automated players."""

    async def send_text(self, message):
        pass


def distance(a, b):
    return math.hypot(
        a["x"] - b["x"],
        a["y"] - b["y"]
    )


def angle_difference(a, b):
    return (a - b + math.pi) % (2 * math.pi) - math.pi


def inside_zone(point, margin=0):
    return distance(point, game.zone) < game.zone["r"] - margin


def spawnbot(name):
    """Register a bot using the existing game server."""
    bot_id = game.addplayer(BotSocket(), name=name)
    game.players[bot_id]["bot"] = True   # bots don't count toward zone size
    return bot_id


def choose_target(player):
    """Choose nearby food or a useful power-up."""

    head = player["body"][0]

    # Return toward the center when near the boundary.
    if not inside_zone(head, ZONE_MARGIN):
        return game.zone

    targets = []

    # Food seeking
    for food in game.food:
        if inside_zone(food, 15):
            cost = distance(head, food)
            targets.append((cost, food))

    # Give nearby power-ups a higher priority.
    for powerup in game.powerups:
        if inside_zone(powerup, 15):
            d = distance(head, powerup)

            if d < 250:
                cost = d * 0.55
                targets.append((cost, powerup))

    if targets:
        return min(targets, key=lambda item: item[0])[1]

    return game.zone


# Only the closest body points matter for steering. With several long snakes
# nearby there could be hundreds within 200px, and checking every one for
# every candidate direction made a bot round take 30-60 ms (lag for everyone).
MAX_OBSTACLES = 40


def nearby_obstacles(bot_id, head):
    """Find the closest segments belonging to other snakes."""

    hx = head["x"]
    hy = head["y"]
    found = []

    for pid, other in game.players.items():
        if pid == bot_id or not other["alive"]:
            continue

        # Every 3rd segment is enough: segments are only 4-8px apart, while
        # the safety distance is 20px+, so the gaps are still covered.
        for segment in other["body"][::3]:
            dx = segment["x"] - hx
            dy = segment["y"] - hy
            d2 = dx * dx + dy * dy

            if d2 < 40000:   # within 200px
                found.append((d2, segment, other["size"]))

    found.sort(key=lambda item: item[0])

    return [(segment, size) for _, segment, size in found[:MAX_OBSTACLES]]


def evaluate_direction(player, heading, target, obstacles):
    """Predict movement and penalize dangerous routes."""

    head = player["body"][0]

    x = head["x"]
    y = head["y"]
    direction = player["dir"]

    movement_speed = game.speed

    if player["speed"] > 0:
        movement_speed *= 2

    penalty = 0

    for _ in range(LOOKAHEAD_STEPS):

        # Match the server's turning limit.
        delta = angle_difference(heading, direction)

        delta = max(-game.turn, min(game.turn, delta))

        direction += delta

        x += math.cos(direction) * movement_speed
        y += math.sin(direction) * movement_speed

        predicted = {"x": x, "y": y}

        # Avoid leaving the shrinking safe zone.
        zone_distance = distance(predicted, game.zone)

        clearance = game.zone["r"] - zone_distance

        if clearance < 0:
            penalty += 500 + abs(clearance) * 10

        elif clearance < ZONE_MARGIN:
            penalty += (ZONE_MARGIN - clearance) * 2

        # Avoid collisions with other snakes.
        if player["ghost"] <= 0:

            for segment, other_size in obstacles:

                safe_distance = (
                    player["size"] + other_size + 12
                )

                d = distance(predicted, segment)

                if d < safe_distance:
                    penalty += 1000

                elif d < safe_distance + 25:
                    penalty += (
                        safe_distance + 25 - d
                    ) * 3

    # Prefer directions that approach the target.
    target_distance = math.hypot(
        target["x"] - x,
        target["y"] - y
    )

    # Discourage unnecessary sharp turns.
    turn_penalty = abs(
        angle_difference(heading, player["dir"])
    ) * 8

    return target_distance + penalty + turn_penalty


def choose_direction(bot_id, player):
    """Evaluate candidate headings and select the safest."""

    head = player["body"][0]
    target = choose_target(player)

    desired = math.atan2(
        target["y"] - head["y"],
        target["x"] - head["x"]
    )

    obstacles = nearby_obstacles(bot_id, head)

    candidates = [desired, player["dir"]]

    # Evaluate 16 possible movement directions.
    for i in range(16):
        candidates.append(i * math.pi / 8)

    return min(
        candidates,
        key=lambda heading: evaluate_direction(
            player,
            heading,
            target,
            obstacles
        )
    )


def plan_bot(bot_id):
    """Respawn a dead bot, or pick its next direction."""

    player = game.players.get(bot_id)

    if player is None:
        return

    # Automatically respawn dead bots.
    if not player["alive"]:
        game.handleinput(
            bot_id,
            {"type": "respawn"}
        )
        return

    if not player["body"]:
        return

    direction = choose_direction(
        bot_id,
        player
    )

    # Use the same input handler as humans.
    game.handleinput(
        bot_id,
        {
            "type": "input",
            "dir": direction,
            "sprint": False
        }
    )


async def runbots(count=BOT_COUNT):
    """Spawn bots and continuously update their inputs."""

    bot_ids = []

    for i in range(count):
        bot_id = spawnbot(f"Bot {i + 1}")
        bot_ids.append(bot_id)

    print(f"[bots] Started {count} AI bots", flush=True)

    try:
        while True:

            # Plan one bot at a time with a short pause in between, so the work
            # is spread over the game's ticks instead of one spike every 0.25s.
            # Each bot is still re-planned every BOT_UPDATE_INTERVAL.
            for bot_id in bot_ids:
                plan_bot(bot_id)
                await asyncio.sleep(BOT_UPDATE_INTERVAL / len(bot_ids))

    finally:
        for bot_id in bot_ids:
            game.removeplayer(bot_id)
