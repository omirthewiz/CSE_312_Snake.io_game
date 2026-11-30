"""Smoke tests for app/game.py (the game server, Obj 3).

Pure stdlib - no database, no network. Calls the game functions
directly and checks the simulation behaves.

Run locally:
    python tests/test_game.py
Or inside the app image:
    docker compose run --rm --no-deps -v ./tests:/tests -e APP_DIR=/app app python /tests/test_game.py
"""
import os, sys, math

sys.path.insert(0, os.environ.get("APP_DIR")
                or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import game

fails=0
def check(desc, ok):
    global fails
    fails+=not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {desc}")

class FakeSock:
    pass

# 1) a new player is a living 1-segment snake
pid=game.addplayer(FakeSock(), name="tester")
p=game.players[pid]
check("addplayer makes a living 1-segment snake",
      p["alive"] and len(p["body"])==1 and p["name"]=="tester")

# 2) a tick moves the head forward (dir 0 = +x)
x0=p["body"][0]["x"]
game.tick()
check("tick moves the snake forward", game.players[pid]["body"][0]["x"]>x0)

# 3) eating food grows the snake
p=game.players[pid]
p["grow"]=0
h=p["body"][0]
game.food.clear()
game.food.append({"x":h["x"], "y":h["y"]})   # pellet right on the head
before=len(p["body"])
game.tick()
check("eating food makes the snake longer", len(p["body"])>before)

# 4) bad input is ignored, good input is kept, unknown id can't crash
p["targetdir"]=0.5
game.handleinput(pid, {"type":"input", "dir":float("nan")})
check("NaN direction is ignored", p["targetdir"]==0.5)
game.handleinput(pid, {"type":"input", "dir":"left"})
check("non-number direction is ignored", p["targetdir"]==0.5)
game.handleinput(pid, {"type":"input", "dir":1.0})
check("valid direction is accepted", abs(p["targetdir"]-1.0)<1e-9)
game.handleinput(999999, {"type":"input", "dir":1.0})   # no such player
check("unknown player id does not crash", True)

print(f"\n{'all passed' if not fails else str(fails)+' FAILED'}")
sys.exit(1 if fails else 0)