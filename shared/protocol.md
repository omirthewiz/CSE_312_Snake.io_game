# The contracts

The server (app/game.py) and client (app/public/game.js) talk over the /ws
WebSocket. You must be logged in first - the server rejects a connection
without a valid JWT cookie (close code 1008).

## On connect
Server -> Client, once:
    {"type":"welcome", "id": <your snake id>}
or, if the game already has 35 human players (bots don't count):
    {"type":"full", "max": 35}                              # then the server closes (code 1013)

## Client -> Server
    {"type":"input",  "dir": <radians>, "sprint": <bool>}  # heading toward the mouse; sprint while shift held
    {"type":"respawn"}                                      # send while dead to come back
    {"type":"view",   "aspect": <width/height>}            # so the server only sends what you can see

## Server -> Client (20/sec; 10 or ~7/sec when the server is under heavy load)
    {
      "type":"state",
      "t": <tick number>,                 # lets the client line updates up on the server's clock
      "snakes": [ ... ],                  # every snake's info, see below (same for every player)
      "bodies": {"<id>": [ ... ]},        # body stretches only for snakes near YOUR view
      "me": {"perks":{..}, "reason":"..", "killer":".."},   # only about you
      "food": [x,y, x,y, ...],            # flat pairs, only food near your view
      "powerups": [ {"x":..,"y":..,"kind":"speed"} ],   # near your view
      "loot": [ {"x":..,"y":..,"kind":"feast"} ],       # rare storm loot (always sent, for radar)
      "zone": {"x":..,"y":..,"r":..,"left":<seconds>},  # safe circle; shrinks over the round; "left" = seconds until the next round
      "leader": <snake id>,               # longest snake (wears the crown)
      "feed": [ {"id":..,"kind":"crash","victim":"a","killer":"b"} ],  # kill feed
      "events": [ ... ],                  # one-off effects: {"type":"pickup",..}, {"type":"zone","kind":"round"|"grow"}
      "world": {"w":4800, "h":4800}
    }

### snakes
Each snake (the same list goes to every player, so it's encoded once per tick):
    {
      "id":1, "name":"omir", "alive":true, "len":42, "size":8.0,
      "ghost":false, "kills":3,
      "head":[x,y],                       # present while alive
      "s":2                               # sent segments are this many apart (thick snakes skip some, up to 4)
    }

### bodies
Only snakes with segments near your view, keyed by snake id:
    "bodies": {"1": [ [startIndex, [x,y, x,y, ...]], ... ]}   # stretches of the body in view
Segment k of a stretch is body index startIndex + k*s.

### me
Only about YOUR snake:
    "perks": {"speed":120, "magnet":40},  # ticks left on each of your perks
    "reason": "crash",                    # how you died
    "killer": "someone"                   # who killed you (if any)

## Power-ups
speed, ghost, magnet, frenzy, scout, radar (on the map) + storm loot (feast,
stormsuit, and stronger versions) that only spawns just outside the zone.

## JWT (from the auth server)
Signed with RS256. Claims: {"sub":"omir", "username":"omir", "iat":.., "exp":..}
The app verifies it with the PUBLIC key only - no database, no call to auth.