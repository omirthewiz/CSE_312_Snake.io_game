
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

const deathScreen = document.getElementById("death-screen");
const deathReason = document.getElementById("death-reason");
const respawnBtn = document.getElementById("respawn-btn");
const zoneWarning = document.getElementById("zone-warning");
const leaderboardList = document.getElementById("leaderboard-list");
const playerScore = document.getElementById("player-score");
const playerCount = document.getElementById("player-count");
const zoneRadius = document.getElementById("zone-radius");

ws.onopen = () => {
    status.textContent = "Connected";
};

ws.onmessage = (event) => {
    const message = JSON.parse(event.data);

    if (message.type === "welcome") {
        playerId = message.id;
    }

    if (message.type === "state") {
        draw(message);
        updateLeaderboard(message);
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

// Send movement input every animation frame
function sendInput() {
    if (ws.readyState === WebSocket.OPEN
        && playerAlive
        && hasMouseInput) {

        const dir = Math.atan2(
            mouseY - canvas.height / 2,
            mouseX - canvas.width / 2
        );

        ws.send(JSON.stringify({
            type: "input",
            dir: dir,
            sprint: sprint
        }));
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

function draw(state) {
    const player = state.snakes.find(
        snake => snake.id === playerId
    );
    
    // Update player status
    if (player) {
        playerAlive = player.alive;
        deathScreen.hidden = player.alive;

        if (!player.alive) {
            if (player.reason === "crash") {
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

    // Follow the player's head
    if (player && player.alive && player.body.length > 0) {
        const head = player.body[0];

        cameraX = head.x - canvas.width / 2;
        cameraY = head.y - canvas.height / 2;
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    ctx.save();
    ctx.translate(-cameraX, -cameraY);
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
    for (const food of state.food) {
        circle(food.x, food.y, 4, "#facc15");
    }

    // Draw power-ups
    const powerupColors = {
        speed: "#f97316",
        ghost: "#a855f7",
        magnet: "#38bdf8"
    };

    for (const powerup of state.powerups) {
        circle(
            powerup.x,
            powerup.y,
            10,
            powerupColors[powerup.kind] || "#ffffff"
        );
    }

    // Draw snakes
    for (const snake of state.snakes) {
        if (!snake.alive || snake.body.length === 0) {
            continue;
        }

        const color = snake.id === playerId
            ? "#4ade80"
            : "#60a5fa";

        for (const segment of snake.body) {
            circle(segment.x, segment.y, snake.size, color);
        }

        // Draw the player's username
        const head = snake.body[0];

        ctx.fillStyle = "#ffffff";
        ctx.font = "12px Arial";
        ctx.textAlign = "center";

        ctx.fillText(
            snake.name,
            head.x,
            head.y - snake.size - 10
        );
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