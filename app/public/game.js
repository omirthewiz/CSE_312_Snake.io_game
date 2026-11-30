
const canvas = document.getElementById("game");
const ctx = canvas.getContext("2d");
const status = document.getElementById("status");

// Full-screen canvas. Everyone sees the same amount of the world vertically
// (VIEW_HEIGHT world units), so a bigger monitor isn't an advantage.
const VIEW_HEIGHT = 900;
const SCOUT_VIEW_HEIGHT = 1500;   // Scout perk: see much more of the map
let viewHeight = VIEW_HEIGHT;
let scale = 1;
let viewW = 800;
let viewH = 600;

function updateView(targetHeight) {
    // ease toward the target so Scout zooms smoothly in and out
    viewHeight += (targetHeight - viewHeight) * 0.06;
    scale = canvas.height / viewHeight;
    viewW = canvas.width / scale;
    viewH = canvas.height / scale;
}

function resizeCanvas() {
    const dpr = window.devicePixelRatio || 1;

    canvas.width = Math.round(window.innerWidth * dpr);
    canvas.height = Math.round(window.innerHeight * dpr);

    updateView(viewHeight);
}

window.addEventListener("resize", resizeCanvas);
resizeCanvas();

// ----- Settings (Esc) -----
const settingsMenu = document.getElementById("settings");
const loginPrompt = document.getElementById("login-prompt");
const logoutForm = document.querySelector("#auth-bar form");
const loggedIn = logoutForm !== null;

const settings = { feed: true, leaderboard: true, names: true, glow: true };

try {
    Object.assign(settings, JSON.parse(localStorage.getItem("snakeSettings") || "{}"));
} catch (e) {
    // storage blocked or corrupted: keep the defaults
}

function saveSettings() {
    try {
        localStorage.setItem("snakeSettings", JSON.stringify(settings));
    } catch (e) {
        // ignore (private mode etc.)
    }
}

function applySettings() {
    document.getElementById("kill-feed").hidden = !settings.feed;
    document.getElementById("leaderboard").hidden = !settings.leaderboard;
}

for (const key of Object.keys(settings)) {
    const box = document.getElementById("opt-" + key);

    box.checked = settings[key];

    box.addEventListener("change", () => {
        settings[key] = box.checked;
        saveSettings();
        applySettings();
    });
}

applySettings();

function settingsOpen() {
    return !settingsMenu.hidden;
}

function toggleSettings(open) {
    settingsMenu.hidden = !open;
}

document.getElementById("settings-btn").addEventListener("click", () => toggleSettings(true));
document.getElementById("resume-btn").addEventListener("click", () => toggleSettings(false));

window.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && loggedIn && document.getElementById("intro").hidden) {
        toggleSettings(!settingsOpen());
    }
});

// Click outside the panel closes the menu
settingsMenu.addEventListener("click", (event) => {
    if (event.target === settingsMenu) {
        toggleSettings(false);
    }
});

document.getElementById("fullscreen-btn").addEventListener("click", () => {
    if (document.fullscreenElement) {
        document.exitFullscreen();
    } else {
        document.documentElement.requestFullscreen().catch(() => {});
    }
});

// Log out uses the server's logout form (it carries the CSRF token)
const logoutBtn = document.getElementById("logout-btn");

if (loggedIn) {
    logoutBtn.addEventListener("click", () => logoutForm.submit());
} else {
    logoutBtn.hidden = true;
    loginPrompt.hidden = false;   // not logged in: show how to join
}

const proto = location.protocol === "https:" ? "wss://" : "ws://";
// The game connection opens when the player presses Play on the intro
// screen (or right away if they chose to skip it), so their snake doesn't
// spawn while they're still reading. Until then "ws" is a stand-in that is
// always closed, so every "ws.readyState === WebSocket.OPEN" check is false.
let ws = { readyState: WebSocket.CLOSED, send() {} };

function connect() {
    ws = new WebSocket(proto + location.host + "/ws");
    ws.onopen = onSocketOpen;
    ws.onmessage = onSocketMessage;
    ws.onclose = onSocketClose;
}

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

// Jitter buffer. Over Wi-Fi some updates arrive late (on Macs, AirDrop makes
// the Wi-Fi briefly switch channels about twice a second, delaying packets by
// ~100 ms). Drawing only the newest update made the camera stall and then jump.
// Instead we keep recent updates, place them on the server's timeline using
// their tick number "t", and draw slightly in the past, just far enough
// behind to cover how late updates have recently been.
const snapshots = [];        // recent updates, oldest first
const offsetSamples = [];    // (server time - local time) for recent updates
let clockOffset = null;      // from the earliest-arriving recent update
let targetDelay = 100;       // ms behind the server we want to draw
let renderDelay = 100;       // eases toward targetDelay so time never jumps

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
const zoneTimer = document.getElementById("zone-timer");
const zoneBarFill = document.getElementById("zone-bar-fill");
const zoneStatus = document.getElementById("zone-status");
const ROUND_SECONDS = 420;   // a round lasts ~7 minutes (roundticks in game.py)
let lastZoneR = null;
const killFeed = document.getElementById("kill-feed");
let lastFeedKey = "";
const perkBar = document.getElementById("perk-bar");
const hitmarker = document.getElementById("hitmarker");
const hitmarkerText = document.getElementById("hitmarker-text");
let lastFeedId = null;

const onSocketOpen = () => {
    status.textContent = "Connected";
    sendView();
};

// The server only sends what's inside our view, so it needs our screen shape
let lastViewSent = 0;

function sendView() {
    if (ws.readyState !== WebSocket.OPEN) {
        return;
    }

    ws.send(JSON.stringify({ type: "view", aspect: window.innerWidth / window.innerHeight }));
    lastViewSent = performance.now();
}

window.addEventListener("resize", () => {
    if (performance.now() - lastViewSent > 300) {
        sendView();
    } else {
        setTimeout(sendView, 300);
    }
});

const onSocketMessage = (event) => {
    const message = JSON.parse(event.data);

    if (message.type === "welcome") {
        playerId = message.id;
    }

    if (message.type === "full") {
        gameFull = true;
        document.getElementById("full-max").textContent = message.max;
        document.getElementById("full").hidden = false;
        status.textContent = "Game is full";
    }

    if (message.type === "state") {
        lastStateTime = performance.now();
        decodeState(message);
        linkToPrevious(message, currState);
        prevState = currState;
        currState = message;
        currStateTime = performance.now();
        bufferSnapshot(message);

        // Drawing happens in render(); the HUD only needs new data
        updateStatus(message);
        updateLeaderboard(message);
        updateFeed(message);
        updatePerks(message);
        checkMyKills(message);

        for (const event of message.events || []) {
            if (event.type === "pickup") {
                spawnPickupEffect(event);
            } else if (event.type === "zone") {
                showAnnouncement(event.kind === "round"
                    ? "🌪 NEW ROUND: the storm resets!"
                    : "🌐 More players joined: the safe zone is growing");
            }
        }
    }
};

// If game updates stop (server restarted, network dropped), reload to reconnect
// instead of sitting on a frozen screen
let lastStateTime = performance.now();
let reconnecting = false;

setInterval(() => {
    if (!loggedIn || playerId === null || reconnecting) {
        return;
    }

    const stale = performance.now() - lastStateTime > 4000;

    if (ws.readyState !== WebSocket.OPEN || stale) {
        reconnecting = true;
        document.getElementById("reconnect").hidden = false;
        setTimeout(() => location.reload(), 1500);
    }
}, 1000);

let gameFull = false;

const onSocketClose = () => {
    if (gameFull) {
        return;   // the "game is full" screen is already showing
    }

    status.textContent = "Disconnected";

    // The server refuses the game connection without a valid login
    if (!loggedIn || playerId === null) {
        loginPrompt.hidden = false;
    }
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
        && !settingsOpen()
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
function circle(x, y, radius, color, c = ctx) {
    c.fillStyle = color;
    c.beginPath();
    c.arc(x, y, radius, 0, Math.PI * 2);
    c.fill();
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

    if (player && player.alive && player.head) {
        const head = player.head;

        const distance = Math.hypot(
            head.x - state.zone.x,
            head.y - state.zone.y
        );

        zoneWarning.hidden = distance <= state.zone.r;
    }
}

// The server sends only the stretches of each snake near us, as flat number
// lists, plus every snake's head and length. Turn that into {x, y} segments
// and remember each segment's index in the full body (idx).
function decodeState(state) {
    const bodies = state.bodies || {};

    for (const snake of state.snakes) {
        // body stretches near us (if any), and our own perks / death info
        snake.r = bodies[snake.id] || [];

        if (snake.id === playerId && state.me) {
            Object.assign(snake, state.me);
        }

        const step = snake.s || 1;
        const body = [];
        const idx = [];

        for (const [start, flat] of snake.r || []) {
            for (let j = 0; j < flat.length; j += 2) {
                body.push({ x: flat[j], y: flat[j + 1] });
                idx.push(start + (j / 2) * step);
            }
        }

        snake.body = body;
        snake.idx = idx;
        snake.head = snake.head ? { x: snake.head[0], y: snake.head[1] } : null;
    }

    const flat = state.food || [];
    const food = [];

    for (let i = 0; i < flat.length; i += 2) {
        food.push({ x: flat[i], y: flat[i + 1] });
    }

    state.food = food;
}

// For smooth movement: find where each segment was in the previous update.
// Each tick the server adds a new head and drops the tail, so the segment
// with index k slides from where index k was to where it is now.
function linkToPrevious(state, previousState) {
    const previous = new Map(
        ((previousState && previousState.snakes) || []).map(snake => [snake.id, snake])
    );

    for (const snake of state.snakes) {
        const old = previous.get(snake.id);
        snake.from = null;

        if (!old || !old.alive || !snake.alive || !old.head || !snake.head) {
            continue;
        }

        // Respawned (or jumped): don't slide across the map
        if (Math.hypot(snake.head.x - old.head.x, snake.head.y - old.head.y) > 50) {
            continue;
        }

        const oldByIndex = new Map();

        old.idx.forEach((k, i) => oldByIndex.set(k, old.body[i]));
        snake.from = snake.idx.map(k => oldByIndex.get(k) || null);
    }
}

function bufferSnapshot(state) {
    const sample = state.t * TICK_MS - performance.now();

    offsetSamples.push(sample);

    if (offsetSamples.length > 60) {   // last ~3 seconds
        offsetSamples.shift();
    }

    // The earliest arrival is the "on time" reference; how far the latest
    // ones lag behind it is how much buffer we need (plus a little margin)
    clockOffset = Math.max(...offsetSamples);
    const worstLateness = clockOffset - Math.min(...offsetSamples);
    targetDelay = Math.min(Math.max(worstLateness + 35, 50), 250);

    snapshots.push(state);

    if (snapshots.length > 30) {
        snapshots.shift();
    }
}

function interpolateState(now) {
    if (snapshots.length < 2 || clockOffset === null) {
        return currState;
    }

    // grow fast when updates start arriving late, shrink slowly when it calms down
    renderDelay += (targetDelay - renderDelay) * (targetDelay > renderDelay ? 0.15 : 0.01);

    // The moment on the server's timeline we draw: a little in the past
    const renderMs = now + clockOffset - renderDelay;

    // Last update at or before that moment (a) and the one after it (b)
    let i = snapshots.length - 1;

    while (i > 0 && snapshots[i].t * TICK_MS > renderMs) {
        i--;
    }

    const a = snapshots[i];
    const b = snapshots[i + 1];

    if (!b) {
        return a;   // nothing newer yet: hold the latest
    }

    const span = (b.t - a.t) * TICK_MS || TICK_MS;
    const alpha = Math.min(Math.max((renderMs - a.t * TICK_MS) / span, 0), 1);

    return blendState(b, alpha);
}

// Draw "state" at fraction t of the way from its previous update to itself
function blendState(state, t) {
    const snakes = state.snakes.map(snake => {
        if (!snake.from) {
            return snake;
        }

        const body = snake.body.map((segment, i) => {
            const from = snake.from[i];

            if (!from) {
                return segment;
            }

            return {
                x: from.x + (segment.x - from.x) * t,
                y: from.y + (segment.y - from.y) * t
            };
        });

        // the head moves smoothly too (the camera follows it)
        const head = snake.idx[0] === 0 ? body[0] : snake.head;

        return { ...snake, body: body, head: head };
    });

    return { ...state, snakes: snakes };
}

// Draw every animation frame instead of only when a message arrives
function render(now) {
    // Schedule the next frame FIRST: if anything below ever throws, the game
    // keeps drawing instead of freezing on one frame forever
    requestAnimationFrame(render);

    if (!currState) {
        return;
    }

    try {
        const me = currState.snakes.find(snake => snake.id === playerId);
        const scouting = me && me.alive && me.perks && me.perks.scout;

        updateView(scouting ? SCOUT_VIEW_HEIGHT : VIEW_HEIGHT);
        draw(interpolateState(now));
    } catch (error) {
        console.error("draw failed, skipping this frame:", error);
        effects.length = 0;   // drop effects in case one of them caused it
    }
}

requestAnimationFrame(render);

// True if a point (plus a margin) is inside the camera view
function onScreen(x, y, margin) {
    return x > cameraX - margin
        && x < cameraX + viewW + margin
        && y > cameraY - margin
        && y < cameraY + viewH + margin;
}

function draw(state) {
    const player = state.snakes.find(
        snake => snake.id === playerId
    );

    // Follow the player's head
    if (player && player.alive && player.head) {
        const head = player.head;

        cameraX = head.x - viewW / 2;
        cameraY = head.y - viewH / 2;
    }

    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    ctx.save();
    // Zoom so VIEW_HEIGHT world units fill the screen, then follow the camera
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.translate(-cameraX, -cameraY);
    drawGrid();
    // Shade the area outside the safe zone
    ctx.fillStyle = "rgba(239, 68, 68, 0.15)";

    ctx.beginPath();

    ctx.rect(
        cameraX,
        cameraY,
        viewW,
        viewH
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

    // Draw power-ups: floating icons with a soft glow (no circles)
    const now = performance.now();

    for (const powerup of state.powerups) {
        const info = perkInfo[powerup.kind];

        if (!info) continue;
        if (!onScreen(powerup.x, powerup.y, 30)) continue;

        const bob = Math.sin(now / 300 + powerup.x) * 3;

        ctx.save();
        ctx.shadowColor = info.color;
        ctx.shadowBlur = settings.glow ? 18 : 0;
        ctx.font = "22px Arial";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(info.icon, powerup.x, powerup.y + bob);
        ctx.restore();
    }

    // Draw storm loot (only spawns outside the zone): bigger, pulsing gold glow
    const pulse = 0.5 + 0.5 * Math.sin(now / 250);

    for (const item of state.loot || []) {
        if (!onScreen(item.x, item.y, 40)) continue;

        const info = perkInfo[item.kind] || { icon: "★" };
        const bob = Math.sin(now / 300 + item.x) * 4;

        ctx.save();
        ctx.shadowColor = "#facc15";
        ctx.shadowBlur = settings.glow ? 18 + pulse * 22 : 0;
        ctx.font = `${28 + pulse * 4}px Arial`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(info.icon, item.x, item.y + bob);
        ctx.restore();
    }

    // Draw snakes
    for (const snake of state.snakes) {
        if (snake.ghost) {
            drawGhost(snake, snake.id === state.leader);
        } else {
            drawSnake(snake, snake.id === state.leader);
        }
    }

    // Pickup bursts, rings and floating text (on top of everything)
    drawEffects(now);

    ctx.restore();

    drawRadar(state, player);
}
function updateLeaderboard(state) {
    const alivePlayers = state.snakes
        .filter(snake => snake.alive)
        .sort((a, b) => b.len - a.len);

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
        score.textContent = snake.len;

        row.append(name, score);
        leaderboardList.appendChild(row);
    });

    const player = state.snakes.find(
        snake => snake.id === playerId
    );

    playerScore.textContent = player ? player.len : 0;
    playerCount.textContent = alivePlayers.length;
    updateZoneHud(state.zone);
}

// Bottom-left zone readout: a countdown to the next round and a bar that
// empties as the safe zone closes in (instead of the raw radius number)
function updateZoneHud(zone) {
    const left = Math.max(0, Math.round(zone.left ?? 0));
    const minutes = Math.floor(left / 60);
    const seconds = String(left % 60).padStart(2, "0");

    zoneTimer.textContent = `${minutes}:${seconds}`;
    zoneBarFill.style.width = `${Math.min(100, (left / ROUND_SECONDS) * 100)}%`;

    const growing = lastZoneR !== null && zone.r > lastZoneR + 0.5;
    const late = left <= 60;

    zoneStatus.textContent = growing
        ? "Safe zone growing (new players)"
        : late ? "Safe zone almost closed!" : "Safe zone shrinking";
    zoneStatus.classList.toggle("late", late && !growing);
    zoneBarFill.classList.toggle("late", late);
    lastZoneR = zone.r;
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

// Every perk's icon, name and color (map icons, pickup effects, perk bar)
const perkInfo = {
    speed: { icon: "⚡", label: "Speed", color: "#fbbf24" },
    ghost: { icon: "👻", label: "Ghost", color: "#c084fc" },
    magnet: { icon: "🧲", label: "Magnet", color: "#38bdf8" },
    feast: { icon: "💎", label: "Feast", color: "#67e8f9" },
    frenzy: { icon: "🍔", label: "Frenzy", color: "#fb923c" },
    scout: { icon: "🔭", label: "Scout", color: "#a3e635" },
    radar: { icon: "📡", label: "Radar", color: "#34d399" },
    stormsuit: { icon: "☂️", label: "Storm Suit", color: "#fde047" }
};

const perkTotals = {};   // full duration of each running perk, for the progress bar

function updatePerks(state) {
    const me = state.snakes.find(snake => snake.id === playerId);
    const perks = (me && me.alive && me.perks) || {};

    for (const [kind, left] of Object.entries(perks)) {
        // New perk, or picked up again while active: restart the bar
        if (!perkTotals[kind] || left > perkTotals[kind].last) {
            perkTotals[kind] = { total: left, last: left, started: performance.now() };
        }

        perkTotals[kind].last = left;
    }

    for (const kind of Object.keys(perkTotals)) {
        if (!(kind in perks)) {
            delete perkTotals[kind];
        }
    }

    perkBar.replaceChildren();

    for (const [kind, left] of Object.entries(perks)) {
        const info = perkInfo[kind];

        if (!info) continue;

        const chip = document.createElement("div");
        chip.className = "perk-chip";
        chip.style.setProperty("--perk-color", info.color);

        // Pop in for the first 0.4s after the perk starts
        const age = performance.now() - perkTotals[kind].started;
        chip.style.transform = `scale(${1 + 0.12 * Math.max(0, 1 - age / 400)})`;

        const label = document.createElement("span");
        label.textContent = `${info.icon} ${info.label} ${(left / 20).toFixed(1)}s`;

        const fill = document.createElement("div");
        fill.className = "perk-bar-fill";
        fill.style.width = `${Math.min(1, left / perkTotals[kind].total) * 100}%`;

        chip.append(label, fill);
        perkBar.appendChild(chip);
    }
}

// Hitmarker when YOU get a kill. Feed entries have increasing ids, so only
// entries newer than the last one we saw count (no replays when joining).
function checkMyKills(state) {
    const entries = state.feed || [];
    const newest = entries.reduce((max, entry) => Math.max(max, entry.id || 0), 0);

    if (lastFeedId === null) {
        lastFeedId = newest;
        return;
    }

    const me = state.snakes.find(snake => snake.id === playerId);

    for (const entry of entries) {
        if (entry.id > lastFeedId && me && entry.killer === me.name) {
            showHitmarker(entry);
        }
    }

    lastFeedId = Math.max(lastFeedId, newest);
}

function showHitmarker(entry) {
    const bounty = entry.kind === "bounty";

    // textContent only: the victim's name is user input
    hitmarkerText.textContent = bounty
        ? `👑 BOUNTY CLAIMED · ${entry.victim} +20`
        : `ELIMINATED ${entry.victim}`;

    hitmarker.classList.toggle("bounty", bounty);
    hitmarker.hidden = false;

    // Restart the animation even if one is already playing
    hitmarker.classList.remove("show");
    void hitmarker.offsetWidth;
    hitmarker.classList.add("show");
}

// Big message under the title for zone changes (new round, zone growing)
const announce = document.getElementById("announce");

function showAnnouncement(text) {
    announce.textContent = text;
    announce.hidden = false;
    announce.classList.remove("show");
    void announce.offsetWidth;   // restart the animation
    announce.classList.add("show");
}

announce.addEventListener("animationend", () => {
    announce.hidden = true;
    announce.classList.remove("show");
});

hitmarker.addEventListener("animationend", () => {
    hitmarker.hidden = true;
    hitmarker.classList.remove("show");
});

// ----- Pickup effects (world coordinates, drawn every frame) -----
const effects = [];

function spawnPickupEffect(event) {
    const info = perkInfo[event.kind] || { icon: "★", label: event.kind, color: "#ffffff" };
    const color = event.loot ? "#facc15" : info.color;
    const born = performance.now();

    // Sparks flying out
    const count = event.loot ? 28 : 16;

    for (let i = 0; i < count; i++) {
        const angle = Math.random() * Math.PI * 2;
        const speed = 60 + Math.random() * (event.loot ? 170 : 110);

        effects.push({
            kind: "spark", x: event.x, y: event.y,
            vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed,
            born, life: 600 + Math.random() * 300,
            color: i % 3 === 0 ? "#ffffff" : color,
            size: 2 + Math.random() * 2.5
        });
    }

    // Quick shockwave and floating text
    effects.push({ kind: "ring", x: event.x, y: event.y, born, life: 450, color });

    const text = event.kind === "feast"
        ? `${info.icon} +50 LENGTH`
        : `${info.icon} ${info.label.toUpperCase()}!`;

    effects.push({
        kind: "text", x: event.x, y: event.y - 24, born, life: 1100,
        color, text: event.loot ? `LOOT ${text}` : text, big: event.loot
    });
}

function drawEffects(now) {
    for (let i = effects.length - 1; i >= 0; i--) {
        const fx = effects[i];
        const t = (now - fx.born) / fx.life;

        if (t >= 1) {
            effects.splice(i, 1);
            continue;
        }

        if (t < 0) continue;   // not started yet

        if (!onScreen(fx.x, fx.y, 200)) continue;

        ctx.save();

        if (fx.kind === "spark") {
            const seconds = (now - fx.born) / 1000;
            const drift = 1 - t * 0.5;   // slow down as they fade

            ctx.globalAlpha = 1 - t;
            circle(fx.x + fx.vx * seconds * drift, fx.y + fx.vy * seconds * drift,
                   fx.size * (1 - t * 0.5), fx.color);
        } else if (fx.kind === "ring") {
            const ease = 1 - (1 - t) * (1 - t);

            ctx.globalAlpha = (1 - t) * 0.8;
            ctx.strokeStyle = fx.color;
            ctx.lineWidth = 3;
            ctx.beginPath();
            ctx.lineWidth = fx.width || 3;
            ctx.arc(fx.x, fx.y, Math.max(0, 8 + (fx.radius || 52) * ease), 0, Math.PI * 2);
            ctx.stroke();
        } else if (fx.kind === "text") {
            ctx.globalAlpha = t < 0.7 ? 1 : (1 - t) / 0.3;
            ctx.font = `bold ${fx.big ? 22 : 17}px Arial`;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.lineWidth = 4;
            ctx.strokeStyle = "rgba(8, 18, 26, 0.85)";
            ctx.strokeText(fx.text, fx.x, fx.y - 34 * t);
            ctx.fillStyle = fx.color;
            ctx.fillText(fx.text, fx.x, fx.y - 34 * t);
        }

        ctx.restore();
    }
}

// Radar perk: arrows at the screen edge pointing to off-screen players and loot
function drawRadar(state, me) {
    if (!me || !me.alive || !me.perks || !me.perks.radar || !me.head) {
        return;
    }

    const dpr = window.devicePixelRatio || 1;
    const head = me.head;
    const cx = canvas.width / 2;
    const cy = canvas.height / 2;
    // Keep arrows inside a frame that avoids the HUD (top bar, perk bar)
    const left = 40 * dpr;
    const right = canvas.width - 40 * dpr;
    const top = 80 * dpr;
    const bottom = canvas.height - 110 * dpr;
    const targets = [];

    for (const snake of state.snakes) {
        if (snake.alive && snake.id !== playerId && snake.head) {
            targets.push({ x: snake.head.x, y: snake.head.y,
                           color: snakeColors(snake)[0], label: snake.name });
        }
    }

    for (const item of state.loot || []) {
        targets.push({ x: item.x, y: item.y, color: "#facc15",
                       label: (perkInfo[item.kind] || { icon: "★" }).icon });
    }

    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);

    const labelBoxes = [];   // labels already drawn, so clustered ones don't pile up

    for (const target of targets) {
        if (onScreen(target.x, target.y, 0)) continue;

        const distance = Math.hypot(target.x - head.x, target.y - head.y);

        if (distance > 4000) continue;

        // Point on the screen edge in the target's direction
        const angle = Math.atan2(target.y - head.y, target.x - head.x);
        const dx = Math.cos(angle);
        const dy = Math.sin(angle);
        const reachX = dx > 0 ? (right - cx) / dx : (left - cx) / Math.min(dx, -1e-6);
        const reachY = dy > 0 ? (bottom - cy) / dy : (top - cy) / Math.min(dy, -1e-6);
        const reach = Math.min(Math.abs(reachX), Math.abs(reachY));
        const px = cx + dx * reach;
        const py = cy + dy * reach;
        const size = 11 * dpr;

        ctx.save();
        ctx.translate(px, py);
        ctx.rotate(angle);
        ctx.globalAlpha = 0.9;
        ctx.fillStyle = target.color;
        ctx.shadowColor = target.color;
        ctx.shadowBlur = settings.glow ? 10 : 0;
        ctx.beginPath();
        ctx.moveTo(size, 0);
        ctx.lineTo(-size * 0.7, size * 0.75);
        ctx.lineTo(-size * 0.7, -size * 0.75);
        ctx.closePath();
        ctx.fill();
        ctx.restore();

        // Label (name or loot icon) and distance, nudged toward the center,
        // kept fully on screen, and skipped if it would overlap another label
        const text = `${target.label} ${Math.round(distance / 10)}m`;

        ctx.font = `bold ${11 * dpr}px Arial`;

        const halfW = ctx.measureText(text).width / 2 + 4 * dpr;
        const halfH = 8 * dpr;
        const lx = Math.min(Math.max(px - dx * 30 * dpr, halfW + 4 * dpr), canvas.width - halfW - 4 * dpr);
        const ly = py - dy * 22 * dpr;

        const overlaps = labelBoxes.some(box =>
            Math.abs(box.x - lx) < box.halfW + halfW && Math.abs(box.y - ly) < box.halfH + halfH);

        if (!overlaps) {
            labelBoxes.push({ x: lx, y: ly, halfW, halfH });
            ctx.fillStyle = target.color;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(text, lx, ly);
        }
    }

    ctx.restore();
}

// Each snake's two stripe colors (yours is green)
function snakeColors(snake) {
    const palettes = [
        ["#60a5fa", "#2563eb"],
        ["#c084fc", "#9333ea"],
        ["#fb7185", "#e11d48"],
        ["#fbbf24", "#d97706"],
        ["#22d3ee", "#0891b2"]
    ];

    return snake.id === playerId
        ? ["#55ffc1", "#1eae83"]
        : palettes[Math.abs(snake.id) % palettes.length];
}

function drawGrid() {
    const spacing = 50;

    ctx.strokeStyle = "#1c2b3e";
    ctx.lineWidth = 1;
    ctx.beginPath();

    const startX = Math.floor(cameraX / spacing) * spacing;
    const startY = Math.floor(cameraY / spacing) * spacing;

    for (let x = startX; x <= cameraX + viewW; x += spacing) {
        ctx.moveTo(x, cameraY);
        ctx.lineTo(x, cameraY + viewH);
    }

    for (let y = startY; y <= cameraY + viewH; y += spacing) {
        ctx.moveTo(cameraX, y);
        ctx.lineTo(cameraX + viewW, y);
    }

    ctx.stroke();
}

// Ghosts are drawn solid onto this hidden canvas, then pasted with one
// transparency value. Drawing them straight onto the screen at low opacity
// didn't work: a snake is hundreds of overlapping circles, and the overlaps
// stacked up until the snake looked almost solid.
const ghostCanvas = document.createElement("canvas");
const ghostCtx = ghostCanvas.getContext("2d");

function drawGhost(snake, isLeader) {
    if (ghostCanvas.width !== canvas.width || ghostCanvas.height !== canvas.height) {
        ghostCanvas.width = canvas.width;
        ghostCanvas.height = canvas.height;
    }

    ghostCtx.setTransform(1, 0, 0, 1, 0, 0);
    ghostCtx.clearRect(0, 0, ghostCanvas.width, ghostCanvas.height);
    ghostCtx.setTransform(scale, 0, 0, scale, 0, 0);
    ghostCtx.translate(-cameraX, -cameraY);

    drawSnake(snake, isLeader, ghostCtx);

    // Your own ghost flickers 45-75% so you can still steer; other players'
    // ghosts are a steady, very faint 18%
    const alpha = snake.id === playerId
        ? 0.45 + 0.3 * (0.5 + 0.5 * Math.sin(performance.now() / 90))
        : 0.18;

    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = alpha;
    ctx.drawImage(ghostCanvas, 0, 0);
    ctx.restore();
}

function drawSnake(snake, isLeader, c = ctx) {
    if (!snake.alive || snake.body.length === 0) {
        return;
    }

    const colors = snakeColors(snake);
    const radius = snake.size;

    c.save();

    // Draw from tail to head (stripes follow the segment's index in the full
    // body, so they don't jump when only part of the snake is sent)
    for (let i = snake.body.length - 1; i >= 0; i--) {
        const segment = snake.body[i];

        if (!onScreen(segment.x, segment.y, radius)) continue;

        const color = colors[Math.floor(snake.idx[i] / 6) % 2];

        circle(segment.x, segment.y, radius, color, c);
    }

    // Head, eyes and name only if the head itself is in what we received
    if (snake.idx[0] !== 0) {
        c.restore();
        return;
    }

    const head = snake.body[0];

    // Glowing head
    c.shadowColor = colors[0];
    c.shadowBlur = settings.glow ? 12 : 0;

    circle(head.x, head.y, radius, colors[0], c);

    c.shadowBlur = 0;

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

        circle(eyeX, eyeY, radius * 0.27, "#ffffff", c);

        circle(
            eyeX + Math.cos(angle) * radius * 0.1,
            eyeY + Math.sin(angle) * radius * 0.1,
            radius * 0.13,
            "#08121a",
            c
        );
    }

    // Username
    c.fillStyle = colors[0];
    c.font = "bold 12px Arial";
    c.textAlign = "center";
    c.textBaseline = "alphabetic";

    if (settings.names) {
        c.fillText(
            snake.name,
            head.x,
            head.y - radius - 12
        );
    }

    // Bounty crown on the leader
    if (isLeader) {
        c.font = "20px Arial";
        c.fillText("👑", head.x, head.y - radius - 28);
    }

    c.restore();
}

// ----- Intro: how to play, shown before joining -----
const intro = document.getElementById("intro");
const introSkip = document.getElementById("intro-skip");

function startGame() {
    intro.hidden = true;
    status.textContent = "connecting...";
    connect();
}

document.getElementById("play-btn").addEventListener("click", () => {
    if (introSkip.checked) {
        try {
            localStorage.setItem("snakeSkipIntro", "1");
        } catch (e) {
            // storage blocked: the intro just shows again next time
        }
    }

    startGame();
});

if (loggedIn) {
    let skip = false;

    try {
        skip = localStorage.getItem("snakeSkipIntro") === "1";
    } catch (e) {
        // storage blocked: show the intro
    }

    if (skip) {
        startGame();
    } else {
        status.textContent = "Ready to play";
        intro.hidden = false;
    }
} else {
    status.textContent = "Not logged in";
}

document.getElementById("full-retry").addEventListener("click", () => location.reload());
