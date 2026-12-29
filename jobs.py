"""Missions for the player: takes real jobs from the game's mission boards and flies them with ships that have nothing better to do.
No model is asked: the game says which jobs a ship can do alone, and where the job leads next. The idea came from Rust."""

LOOK_SECONDS = 10                # game seconds between two looks at the boards
AT_ONCE = 3                      # of the player's five places; the rest stay free for the player
AGAIN = 60                       # game seconds before a ship is sent to the same place again
TRIP = 600                       # game seconds a ship gets to reach another board
STILL = ("Hold", "No orders")
HARD_ENOUGH = ("Easy", "Normal")
OURS = ("Delivery", "Patrol", "Combat")      # supply needs the player's money first, ore a miner, and a ship on a survey arrives but its scan did not finish
HOLDING, DOCKED = 20, 90         # game seconds a ship has to do nothing before it counts as free; one in a dock may be between two trips


def idle_for(ship):
    """How long this ship has to stay as it is to count as free, or None if it is at work."""
    order, doing = ship.get("order") or "", ship.get("doing") or ""
    if ship.get("hull", 100) < 70:
        return None
    if order.startswith(STILL):
        return HOLDING
    arrived = order.startswith("Dock and wait") and doing.startswith("Docked") or order.startswith(("Fly here", "Fly to")) and doing.startswith("On station")
    return DOCKED if arrived else None


def fits(offer, here):
    """`here` is the player's sector: the game lets a mission's target be attacked only there."""
    left = offer.get("offer_ends_in")
    if offer.get("kind") == "Combat" and not (here and offer.get("title", "").endswith(f" in {here}")):
        return False
    return offer.get("ship_can_fly_it") and offer.get("difficulty") in HARD_ENOUGH and offer.get("kind") in OURS and (left is None or left > 120)


class Jobs:
    """What one pilot takes on. `order` and `missions` are the game's link: order(**arguments) -> None or the reason why not."""

    def __init__(self, order, missions, tell):
        self.order, self.missions, self.tell = order, missions, tell
        self.sent = {}           # mission id -> (where it was sent, when)
        self.refused = {}        # (offer id, ship id) -> until when it is not asked again
        self.idle_since = {}     # ship id -> when it was first seen doing nothing
        self.crew = set()        # ships that held position when they were taken: between two jobs they are free at once, wherever the last one ended
        self.waits = set()       # fights that wait for the player
        self.going = {}          # ship id -> (the board it flies to for a job, when it was sent)
        self.next_look, self.mine, self.done, self.earned, self.brain = 0, [], 0, 0, True

    def news(self, events):
        for e in events:
            if e.get("event") != "mission" or e.get("state") not in ("done", "failed", "lost"):
                continue
            self.sent.pop(e.get("id"), None)
            if e["state"] == "done":
                self.done += 1
                self.earned += int("".join(c for c in str(e.get("what", "")).split(":")[-1] if c.isdigit()) or 0)
                self.tell(f"Job done: {e.get('title')}. The pay is on your account.")          # what it takes on is only in the radio log
            else:
                self.tell(f"We lost a job: {e.get('title')}.")
            self.next_look = 0

    def look(self, time, ships, here=None):
        self.here = here
        if time < self.next_look:
            return
        self.next_look = time + LOOK_SECONDS
        answer = self.missions()
        board, self.brain = answer["missions"], bool(answer.get("brain"))
        if not self.brain:                                       # the game lets only a companion with BRAIN fly missions
            return
        self.mine = [m for m in board.get("active", []) if str(m.get("flown_by", "")).startswith("you")]
        at = {s["id"]: s.get("sector") for s in ships}
        for m in self.mine:
            self.fly(m, time, at.get(m.get("ship")))
        used = {m.get("ship") for m in self.mine}
        if len(self.mine) < AT_ONCE and board.get("slots_free", 0) > 1:
            self.take(board, time, self.free(time, ships, used))

    def parked(self, ship):
        order = ship.get("order") or ""
        there = (ship.get("doing") or "").startswith(("Docked", "On station", "Holding"))
        return ship["id"] in self.crew and ship.get("hull", 100) >= 70 and (order.startswith(STILL) or there and order.startswith(("Dock and wait", "Fly here", "Fly to", "Patrol")))

    def free(self, time, ships, used):
        idle = {s["id"]: 0 if self.parked(s) else idle_for(s) for s in ships if s["id"] not in used}
        self.idle_since = {i: self.idle_since.get(i, time) for i, needs in idle.items() if needs is not None}
        return [s for s in ships if s["id"] in self.idle_since and (s["id"] in self.going or time - self.idle_since[s["id"]] >= idle[s["id"]])]

    def fly(self, m, time, sector):
        at = m.get("where") or {}
        # The game sends a ship to the marked point, but some lie outside what a ship flies to by itself: in the sector it goes for the target
        target = next((t["ship"] for t in m.get("targets_left") or [] if t.get("ship") and t.get("sector") == sector), None)
        place = (target, m.get("objective"), at.get("station"), at.get("target"), at.get("sector"), at.get("x"), at.get("y"))
        before, when = self.sent.get(m["id"], (None, -AGAIN))
        if place == before and time - when < AGAIN:
            return
        self.sent[m["id"]] = (place, time)
        if m.get("waits_for_its_briefing_at") is not None:
            self.order(order="dock", ship=m["ship"], station=m["waits_for_its_briefing_at"])
        elif not (target and self.order(order="attack", ship=m["ship"], target=target) is None):
            self.order(order="fly_mission", id=m["id"])
            if target and m["id"] not in self.waits:
                self.waits.add(m["id"])
                self.tell(f"{m.get('title')}: that fight waits until you are there.")

    def take(self, board, time, ships):
        sector = {b["station"]: b.get("sector") for b in board.get("boards", [])}
        for offer in sorted((o for o in board.get("offers", []) if fits(o, self.here)), key=lambda o: -o.get("reward_credits", 0)):
            for ship in ships:
                asked = (offer["id"], ship["id"])
                if ship.get("sector") != sector.get(offer.get("board")) or self.refused.get(asked, 0) > time:
                    continue
                problem = self.order(order="take_mission", id=offer["id"], ship=ship["id"])
                if problem:
                    self.refused[asked] = time + 600
                    continue
                self.going.pop(ship["id"], None)
                if (ship.get("order") or "").startswith(STILL):
                    self.crew.add(ship["id"])
                self.next_look = 0                    # one at a time: the next look sends it off
                return
        self.go_to_a_board(board, time, ships)

    def go_to_a_board(self, board, time, ships):
        """No job where the idle ships are: one of them flies to a board that has one."""
        stopped = {s["id"] for s in ships if (s.get("order") or "").startswith(STILL)}           # the game gave up on the trip
        self.going = {i: g for i, g in self.going.items() if time - g[1] < (HOLDING if i in stopped else TRIP)}
        sector = {b["station"]: b.get("sector") for b in board.get("boards", [])}
        served = {g[0] for g in self.going.values()}
        jobs = [o for o in board.get("offers", []) if fits(o, self.here) and o.get("offer_ends_in", 9999) > TRIP and o.get("board") not in served and sector.get(o.get("board")) is not None]
        ship = next((s for s in ships if s["id"] not in self.going), None)
        if ship and jobs:
            station = max(jobs, key=lambda o: o.get("reward_credits", 0))["board"]
            # to the sector, not to the dock: a ship that still sits in one dock may never set out for the next, and in the sector it can take the job
            if self.order(order="fly_to", ship=ship["id"], sector=sector[station]) is None:
                self.going[ship["id"]] = (station, time)
                self.crew.add(ship["id"])
