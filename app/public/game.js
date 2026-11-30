
const canvas = document.getElementById("game");
const ctx = canvas.getContext("2d");
const status = document.getElementById("status");

const proto = location.protocol === "https:" ? "wss://" : "ws://";
const ws = new WebSocket(proto + location.host + "/ws");

let playerId = null;
let cameraX = 0;
let cameraY = 0;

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
    }
};

ws.onclose = () => {
    status.textContent = "Disconnected";
};

// Steer toward the mouse
canvas.addEventListener("mousemove", (event) => {
    const rect = canvas.getBoundingClientRect();

    const mouseX = (event.clientX - rect.left)
        * canvas.width / rect.width;

    const mouseY = (event.clientY - rect.top)
        * canvas.height / rect.height;

    const dir = Math.atan2(
        mouseY - canvas.height / 2,
        mouseX - canvas.width / 2
    );

    if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
            type: "input",
            dir: dir,
            sprint: false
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

    // Follow the player's head
    if (player && player.alive && player.body.length > 0) {
        const head = player.body[0];

        cameraX = head.x - canvas.width / 2;
        cameraY = head.y - canvas.height / 2;
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    ctx.save();
    ctx.translate(-cameraX, -cameraY);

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
