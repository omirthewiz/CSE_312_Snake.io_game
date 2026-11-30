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
maxfood=900        # dead snakes drop food; cap it so the list can't grow forever
                   # (must stay above the 700 spawn target, or every death deletes old food)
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
zonestepplayers=4   # ...grows a step for every 4 extra human players (bots don't count):
zonestepgrow=300    # +300 start radius per step
zonemax=5400
maxplayers=35       # human players allowed in the game at once (bots don't count)
decaystart=500      # snakes longer than this...
decayrate=400       # ...lose length/400 segments every second (2000 long -> 5/s)
roundstart=zonestart   # the start radius this round has grown to
zonegrowing=False      # true while the zone is expanding for new players (announced once)
zone = {"x":W/2, "y":H/2, "r":zonestart}
zonemin=900        # end-of-round circle with 1 player...
zonestepend=100    # ...+100 per step
zoneminmax=1800
roundticks=8400    # a round (start -> end circle) takes ~7 minutes at any size
frame=0
speed=4
turn=.30          # max turn per tick (radians): a U-turn takes ~0.5s
spawnprotect=40    # ticks of ghost after (re)spawning = 2s at 20/s
zonehit=.30        # crossing out of the zone costs 30% of your length...
zonedrain=.12      # ...then 12% more every second you stay outside
zonehitcd=60       # the 30% hit can happen at most once every 3s (no repeat hits on the edge)

def humans():
    return sum(1 for p in players.values() if not p.get("bot"))

def zonesize():
    # bigger zone (and end circle) for every 4 extra human players
    steps=max(0, humans()-1)//zonestepplayers
    return (min(zonestart+zonestepgrow*steps, zonemax),
            min(zonemin+zonestepend*steps, zoneminmax))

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

def zoneleft():
    # seconds until the zone reaches its end size and a new round starts
    # (the HUD shows this as a countdown, which is easier to read than a radius)
    _, end=zonesize()
    rate=max(roundstart-end, 0)/roundticks   # how much it shrinks per tick
    if rate<=0:
        return 0
    return max(0, math.ceil((zone["r"]-end)/rate/20))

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
    sendevery=1        # send updates every 1st, 2nd or 3rd tick (20, 10 or ~7 per second)
    tickms=sendms=0.0  # smoothed cost of a tick and of sending everyone their update
    while True:
        a=time.monotonic()
        tick()
        b=time.monotonic()
        tickms=tickms*0.9+(b-a)*1000*0.1
        if frame%sendevery==0:
            await broadcast()
            sendms=sendms*0.8+(time.monotonic()-b)*1000*0.2
            # Pick the highest update rate that fits in the 50 ms tick with room to
            # spare. The game itself always runs 20 ticks/s, and the browser's
            # buffer keeps movement smooth at 10 or ~7 updates/s under heavy load.
            sendevery=next((n for n in (1, 2, 3) if tickms+sendms/n<=40), 3)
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
    global frame, leaderid   # (hitboxes is a dict that tick() refills in place)
    frame+=1
    feed[:]=[e for e in feed if frame-e["t"]<feedlife]
    spawnfood()
    spawnpowerups()
    spawnloot()
    shrinkzone()
    # food grid (100px squares) so each snake only checks food near its head
    foodgrid={}
    for f in food:
        foodgrid.setdefault((int(f["x"]//100), int(f["y"]//100)), []).append(f)
    eaten=set()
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
        # only food in the 100px squares around the head (magnet reach is 100px)
        gx=int(nx//100)
        gy=int(ny//100)
        near=[f for ix in (gx-1, gx, gx+1) for iy in (gy-1, gy, gy+1)
              for f in foodgrid.get((ix, iy), ()) if id(f) not in eaten]
        if p["magnet"]>0:
            for f in near:
                dx=nx-f["x"]
                dy=ny-f["y"]
                if dx*dx+dy*dy<10000:
                    f["x"]+=dx*0.2
                    f["y"]+=dy*0.2
        reach=(p["size"]+5)**2
        for f in near:
            dx=f["x"]-nx
            dy=f["y"]-ny
            if dx*dx+dy*dy<reach:
                eaten.add(id(f))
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
        if frame%20==0 and len(p["body"])>decaystart:
            # very long snakes slowly lose length, so no snake grows forever
            # (one bot reached 8000 segments and slowed the whole server)
            del p["body"][-max(1, len(p["body"])//decayrate):]
    if eaten:
        food[:]=[f for f in food if id(f) not in eaten]
    # zone damage + death
    leaderid=findleader()   # who wears the crown when collisions are checked
    # bounding box of every 16-segment chunk of every body, so crash checks only
    # look at segments near a head instead of every segment of every snake
    hitboxes.clear()
    hitboxes.update({qid:chunkboxes(q["body"]) for qid,q in players.items() if q["alive"]})
    # put every chunk in a grid so each head only looks at chunks in its own area
    # (checking every chunk of every snake for every head got slow with 30+ players)
    chunkgrid.clear()
    order={}
    for n,(qid,boxes) in enumerate(hitboxes.items()):
        order[qid]=n
        for k,(x0,x1,y0,y1) in enumerate(boxes):
            gridadd(chunkgrid, x0, x1, y0, y1, (qid, k, x0, x1, y0, y1))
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
                # just crossed out: lose 35% (never below starting size)
                p["outside"]=True
                p["outsideticks"]=0
                if p["zonecd"]==0:
                    keep=max(len(body)-int(len(body)*zonehit), min(len(body), p["startlen"]))
                    del body[keep:]
                    p["zonecd"]=zonehitcd
            p["outsideticks"]+=1
            if p["outsideticks"]%20==0:
                # every second outside: lose 12% (at least 1); shrinking below starting size kills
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
        # chunks near this head (sizes are at most 25, so reach is at most 50),
        # checked in the same order as before: by snake, then along the body
        near=sorted({c for c in gridquery(chunkgrid, hx, hy, 50, 50)},
                    key=lambda c: (order[c[0]], c[1]))
        for (qid,k,x0,x1,y0,y1) in near:
            q=players.get(qid)
            if q is None or q is p or not q["alive"]:
                continue
            reach=p["size"]+q["size"]
            if hx<x0-reach or hx>x1+reach or hy<y0-reach or hy>y1+reach:
                continue   # this whole chunk is too far away
            for seg in q["body"][k*chunk:(k+1)*chunk]:
                dx=seg["x"]-hx
                dy=seg["y"]-hy
                if dx*dx+dy*dy<reach*reach:
                    killsnake(p, "crash", q)   # q gets credit for the kill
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
    # (min x, max x, min y, max y) of each 16-segment chunk of a body, built
    # from every 4th segment and widened by 24px. Neighbouring segments are at
    # most 8px apart, so the box always contains the whole chunk (crash checks
    # then test the real segments), at a quarter of the cost.
    boxes=[]
    for i in range(0, len(body), chunk):
        part=body[i:i+chunk:4]
        if i+chunk>=len(body):
            part=part+[body[-1]]   # make sure the tail end is inside the last box
        xs=[seg["x"] for seg in part]
        ys=[seg["y"] for seg in part]
        boxes.append((min(xs)-24, max(xs)+24, min(ys)-24, max(ys)+24))
    return boxes

def segstep(size):
    # thick snakes: send every 2nd/3rd/4th segment. Segments are 4px apart (8
    # when sprinting), so the gap stays well under the snake's width and the
    # body still looks solid. Thin snakes send every segment.
    return 1 if size<14 else 2 if size<18 else 3 if size<22 else 4

cell=500           # grid square size for finding what's near each player
hitboxes={}        # pid -> chunk boxes, computed once per tick (crash checks + what to send)
chunkgrid={}       # grid square -> chunks in it, built once per tick from hitboxes

def gridadd(grid, x0, x1, y0, y1, item):
    for gx in range(int(x0//cell), int(x1//cell)+1):
        for gy in range(int(y0//cell), int(y1//cell)+1):
            grid.setdefault((gx,gy), []).append(item)

def gridquery(grid, cx, cy, hw, hh):
    for gx in range(int((cx-hw)//cell), int((cx+hw)//cell)+1):
        for gy in range(int((cy-hh)//cell), int((cy+hh)//cell)+1):
            yield from grid.get((gx,gy), ())

foodcell=300       # smaller squares for food, since whole squares are sent

async def broadcast():
    # Many players often see the same parts of the same long snakes, so the
    # work is done once per tick and reused: each body chunk is rounded and
    # turned into JSON text the first time anyone needs it, each snake's info
    # is encoded once, and food is pre-encoded per grid square. A player's
    # message is then stitched together from those pieces. (Doing it per player
    # cost ~100,000 round() calls per tick with 40 players near long snakes.)
    alive={pid for pid,p in players.items() if p["alive"] and p["body"]}
    # reuse the chunk grid tick() just built; add anyone it doesn't have yet
    # (only possible if a snake respawned between the tick and this broadcast)
    chunks=chunkgrid
    for pid in alive:
        if pid not in hitboxes:
            hitboxes[pid]=chunkboxes(players[pid]["body"])
            for k,(x0,x1,y0,y1) in enumerate(hitboxes[pid]):
                gridadd(chunks, x0, x1, y0, y1, (pid, k, x0, x1, y0, y1))
    steps={pid:segstep(players[pid]["size"]) for pid in alive}
    chunktext={}
    def chunkjson(pid, k):
        # "x,y,x,y,..." for the segments of chunk k whose index is a multiple of
        # the step (the same segments every tick, so the client's smoothing is stable)
        key=(pid, k)
        if key not in chunktext:
            body=players[pid]["body"]
            step=steps[pid]
            a=-(-k*chunk//step)*step
            b=min((k+1)*chunk, len(body))
            chunktext[key]=",".join(f"{round(body[t]['x'])},{round(body[t]['y'])}" for t in range(a, b, step))
        return chunktext[key]
    rangetext={}
    def rangesjson(pid, ks):
        # the chunks in view as stretches: [[start index,[x,y,x,y,...]],...]
        # (players near each other see the same chunks, so this is cached too)
        ks=tuple(sorted(ks))
        key=(pid, ks)
        if key not in rangetext:
            rangetext[key]=buildranges(pid, ks)
        return rangetext[key]
    def buildranges(pid, ks):
        step=steps[pid]
        out=[]
        i=0
        while i<len(ks):
            j=i
            while j+1<len(ks) and ks[j+1]==ks[j]+1:
                j+=1
            texts=[(k, chunkjson(pid, k)) for k in range(ks[i], ks[j]+1)]
            texts=[(k, t) for k,t in texts if t]
            if texts:
                a=-(-texts[0][0]*chunk//step)*step
                out.append(f"[{a},[{','.join(t for _,t in texts)}]]")
            i=j+1
        return "["+",".join(out)+"]"
    # every snake's name/length/head for the leaderboard, crown and radar:
    # the same for every player, so it's encoded once per tick
    infos=[]
    for pid,p in players.items():
        info={"id":pid, "name":p["name"], "alive":p["alive"], "len":len(p["body"]),
              "size":round(p["size"],1), "ghost":p["ghost"]>0, "kills":p["kills"]}
        if pid in alive:
            info["head"]=[round(p["body"][0]["x"]), round(p["body"][0]["y"])]
            info["s"]=steps[pid]   # sent segments are this many apart
        infos.append(info)
    snakestext=json.dumps(infos, separators=(",",":"))
    foodgrid={}
    for f in food:
        foodgrid.setdefault((int(f["x"]//foodcell), int(f["y"]//foodcell)), []).append(f"{round(f['x'])},{round(f['y'])}")
    foodtext={key:",".join(v) for key,v in foodgrid.items()}
    allpowerups=[{**pt(u), "kind":u["kind"]} for u in powerups]
    shared=json.dumps({"type":"state",
            "t":frame,   # tick number: lets the browser place updates on the server's timeline
            "loot":[{**pt(u), "kind":u["kind"]} for u in loot],   # always sent: radar points to it
            "leader":findleader(),
            "events":events,
            "feed":[{k:e[k] for k in ("id","kind","victim","killer")} for e in feed],
            "zone":{**pt(zone), "r":round(zone["r"],1), "left":zoneleft()},
            "world":{"w":W,"h":H}}, separators=(",",":"))[:-1]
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
            seen={}
            for (qid,ck,x0,x1,y0,y1) in gridquery(chunks, cx, cy, hw+25, hh+25):
                if qid not in alive:
                    continue   # died this tick
                size=players[qid]["size"]
                if x1+size>cx-hw and x0-size<cx+hw and y1+size>cy-hh and y0-size<cy+hh:
                    seen.setdefault(qid, set()).add(ck)
            # body stretches only for the snakes near this player: {"id": ranges}
            bodies="{"+",".join(f'"{qid}":{rangesjson(qid, ks)}' for qid,ks in seen.items())+"}"
            me=json.dumps({"perks":{t:p[t] for t in timers if p[t]>0},   # ticks left on YOUR perks
                           "reason":p.get("deathreason",""),
                           "killer":p.get("killedby","")}, separators=(",",":"))
            cells=[foodtext[(gx,gy)]
                   for gx in range(int((cx-hw)//foodcell), int((cx+hw)//foodcell)+1)
                   for gy in range(int((cy-hh)//foodcell), int((cy+hh)//foodcell)+1)
                   if (gx,gy) in foodtext]
            pw=[u for u in allpowerups if abs(u["x"]-cx)<hw and abs(u["y"]-cy)<hh]
            msg=(shared+',"snakes":'+snakestext+',"bodies":'+bodies+',"me":'+me
                 +',"food":['+",".join(cells)+'],"powerups":'+json.dumps(pw, separators=(",",":"))+"}")
        except Exception:
            traceback.print_exc()   # a bug here must show up in the logs, not silently stop updates
            continue
        try:
            await p["sock"].send_text(msg)
        except Exception:
            pass   # player just disconnected
    events.clear()   # each effect is sent exactly once
