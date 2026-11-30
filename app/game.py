# ===== GAME SERVER - OWNER: Person 3 =====
import asyncio, json, math, random, time

W=4800            # world size (the zone fits inside it)
H=4800
players = {}
nextid = 1
food = []
foodcount=300      # food kept on the map (scaled with the zone's area)
powerupcount=20
maxfood=600        # dead snakes drop food; cap it so the list can't grow forever
powerups = []
loot = []          # storm loot: rare, stronger pickups that only spawn OUTSIDE the zone
maxloot=6
lootevery=100      # a new loot item can appear every 5s
lootlife=600       # loot disappears after 30s, so it stays near the current edge
lootfeast=50       # a feast is worth 50 length (normal food is 3)
# perk durations in ticks (20 ticks = 1s). Ghost is short because it is strong.
perktime={"speed":200, "magnet":200, "ghost":80, "shield":300, "frenzy":200, "scout":300, "radar":300}
lootperktime={"speed":500, "magnet":500, "ghost":160, "shield":600, "frenzy":400, "scout":500, "radar":500,
              "stormsuit":100}   # storm suit (loot only): no red-zone damage for 5s
perkkinds=["speed","ghost","magnet","shield","frenzy","scout","freeze","radar"]   # power-ups on the map
lootkinds=["feast","speed","ghost","magnet","shield","frenzy","scout","freeze","radar","stormsuit"]   # storm loot
timers=["speed","ghost","magnet","shield","frenzy","scout","radar","stormsuit","frozen"]   # per-snake countdowns
freezeradius=450   # freeze: every other snake this close moves at half speed...
freezetime=60      # ...for 3s (loot freeze: 1.5x the radius, 4s)
shieldescape=20    # when a shield breaks you get 1s of ghost to get away
lootbonus=10       # every loot power-up also gives +10 length
feed = []          # kill feed: recent deaths shown to everyone
feedlife=120       # each entry shows for 6s
feedmax=5
feedid=0           # every feed entry gets a unique id, so clients can spot new kills
bountybonus=20     # length gained for eliminating the leader (the crowned snake)
leaderid=None
events=[]          # one-off effects this tick (pickups), sent once then cleared
zonestart=2400
zone = {"x":W/2, "y":H/2, "r":zonestart}
zonemin=800        # end-of-round circle: big enough to still move around in
zoneshrink=0.2     # per tick: a full round (2400 -> 800) takes ~7 minutes
frame=0
speed=4
turn=.30          # max turn per tick (radians): a U-turn takes ~0.5s
spawnprotect=40    # ticks of ghost after (re)spawning = 2s at 20/s
zonehit=.30        # crossing out of the zone costs 30% of your length...
zonedrain=.12      # ...then 12% more every second you stay outside
zonehitcd=60       # the 25% hit can happen at most once every 3s (no repeat hits on the edge)

def shrinkzone():
    if zone["r"]>zonemin:
        zone["r"]-=zoneshrink
    else:
        zone["r"]=zonestart   # new round: back to full size so snakes spread out again
        loot.clear()          # old loot would now be inside the zone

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
    while len(food)<foodcount:
        a=random.random()*math.pi*2
        rr=random.random()*zone["r"]
        food.append({"x":zone["x"]+math.cos(a)*rr, "y":zone["y"]+math.sin(a)*rr})

def spawnpowerups():
    while len(powerups)<powerupcount:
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
    if kind=="freeze":
        # instant: every other living snake nearby moves at half speed for a while
        r=freezeradius*(1.5 if isloot else 1)
        head=p["body"][0]
        for q in players.values():
            if q is p or not q["alive"] or not q["body"]:
                continue
            dx=q["body"][0]["x"]-head["x"]
            dy=q["body"][0]["y"]-head["y"]
            if dx*dx+dy*dy<r*r:
                q["frozen"]=max(q["frozen"], freezetime+20 if isloot else freezetime)
        events.append({"type":"freeze", **pt(head), "r":round(r)})
    else:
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
        if p["frozen"]>0:
            sp*=0.5   # hit by someone's freeze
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
        for q in players.values():
            if not q["alive"] or q is p:
                continue
            for i,seg in enumerate(q["body"]):
                dx=seg["x"]-head["x"]
                dy=seg["y"]-head["y"]
                if dx*dx+dy*dy<(p["size"]+q["size"])**2:
                    if p["shield"]>0:
                        # shield breaks instead of dying, plus 1s of ghost to get away
                        p["shield"]=0
                        p["ghost"]=shieldescape
                        events.append({"type":"shield", **pt(head)})
                    else:
                        killsnake(p, "crash", q)   # q gets credit for the kill
                    break
            if not p["alive"] or p["ghost"]>0:
                break

def pt(o):
    # whole-number x/y for the broadcast only (the game itself keeps full precision)
    return {"x":round(o["x"]), "y":round(o["y"])}

async def broadcast():
    state = json.dumps({"type":"state", "snakes":snapshot(),
                        "food":[pt(f) for f in food],
                        "powerups":[{**pt(u), "kind":u["kind"]} for u in powerups],
                        "loot":[{**pt(u), "kind":u["kind"]} for u in loot],
                        "leader":findleader(),
                        "events":events,
                        "feed":[{k:e[k] for k in ("id","kind","victim","killer")} for e in feed],
                        "zone":{**pt(zone), "r":round(zone["r"],1)},
                        "world":{"w":W,"h":H}}, separators=(",",":"))
    for p in list(players.values()):
        try:
            await p["sock"].send_text(state)
        except Exception:
            pass
    events.clear()   # each effect is sent exactly once

def snapshot():
    return [{"id":pid, "name":p["name"], "body":[pt(s) for s in p["body"]], "size":p["size"],
             "alive":p["alive"], "ghost":p["ghost"]>0, "kills":p["kills"],
             "perks":{k:p[k] for k in timers if p[k]>0},   # ticks left on each active perk (and frozen)
             "reason":p.get("deathreason",""), "killer":p.get("killedby","")} for pid,p in players.items()]