# ===== GAME SERVER - OWNER: Person 3 =====
import asyncio, json, math, random

W=2000
H=2000
players = {}
nextid = 1
food = []
powerups = []
zone = {"x":W/2, "y":H/2, "r":1000}
zonemin=200
frame=0
speed=4
turn=.15

def shrinkzone():
    if zone["r"]>zonemin:
        zone["r"]-=0.1

def addplayer(sock, name=None):
    global nextid
    pid=nextid
    nextid+=1
    a=random.random()*math.pi*2
    rr=random.random()*zone["r"]*0.6
    x=zone["x"]+math.cos(a)*rr
    y=zone["y"]+math.sin(a)*rr
    players[pid]={"sock":sock, "name":name or f"p{pid}", "dir":0,
                  "body":[{"x":x,"y":y}], "grow":5, "alive":True,
                  "speed":0, "ghost":0, "magnet":0, "size":5, "targetdir":0, "sprint":False, "startlen":6}
    return pid

def removeplayer(pid):
    players.pop(pid, None)

def handleinput(pid, msg):
    if pid not in players:
        return
    p=players[pid]
    t=msg.get("type")
    if t=="input":
        p["targetdir"]=msg.get("dir", 0)
        p["sprint"]=msg.get("sprint", False)
    elif t=="respawn" and not p["alive"]:
        respawn(p)

async def loop():
    while True:
        tick()
        await broadcast()
        await asyncio.sleep(1/20)

def spawnfood():
    while len(food)<60:
        a=random.random()*math.pi*2
        rr=random.random()*zone["r"]
        food.append({"x":zone["x"]+math.cos(a)*rr, "y":zone["y"]+math.sin(a)*rr})

def spawnpowerups():
    while len(powerups)<5:
        kind=random.choice(["speed","ghost","magnet"])
        a=random.random()*math.pi*2
        rr=random.random()*zone["r"]
        powerups.append({"x":zone["x"]+math.cos(a)*rr, "y":zone["y"]+math.sin(a)*rr, "kind":kind})

def killsnake(p, reason):
    p["alive"]=False
    p["deathreason"]=reason
    for seg in p["body"][::3]:
        food.append({"x":seg["x"], "y":seg["y"]})
    p["body"]=[]

def respawn(p):
    a=random.random()*math.pi*2
    rr=random.random()*zone["r"]*0.6
    p["body"]=[{"x":zone["x"]+math.cos(a)*rr, "y":zone["y"]+math.sin(a)*rr}]
    p["dir"]=0
    p["targetdir"]=0
    p["grow"]=5
    p["size"]=5
    p["speed"]=0
    p["ghost"]=0
    p["magnet"]=0
    p["alive"]=True

def tick():
    global frame
    frame+=1
    spawnfood()
    spawnpowerups()
    shrinkzone()
    # move + eat
    for p in players.values():
        if not p["alive"]:
            continue
        if p["speed"]>0:
            p["speed"]-=1
        if p["ghost"]>0:
            p["ghost"]-=1
        if p["magnet"]>0:
            p["magnet"]-=1
        d=p["targetdir"]-p["dir"]
        while d>math.pi: d-=2*math.pi
        while d<-math.pi: d+=2*math.pi
        if d>turn: d=turn
        elif d<-turn: d=-turn
        p["dir"]+=d
        sprinting=p["sprint"] and len(p["body"])>p["startlen"]
        head=p["body"][0]
        sp=speed*2 if (sprinting or p["speed"]>0) else speed
        nx=head["x"]+math.cos(p["dir"])*sp
        ny=head["y"]+math.sin(p["dir"])*sp
        p["body"].insert(0, {"x":nx, "y":ny})
        p["size"]=min(5+len(p["body"])*0.15, 25)
        if p["magnet"]>0:
            for f in food:
                dx=nx-f["x"]
                dy=ny-f["y"]
                if dx*dx+dy*dy<10000:
                    f["x"]+=dx*0.2
                    f["y"]+=dy*0.2
        for f in food[:]:
            dx=f["x"]-nx
            dy=f["y"]-ny
            if dx*dx+dy*dy<(p["size"]+5)**2:
                food.remove(f)
                p["grow"]+=3
        for u in powerups[:]:
            dx=u["x"]-nx
            dy=u["y"]-ny
            if dx*dx+dy*dy<(p["size"]+8)**2:
                powerups.remove(u)
                p[u["kind"]]=200
        if p["grow"]>0:
            p["grow"]-=1
        else:
            p["body"].pop()
        if sprinting and frame%5==0 and len(p["body"])>1:
            p["body"].pop()
    # zone damage + death
    for p in players.values():
        if not p["alive"]:
            continue
        head=p["body"][0]
        dx=head["x"]-zone["x"]
        dy=head["y"]-zone["y"]
        if dx*dx+dy*dy>zone["r"]*zone["r"] and frame%20==0:
            if len(p["body"])>1:
                p["body"].pop()
            else:
                killsnake(p, "zone")
        if not p["alive"]:
            continue
        if p["ghost"]>0:
            continue
        for q in players.values():
            if not q["alive"] or q is p:
                continue
            for i,seg in enumerate(q["body"]):
                dx=seg["x"]-head["x"]
                dy=seg["y"]-head["y"]
                if dx*dx+dy*dy<(p["size"]+q["size"])**2:
                    killsnake(p, "crash")
                    break
            if not p["alive"]:
                break

async def broadcast():
    state = json.dumps({"type":"state", "snakes":snapshot(), "food":food,
                        "powerups":powerups, "zone":zone, "world":{"w":W,"h":H}})
    for p in list(players.values()):
        try:
            await p["sock"].send_text(state)
        except Exception:
            pass

def snapshot():
    return [{"id":pid, "name":p["name"], "body":p["body"], "size":p["size"],
             "alive":p["alive"], "reason":p.get("deathreason","")} for pid,p in players.items()]