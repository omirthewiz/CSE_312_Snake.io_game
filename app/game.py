# ===== GAME SERVER - OWNER: Person 3 =====
import asyncio, json, math, random, time, traceback

W=4800            # world size (the zone fits inside it)
H=4800
players = {}
nextid = 1
food = []
foodcount=340      # food kept on the map with 1 player...
foodperplayer=20   # ...plus this much per extra human player (max 700)
powerupcount=22    # power-ups with 1 player, +1 per extra human player (max 40)
maxfood=600        # dead snakes drop food; cap it so the list can't grow forever
powerups = []
loot = []          # storm loot: rare, stronger pickups that only spawn OUTSIDE the zone
maxloot=6
lootevery=100      # a new loot item can appear every 5s
lootlife=600       # loot disappears after 30s, so it stays near the current edge
lootfeast=50       # a feast is worth 50 length (normal food is 3)
# perk durations in ticks (20 ticks = 1s). Ghost is short because it is strong.
perktime={"speed":200, "magnet":200, "ghost":80, "frenzy":200, "scout":300, "radar":300}
lootperktime={"speed":500, "magnet":500, "ghost":160, "frenzy":400, "scout":500, "radar":500,
              "stormsuit":100}   # storm suit (loot only): no red-zone damage for 5s
perkkinds=["speed","ghost","magnet","frenzy","scout","radar"]   # power-ups on the map
lootkinds=["feast","speed","ghost","magnet","frenzy","scout","radar","stormsuit"]   # storm loot
timers=["speed","ghost","magnet","frenzy","scout","radar","stormsuit"]   # per-snake countdowns
lootbonus=10       # every loot power-up also gives +10 length
feed = []          # kill feed: recent deaths shown to everyone
feedlife=120       # each entry shows for 6s
feedmax=5
feedid=0           # every feed entry gets a unique id, so clients can spot new kills
bountybonus=20     # length gained for eliminating the leader (the crowned snake)
leaderid=None
events=[]          # one-off effects this tick (pickups), sent once then cleared
zonestart=2700      # zone radius at the start of a round with 1 player...
zoneperplayer=150   # ...+150 per extra human player (bots don't count)
zonemax=4500
roundstart=zonestart   # the start radius this round has grown to
zonegrowing=False      # true while the zone is expanding for new players (announced once)
zone = {"x":W/2, "y":H/2, "r":zonestart}
zonemin=900        # end-of-round circle with 1 player...
zoneminperplayer=50   # ...+50 per extra human player
zoneminmax=1800
roundticks=8400    # a round (start -> end circle) takes ~7 minutes at any size
frame=0
speed=4
turn=.30          # max turn per tick (radians): a U-turn takes ~0.5s
spawnprotect=40    # ticks of ghost after (re)spawning = 2s at 20/s
zonehit=.30        # crossing out of the zone costs 30% of your length...
zonedrain=.12      # ...then 12% more every second you stay outside
zonehitcd=60       # the 25% hit can happen at most once every 3s (no repeat hits on the edge)

def humans():
    return sum(1 for p in players.values() if not p.get("bot"))

def zonesize():
    # bigger zone (and end circle) when more people play
    extra=max(0, humans()-1)
    return (min(zonestart+zoneperplayer*extra, zonemax),
            min(zonemin+zoneminperplayer*extra, zoneminmax))

def shrinkzone():
    global roundstart, zonegrowing
    start, end=zonesize()
    if start>roundstart:
        # players joined mid-round: grow the zone a little each tick until it fits them
        if not zonegrowing:
            zonegrowing=True
            events.append({"type":"zone", "kind":"grow"})   # tell players why it's moving
        grow=min(start-roundstart, 2)
        roundstart+=grow
        zone["r"]+=grow
    else:
        zonegrowing=False
    if zone["r"]>end:
        zone["r"]-=max(roundstart-end, 0)/roundticks
    else:
        roundstart=start      # new round: back to full size so snakes spread out again
        zone["r"]=start
        loot.clear()          # old loot would now be inside the zone
        events.append({"type":"zone", "kind":"round"})

def spawnpoint():
    # try 15 random spots in the zone, keep the one farthest from every living snake
    best=None
    bestd=-1
    for _ in range(15):
        a=random.random()*math.pi*2
        rr=random.random()*zone["r"]*0.6
        x=zone["x"]+math.cos(a)*rr
        y=zone["y"]+math.sin(a)*rr
        d=float("inf")
        for q in players.values():
            if not q["alive"]:
                continue
            for seg in q["body"][::3]:
                dx=seg["x"]-x
                dy=seg["y"]-y
                if dx*dx+dy*dy<d:
                    d=dx*dx+dy*dy
        if d>bestd:
            best=(x,y)
            bestd=d
    return best

def addplayer(sock, name=None):
    global nextid
    pid=nextid
    nextid+=1
    x,y=spawnpoint()
    players[pid]={"sock":sock, "name":name or f"p{pid}", "dir":0,
                  "body":[{"x":x,"y":y}], "grow":5, "alive":True,
                  "speed":0, "ghost":spawnprotect, "magnet":0, "size":5, "targetdir":0, "sprint":False, "startlen":6,
                  "outside":False, "outsideticks":0, "zonecd":0, "kills":0}
    for k in timers:
        players[pid].setdefault(k, 0)
    return pid

def removeplayer(pid):
    players.pop(pid, None)

def handleinput(pid, msg):
    if pid not in players or not isinstance(msg, dict):
        return   # ignore anything that isn't a JSON object
    p=players[pid]
    t=msg.get("type")
    if t=="input":
        d=msg.get("dir", 0)
        # only accept a normal number: huge/NaN/text values used to freeze or crash tick()
        if type(d) in (int, float) and math.isfinite(d):
            p["targetdir"]=math.remainder(d, 2*math.pi)
        p["sprint"]=msg.get("sprint") is True
    elif t=="respawn" and not p["alive"]:
        respawn(p)
    elif t=="view":
        # screen width/height, so we only send what this player can see
        a=msg.get("aspect")
        if type(a) in (int, float) and math.isfinite(a):
            p["aspect"]=min(max(a, 1.0), 2.6)

async def loop():
    # each tick is scheduled at an exact time (start + n/20s), so small
    # sleep overshoots don't add up and the rate stays at 20/s
    nexttick=time.monotonic()
    while True:
        tick()
        await broadcast()
        nexttick+=1/20
        delay=nexttick-time.monotonic()
        if delay<0:
            # fell behind (a slow tick): skip ahead instead of bursting to catch up
            nexttick=time.monotonic()
            delay=0
        await asyncio.sleep(delay)

def spawnfood():
    extra=max(0, humans()-1)
    while len(food)<min(foodcount+foodperplayer*extra, 700):
        a=random.random()*math.pi*2
        rr=random.random()*zone["r"]
        food.append({"x":zone["x"]+math.cos(a)*rr, "y":zone["y"]+math.sin(a)*rr})

def spawnpowerups():
    while len(powerups)<min(powerupcount+max(0, humans()-1), 40):
        kind=random.choice(perkkinds)
        a=random.random()*math.pi*2
        rr=random.random()*zone["r"]
        powerups.append({"x":zone["x"]+math.cos(a)*rr, "y":zone["y"]+math.sin(a)*rr, "kind":kind})

def spawnloot():
    # drop old loot, then sometimes add one just outside the zone edge (risk vs reward)
    loot[:]=[u for u in loot if frame-u["t"]<lootlife]
    if frame%lootevery==0 and len(loot)<maxloot:
        a=random.random()*math.pi*2
        rr=zone["r"]+40+random.random()*200
        loot.append({"x":zone["x"]+math.cos(a)*rr, "y":zone["y"]+math.sin(a)*rr,
                     "kind":random.choice(lootkinds), "t":frame})

def findleader():
    # the crowned snake: longest living snake (same as #1 on the leaderboard)
    best=None
    for pid,p in players.items():
        if p["alive"] and (best is None or len(p["body"])>len(players[best]["body"])):
            best=pid
    return best

def addfeed(kind, victim, killer=""):
    global feedid
    feedid+=1
    feed.append({"id":feedid, "kind":kind, "victim":victim, "killer":killer, "t":frame})
    del feed[:-feedmax]

def applyperk(p, kind, isloot):
    p[kind]=(lootperktime if isloot else perktime)[kind]

def killsnake(p, reason, killer=None):
    bounty=killer is not None and p is players.get(leaderid)
    p["alive"]=False
    p["deathreason"]=reason
    p["killedby"]=killer["name"] if killer else ""
    if killer:
        killer["kills"]+=1
        if bounty:
            killer["grow"]+=bountybonus
        addfeed("bounty" if bounty else "crash", p["name"], killer["name"])
    else:
        addfeed(reason, p["name"])
    # the leader drops twice the food when eliminated
    for seg in p["body"][::2 if bounty else 3]:
        food.append({"x":seg["x"], "y":seg["y"]})
    if len(food)>maxfood:
        del food[:len(food)-maxfood]   # drop the oldest food first
    p["body"]=[]

def respawn(p):
    x,y=spawnpoint()
    p["body"]=[{"x":x, "y":y}]
    p["dir"]=0
    p["targetdir"]=0
    p["grow"]=5
    p["size"]=5
    for k in timers:
        p[k]=0
    p["ghost"]=spawnprotect
    p["outside"]=False
    p["outsideticks"]=0
    p["zonecd"]=0
    p["kills"]=0
    p["alive"]=True

def tick():
    global frame, leaderid
    frame+=1
    feed[:]=[e for e in feed if frame-e["t"]<feedlife]
    spawnfood()
    spawnpowerups()
    spawnloot()
    shrinkzone()
    # move + eat
    for p in players.values():
        if not p["alive"]:
            continue
        for k in timers:
            if p[k]>0:
                p[k]-=1
        d=p["targetdir"]-p["dir"]
        while d>math.pi: d-=2*math.pi
        while d<-math.pi: d+=2*math.pi
        if d>turn: d=turn
        elif d<-turn: d=-turn
        p["dir"]=math.remainder(p["dir"]+d, 2*math.pi)   # keep it in -pi..pi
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
                p["grow"]+=6 if p["frenzy"]>0 else 3   # frenzy: food worth 2x
        for u in powerups[:]:
            dx=u["x"]-nx
            dy=u["y"]-ny
            if dx*dx+dy*dy<(p["size"]+8)**2:
                powerups.remove(u)
                applyperk(p, u["kind"], False)
                events.append({"type":"pickup", "kind":u["kind"], "loot":False, **pt(u)})
        for u in loot[:]:
            dx=u["x"]-nx
            dy=u["y"]-ny
            if dx*dx+dy*dy<(p["size"]+14)**2:
                loot.remove(u)
                events.append({"type":"pickup", "kind":u["kind"], "loot":True, **pt(u)})
                if u["kind"]=="feast":
                    p["grow"]+=lootfeast
                else:
                    applyperk(p, u["kind"], True)
                    p["grow"]+=lootbonus
        if p["grow"]>0:
            p["grow"]-=1
        else:
            p["body"].pop()
        if sprinting and frame%5==0 and len(p["body"])>1:
            p["body"].pop()
    # zone damage + death
    leaderid=findleader()   # who wears the crown when collisions are checked
    # bounding box of every 16-segment chunk of every body, so crash checks only
    # look at segments near a head instead of every segment of every snake
    hitboxes={id(q):chunkboxes(q["body"]) for q in players.values() if q["alive"]}
    for p in players.values():
        if not p["alive"]:
            continue
        if p["zonecd"]>0:
            p["zonecd"]-=1
        head=p["body"][0]
        dx=head["x"]-zone["x"]
        dy=head["y"]-zone["y"]
        if dx*dx+dy*dy>zone["r"]*zone["r"] and p["stormsuit"]>0:
            # storm suit: no red-zone damage. Counts as already outside, so when it
            # runs out you get the drain but not the exit hit
            p["outside"]=True
            p["outsideticks"]=0
        elif dx*dx+dy*dy>zone["r"]*zone["r"]:
            body=p["body"]
            if not p["outside"]:
                # just crossed out: lose 25% (never below starting size)
                p["outside"]=True
                p["outsideticks"]=0
                if p["zonecd"]==0:
                    keep=max(len(body)-int(len(body)*zonehit), min(len(body), p["startlen"]))
                    del body[keep:]
                    p["zonecd"]=zonehitcd
            p["outsideticks"]+=1
            if p["outsideticks"]%20==0:
                # every second outside: lose 10% (at least 1); shrinking below starting size kills
                loss=max(1, int(len(body)*zonedrain))
                if len(body)-loss<p["startlen"]:
                    killsnake(p, "zone")
                else:
                    del body[-loss:]
        else:
            p["outside"]=False
        if not p["alive"]:
            continue
        if p["ghost"]>0:
            continue
        hx=head["x"]
        hy=head["y"]
        for q in players.values():
            if not q["alive"] or q is p or id(q) not in hitboxes:
                continue
            reach=p["size"]+q["size"]
            body=q["body"]
            for k,(x0,x1,y0,y1) in enumerate(hitboxes[id(q)]):
                if hx<x0-reach or hx>x1+reach or hy<y0-reach or hy>y1+reach:
                    continue   # this whole chunk is too far away
                for seg in body[k*chunk:(k+1)*chunk]:
                    dx=seg["x"]-hx
                    dy=seg["y"]-hy
                    if dx*dx+dy*dy<reach*reach:
                        killsnake(p, "crash", q)   # q gets credit for the kill
                        break
                if not p["alive"]:
                    break
            if not p["alive"]:
                break

def pt(o):
    # whole-number x/y for the broadcast only (the game itself keeps full precision)
    return {"x":round(o["x"]), "y":round(o["y"])}

# ----- what each player is sent -----
# Only what's around a player's view: the client shows ~1600x900 world units
# (more on very wide screens or with Scout), so this box has margin. Sending
# every segment of every snake to everyone made updates 100+ KB each once bots
# got long, which lagged players on Wi-Fi.
viewhalf=450       # the client shows 900 world units vertically (half = 450)...
scoutview=1500/900 # ...1500 with Scout
viewmargin=70      # extra room for snake thickness, names and movement between updates
chunk=16           # long bodies are checked in chunks of 16 segments, not one by one

def chunkboxes(body):
    # (min x, max x, min y, max y) of each 16-segment chunk of a body
    boxes=[]
    for i in range(0, len(body), chunk):
        part=body[i:i+chunk]
        xs=[seg["x"] for seg in part]
        ys=[seg["y"] for seg in part]
        boxes.append((min(xs), max(xs), min(ys), max(ys)))
    return boxes

def bodyinfo(p):
    # once per tick per snake: whole-number [x0,y0,x1,y1,...] + a bounding box per chunk
    flat=[]
    boxes=[]
    body=p["body"]
    for i in range(0, len(body), chunk):
        part=body[i:i+chunk]
        xs=[seg["x"] for seg in part]
        ys=[seg["y"] for seg in part]
        boxes.append((min(xs), max(xs), min(ys), max(ys)))
        for seg in part:
            flat.append(round(seg["x"]))
            flat.append(round(seg["y"]))
    return flat, boxes

def segstep(size):
    # thick snakes: send every 2nd/3rd segment. Segments are 4px apart (8 when
    # sprinting), so the gap stays smaller than the snake's radius and the
    # body still looks solid. Thin snakes send every segment.
    return 1 if size<16 else 2 if size<24 else 3

def visible(flat, boxes, size, cx, cy, hw, hh):
    # the stretches of a body that are in view: [[start index, [x,y,x,y,...]], ...]
    # Only segments whose index is a multiple of the step are sent, so the same
    # segments are picked every tick and the client's smoothing stays stable.
    step=segstep(size)
    ranges=[]
    start=None
    n=len(flat)//2
    for k in range(len(boxes)+1):   # one extra step closes a stretch that reaches the tail
        inview=False
        if k<len(boxes):
            x0,x1,y0,y1=boxes[k]
            inview=x1+size>cx-hw and x0-size<cx+hw and y1+size>cy-hh and y0-size<cy+hh
        if inview and start is None:
            start=k
        elif not inview and start is not None:
            a=-(-start*chunk//step)*step   # first index >= the stretch start that is a multiple of step
            b=min(k*chunk, n)
            part=[]
            for i in range(a, b, step):
                part.append(flat[2*i])
                part.append(flat[2*i+1])
            if part:
                ranges.append([a, part])
            start=None
    return ranges

async def broadcast():
    info={pid:bodyinfo(p) for pid,p in players.items() if p["alive"] and p["body"]}
    allfood=[(round(f["x"]), round(f["y"])) for f in food]
    allpowerups=[{**pt(u), "kind":u["kind"]} for u in powerups]
    shared={"type":"state",
            "t":frame,   # tick number: lets the browser place updates on the server's timeline
            "loot":[{**pt(u), "kind":u["kind"]} for u in loot],   # always sent: radar points to it
            "leader":findleader(),
            "events":events,
            "feed":[{k:e[k] for k in ("id","kind","victim","killer")} for e in feed],
            "zone":{**pt(zone), "r":round(zone["r"],1)},
            "world":{"w":W,"h":H}}
    for pid,p in list(players.items()):
        if p.get("bot"):
            continue   # bots read the game state directly; nobody reads their messages
        if p["alive"] and p["body"]:
            p["viewx"], p["viewy"]=p["body"][0]["x"], p["body"][0]["y"]
        cx=p.get("viewx", zone["x"])
        cy=p.get("viewy", zone["y"])
        k=scoutview if p["scout"]>0 else 1
        hh=viewhalf*k+viewmargin
        hw=viewhalf*k*p.get("aspect", 2.0)+viewmargin
        try:
            msg=json.dumps({**shared,
                "snakes":snapshot(pid, info, cx, cy, hw, hh),
                "food":[v for (x,y) in allfood if abs(x-cx)<hw and abs(y-cy)<hh for v in (x,y)],
                "powerups":[u for u in allpowerups if abs(u["x"]-cx)<hw and abs(u["y"]-cy)<hh]},
                separators=(",",":"))
        except Exception:
            traceback.print_exc()   # a bug here must show up in the logs, not silently stop updates
            continue
        try:
            await p["sock"].send_text(msg)
        except Exception:
            pass   # player just disconnected
    events.clear()   # each effect is sent exactly once

def snapshot(viewer, info, cx, cy, hw, hh):
    # every snake's name/length/head (leaderboard, crown, radar), but body
    # segments only for the stretches near this viewer ("r")
    snakes=[]
    for pid,p in players.items():
        s={"id":pid, "name":p["name"], "alive":p["alive"], "len":len(p["body"]),
           "size":round(p["size"],1), "ghost":p["ghost"]>0, "kills":p["kills"], "r":[]}
        if pid in info:
            flat, boxes=info[pid]
            s["head"]=flat[0:2]
            s["r"]=visible(flat, boxes, p["size"], cx, cy, hw, hh)
            s["s"]=segstep(p["size"])   # sent segments are this many apart
        if pid==viewer:
            s["perks"]={k:p[k] for k in timers if p[k]>0}   # ticks left on each of YOUR perks
            s["reason"]=p.get("deathreason","")
            s["killer"]=p.get("killedby","")
        snakes.append(s)
    return snakes
