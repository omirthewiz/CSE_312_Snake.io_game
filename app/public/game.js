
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

    for (const food of state.food) {
        const index = Math.abs(
            Math.floor(food.x * 7 + food.y * 13)
        ) % foodColors.length;

        const color = foodColors[index];

        ctx.save();

        ctx.shadowColor = color;
        ctx.shadowBlur = 10;

        circle(food.x, food.y, 4, color);

        ctx.restore();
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

    // Draw snakes
    for (const snake of state.snakes) {
        drawSnake(snake);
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

function drawSnake(snake) {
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

    ctx.restore();
}