
const canvas = document.getElementById("game");
const ctx = canvas.getContext("2d");
const status = document.getElementById("status");

const proto = location.protocol === "https:" ? "wss://" : "ws://";
const ws = new WebSocket(proto + location.host + "/ws");

let playerId = null;
let cameraX = 0;
let cameraY = 0;
let mouseX = canvas.width;
let mouseY = canvas.height / 2;
let sprint = false;
let playerAlive = false;
let hasMouseInput = false;

// The server sends 20 states/second. We keep the last two and draw
// in between them every animation frame, so movement looks smooth.
const TICK_MS = 1000 / 20;
let prevState = null;
let currState = null;
let currStateTime = 0;

// Input is only sent when it changes, and at most ~20 times/second.
const INPUT_INTERVAL_MS = 50;
let lastSentDir = null;
let lastSentSprint = null;
let lastSentTime = 0;

const deathScreen = document.getElementById("death-screen");
const deathReason = document.getElementById("death-reason");
const respawnBtn = document.getElementById("respawn-btn");
const zoneWarning = document.getElementById("zone-warning");
const leaderboardList = document.getElementById("leaderboard-list");
const playerScore = document.getElementById("player-score");
const playerCount = document.getElementById("player-count");
const zoneRadius = document.getElementById("zone-radius");
const killFeed = document.getElementById("kill-feed");
let lastFeedKey = "";

ws.onopen = () => {
    status.textContent = "Connected";
};

ws.onmessage = (event) => {
    const message = JSON.parse(event.data);

    if (message.type === "welcome") {
        playerId = message.id;
    }

    if (message.type === "state") {
        prevState = currState;
        currState = message;
        currStateTime = performance.now();

        // Drawing happens in render(); the HUD only needs new data
        updateStatus(message);
        updateLeaderboard(message);
        updateFeed(message);
    }
};

ws.onclose = () => {
    status.textContent = "Disconnected";
};

// Steer toward the mouse
canvas.addEventListener("mousemove", (event) => {
    const rect = canvas.getBoundingClientRect();

    mouseX = (event.clientX - rect.left)
        * canvas.width / rect.width;

    mouseY = (event.clientY - rect.top)
        * canvas.height / rect.height;

    hasMouseInput = true;
});

// Sprint controls
window.addEventListener("keydown", (event) => {
    if (event.key === "Shift") {
        sprint = true;
    }
});

window.addEventListener("keyup", (event) => {
    if (event.key === "Shift") {
        sprint = false;
    }
});

window.addEventListener("blur", () => {
    sprint = false;
});

// Send movement input only when it changed, at most ~20 times/second
function sendInput(now) {
    if (ws.readyState === WebSocket.OPEN
        && playerAlive
        && hasMouseInput
        && now - lastSentTime >= INPUT_INTERVAL_MS) {

        const dir = Math.atan2(
            mouseY - canvas.height / 2,
            mouseX - canvas.width / 2
        );

        const changed = lastSentDir === null
            || Math.abs(dir - lastSentDir) > 0.01
            || sprint !== lastSentSprint;

        if (changed) {
            ws.send(JSON.stringify({
                type: "input",
                dir: dir,
                sprint: sprint
            }));

            lastSentDir = dir;
            lastSentSprint = sprint;
            lastSentTime = now;
        }
    }

    requestAnimationFrame(sendInput);
}

requestAnimationFrame(sendInput);

// Respawn
respawnBtn.addEventListener("click", () => {
    if (ws.readyState === WebSocket.OPEN && !playerAlive) {
        ws.send(JSON.stringify({
            type: "respawn"
        }));
    }
});

// Helper function for drawing circles
function circle(x, y, radius, color) {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fill();
}

// Death screen and zone warning (runs when a new state arrives)
function updateStatus(state) {
    const player = state.snakes.find(
        snake => snake.id === playerId
    );

    // Update player status
    if (player) {
        playerAlive = player.alive;
        deathScreen.hidden = player.alive;

        if (!player.alive) {
            // The server resets direction on respawn, so resend ours after
            lastSentDir = null;

            if (player.reason === "crash" && player.killer) {
                deathReason.textContent = `You crashed into ${player.killer}!`;
            } else if (player.reason === "crash") {
                deathReason.textContent = "You crashed into another snake!";
            } else if (player.reason === "zone") {
                deathReason.textContent = "You stayed outside the safe zone!";
            } else {
                deathReason.textContent = "Your snake died.";
            }
        }
    }

    // Check whether the player is outside the safe zone
    zoneWarning.hidden = true;

    if (player && player.alive && player.body.length > 0) {
        const head = player.body[0];

        const distance = Math.hypot(
            head.x - state.zone.x,
            head.y - state.zone.y
        );

        zoneWarning.hidden = distance <= state.zone.r;
    }
}

// Blend snake positions between the previous and current server state.
// Each tick the server adds a new head and drops the tail, so segment i
// slides from where segment i was to where segment i is now.
function interpolateState(now) {
    if (!prevState) {
        return currState;
    }

    const t = Math.min((now - currStateTime) / TICK_MS, 1);

    const previous = new Map(
        prevState.snakes.map(snake => [snake.id, snake])
    );

    const snakes = currState.snakes.map(snake => {
        const old = previous.get(snake.id);

        if (!old || !old.alive || !snake.alive
            || old.body.length === 0 || snake.body.length === 0) {
            return snake;
        }

        // Respawned (or jumped): don't slide across the map
        const jump = Math.hypot(
            snake.body[0].x - old.body[0].x,
            snake.body[0].y - old.body[0].y
        );

        if (jump > 50) {
            return snake;
        }

        const body = snake.body.map((segment, i) => {
            const from = old.body[i];

            if (!from) {
                return segment;
            }

            return {
                x: from.x + (segment.x - from.x) * t,
                y: from.y + (segment.y - from.y) * t
            };
        });

        return { ...snake, body: body };
    });

    return { ...currState, snakes: snakes };
}

// Draw every animation frame instead of only when a message arrives
function render(now) {
    if (currState) {
        draw(interpolateState(now));
    }

    requestAnimationFrame(render);
}

requestAnimationFrame(render);

// True if a point (plus a margin) is inside the camera view
function onScreen(x, y, margin) {
    return x > cameraX - margin
        && x < cameraX + canvas.width + margin
        && y > cameraY - margin
        && y < cameraY + canvas.height + margin;
}

function draw(state) {
    const player = state.snakes.find(
        snake => snake.id === playerId
    );

    // Follow the player's head
    if (player && player.alive && player.body.length > 0) {
        const head = player.body[0];

        cameraX = head.x - canvas.width / 2;
        cameraY = head.y - canvas.height / 2;
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    ctx.save();
    ctx.translate(-cameraX, -cameraY);
    drawGrid();
    // Shade the area outside the safe zone
    ctx.fillStyle = "rgba(239, 68, 68, 0.15)";

    ctx.beginPath();

    ctx.rect(
        cameraX,
        cameraY,
        canvas.width,
        canvas.height
    );

    ctx.arc(
        state.zone.x,
        state.zone.y,
        state.zone.r,
        0,
        Math.PI * 2
    );

    ctx.fill("evenodd");

    // Draw the shrinking zone
    ctx.strokeStyle = "#ef4444";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(
        state.zone.x,
        state.zone.y,
        state.zone.r,
        0,
        Math.PI * 2
    );
    ctx.stroke();

    // Draw food
    const foodColors = [
        "#fbbf24",
        "#fb7185",
        "#38bdf8",
        "#c084fc",
        "#a3e635",
        "#fb923c"
    ];

    // No glow on food: shadowBlur on hundreds of dots is the most
    // expensive thing to draw, and off-screen food is skipped
    for (const food of state.food) {
        if (!onScreen(food.x, food.y, 10)) continue;

        const index = Math.abs(
            Math.floor(food.x * 7 + food.y * 13)
        ) % foodColors.length;

        const color = foodColors[index];

        circle(food.x, food.y, 4, color);
    }

    // Draw power-ups
    const powerupStyles = {
        speed: { color: "#fbbf24", icon: "⚡" },
        ghost: { color: "#c084fc", icon: "👻" },
        magnet: { color: "#38bdf8", icon: "🧲" }
    };

    for (const powerup of state.powerups) {
        const style = powerupStyles[powerup.kind];

        if (!style) continue;
        if (!onScreen(powerup.x, powerup.y, 30)) continue;

        ctx.save();

        ctx.shadowColor = style.color;
        ctx.shadowBlur = 15;

        circle(powerup.x, powerup.y, 12, "#142235");

        ctx.strokeStyle = style.color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(powerup.x, powerup.y, 12, 0, Math.PI * 2);
        ctx.stroke();

        ctx.shadowBlur = 0;
        ctx.font = "15px Arial";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";

        ctx.fillText(style.icon, powerup.x, powerup.y);

        ctx.restore();
    }

    // Draw storm loot (only spawns outside the zone): gold, pulsing
    const lootIcons = {
        feast: "💎",
        speed: "⚡",
        ghost: "👻",
        magnet: "🧲"
    };

    const pulse = 0.5 + 0.5 * Math.sin(performance.now() / 250);

    for (const item of state.loot || []) {
        if (!onScreen(item.x, item.y, 40)) continue;

        ctx.save();

        ctx.shadowColor = "#facc15";
        ctx.shadowBlur = 12 + pulse * 14;

        circle(item.x, item.y, 16, "#2a1f05");

        ctx.strokeStyle = "#facc15";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.arc(item.x, item.y, 16, 0, Math.PI * 2);
        ctx.stroke();

        ctx.shadowBlur = 0;
        ctx.globalAlpha = 0.6;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(item.x, item.y, 21 + pulse * 3, 0, Math.PI * 2);
        ctx.stroke();

        ctx.globalAlpha = 1;
        ctx.font = "17px Arial";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(lootIcons[item.kind] || "★", item.x, item.y);

        ctx.restore();
    }

    // Draw snakes
    for (const snake of state.snakes) {
        drawSnake(snake, snake.id === state.leader);
    }

    ctx.restore();
}
function updateLeaderboard(state) {
    const alivePlayers = state.snakes
        .filter(snake => snake.alive)
        .sort((a, b) => b.body.length - a.body.length);

    leaderboardList.replaceChildren();

    alivePlayers.slice(0, 10).forEach((snake, index) => {
        const row = document.createElement("div");
        row.className = "leaderboard-row";

        if (snake.id === playerId) {
            row.classList.add("current-player");
        }

        const name = document.createElement("span");
        name.textContent = `${index + 1}. ${snake.name}`;

        if (snake.id === playerId) {
            name.textContent += " (You)";
        }

        if (snake.id === state.leader) {
            name.textContent = "👑 " + name.textContent;
        }

        if (snake.kills > 0) {
            name.textContent += ` ⚔${snake.kills}`;
        }

        const score = document.createElement("span");
        score.textContent = snake.body.length;

        row.append(name, score);
        leaderboardList.appendChild(row);
    });

    const player = state.snakes.find(
        snake => snake.id === playerId
    );

    playerScore.textContent = player ? player.body.length : 0;
    playerCount.textContent = alivePlayers.length;
    zoneRadius.textContent = Math.round(state.zone.r);
}

// Kill feed. Names are typed by users, so only textContent is used
// (never innerHTML) to prevent HTML injection.
function updateFeed(state) {
    const entries = state.feed || [];
    const key = JSON.stringify(entries);

    // Only rebuild when something changed (not 20 times a second)
    if (key === lastFeedKey) {
        return;
    }

    lastFeedKey = key;

    const me = state.snakes.find(snake => snake.id === playerId);
    const myName = me ? me.name : null;

    killFeed.replaceChildren();

    for (const entry of entries) {
        const row = document.createElement("div");
        row.className = "feed-entry " + entry.kind;

        if (entry.kind === "bounty") {
            row.textContent = `👑 ${entry.killer} claimed the bounty on ${entry.victim}`;
        } else if (entry.kind === "crash") {
            row.textContent = `${entry.victim} crashed into ${entry.killer}`;
        } else {
            row.textContent = `${entry.victim} was swallowed by the storm`;
        }

        if (myName && (entry.victim === myName || entry.killer === myName)) {
            row.classList.add("me");
        }

        killFeed.appendChild(row);
    }
}

function drawGrid() {
    const spacing = 50;

    ctx.strokeStyle = "#1c2b3e";
    ctx.lineWidth = 1;
    ctx.beginPath();

    const startX = Math.floor(cameraX / spacing) * spacing;
    const startY = Math.floor(cameraY / spacing) * spacing;

    for (let x = startX; x <= cameraX + canvas.width; x += spacing) {
        ctx.moveTo(x, cameraY);
        ctx.lineTo(x, cameraY + canvas.height);
    }

    for (let y = startY; y <= cameraY + canvas.height; y += spacing) {
        ctx.moveTo(cameraX, y);
        ctx.lineTo(cameraX + canvas.width, y);
    }

    ctx.stroke();
}

function drawSnake(snake, isLeader) {
    if (!snake.alive || snake.body.length === 0) {
        return;
    }

    const palettes = [
        ["#60a5fa", "#2563eb"],
        ["#c084fc", "#9333ea"],
        ["#fb7185", "#e11d48"],
        ["#fbbf24", "#d97706"],
        ["#22d3ee", "#0891b2"]
    ];

    const colors = snake.id === playerId
        ? ["#55ffc1", "#1eae83"]
        : palettes[Math.abs(snake.id) % palettes.length];

    const radius = snake.size;

    ctx.save();

    // See-through while protected (spawn protection or ghost power-up)
    if (snake.ghost) {
        ctx.globalAlpha = 0.5;
    }

    // Draw from tail to head
    for (let i = snake.body.length - 1; i >= 0; i--) {
        const segment = snake.body[i];
        const color = colors[Math.floor(i / 4) % 2];

        circle(segment.x, segment.y, radius, color);
    }

    const head = snake.body[0];

    // Glowing head
    ctx.shadowColor = colors[0];
    ctx.shadowBlur = 12;

    circle(head.x, head.y, radius, colors[0]);

    ctx.shadowBlur = 0;

    // Determine which direction the snake is facing
    const neck = snake.body[1] || head;

    const angle = Math.atan2(
        head.y - neck.y,
        head.x - neck.x
    );

    // Draw eyes
    for (const side of [-1, 1]) {
        const eyeAngle = angle + side * 0.65;

        const eyeX = head.x
            + Math.cos(eyeAngle) * radius * 0.55;

        const eyeY = head.y
            + Math.sin(eyeAngle) * radius * 0.55;

        circle(eyeX, eyeY, radius * 0.27, "#ffffff");

        circle(
            eyeX + Math.cos(angle) * radius * 0.1,
            eyeY + Math.sin(angle) * radius * 0.1,
            radius * 0.13,
            "#08121a"
        );
    }

    // Username
    ctx.fillStyle = colors[0];
    ctx.font = "bold 12px Arial";
    ctx.textAlign = "center";
    ctx.textBaseline = "alphabetic";

    ctx.fillText(
        snake.name,
        head.x,
        head.y - radius - 12
    );

    // Bounty crown on the leader
    if (isLeader) {
        ctx.font = "20px Arial";
        ctx.fillText("👑", head.x, head.y - radius - 28);
    }

    ctx.restore();
}