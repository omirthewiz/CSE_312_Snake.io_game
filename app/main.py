# Wires FastAPI + websockets together. Shared base - don't rewrite, just plug in.
import asyncio
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
import game
import auth
import bots
from fastapi import Request

app = FastAPI()

@app.websocket("/ws")
async def ws(sock: WebSocket):
    username=auth.get_username(sock)
    if username is None:
        await sock.close(code=1008)
        return
    await sock.accept()
    if game.humans()>=game.maxplayers:
        # game is full: tell the browser, then close (it shows "try again")
        await sock.send_json({"type":"full", "max":game.maxplayers})
        await sock.close(code=1013)
        return
    pid=game.addplayer(sock, name=username)
    await sock.send_json({"type":"welcome", "id":pid})
    try:
        while True:
            msg=await sock.receive_json()
            game.handleinput(pid, msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass   # malformed message (e.g. not JSON): drop this connection
    finally:
        game.removeplayer(pid)   # always remove, so no frozen snake is left behind

@app.on_event("startup")
async def startup():
    asyncio.create_task(game.loop())
    asyncio.create_task(bots.runbots())

# home page: index.html + "Logged in as <name>" / login links (Person 2)
@app.get("/")
def home(request: Request):
    return auth.home_page(request)

# serve the client (keep this LAST so it doesn't shadow /ws)
app.mount("/", StaticFiles(directory="public", html=True), name="public")
