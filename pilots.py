"""A pilot: one companion of the player's in the game. Fast reflexes are plain code; the shared model only understands and talks."""
import concurrent.futures, difflib, queue, re, sqlite3, threading, time, urllib.error

from jobs import Jobs, idle_for
from link import LinkError, PilotLink, Released
from memory import SECTORS, asks, told
from orders import understand, words
from personality import instructions, line, sounds
from roles import ROLES

# reflexes, all in per cent and km
FLEE_SHIELD, FLEE_ARMOR, FLEE_HULL = 10, 70, 80   # shield gone and armor or hull below this: retreat
SWARM, SWARM_SHIELD = 3, 40   # this many enemies near: retreat already at this shield
DANGER_KM = 10        # an enemy this near counts for fleeing and defending
SAFE_SHIELD = 80      # a ship that fled comes back with this much shield and no enemy near
QUIET_SECONDS = 30    # game seconds without a shot at the player before escorts go back to following
PICK_SECONDS = 6      # game seconds a ship without a target waits for the model's choice, then it takes the nearest
WRITE_SECONDS = 30    # a flight is written down this often
LATELY, LATELY_SECONDS = 3, 600       # how many earlier exchanges a pilot with a memory still has in its ear, and how long
FIGHT_SECONDS = 60    # game seconds without a shot after which the next one counts as another fight
TALKING_SECONDS = 45  # after you speak to one pilot by name, a line without a name is still meant for that one

GAME_ORDER = {"clear": "clear_area", "mine": "auto_mine", "trade": "auto_trade", "resume": "continue"}
DONE = {"follow": "forming up on you", "protect": "covering {t}", "attack": "attacking {t}", "clear": "going after all of them",
        "hold": "holding position", "retreat": "breaking off", "dock": "heading for {t}", "repair": "going for repairs",
        "rearm": "going to rearm", "patrol": "patrolling", "collect": "picking it up", "mine": "going mining",
        "trade": "going trading", "resume": "back to work"}
TOGETHER = {"follow", "protect", "attack", "clear", "retreat", "hold"}     # what every pilot can do its part of
ALL_OF_YOU = re.compile(r"\b(everyone|everybody|all of you|both of you|you all|you two|squadron|squad|all (ships|pilots|wings?))\b", re.I)
ABOUT_YOU = re.compile(r"\b(you|your|you're|yourself|we|us|enem\w*|hostile\w*|raider\w*|pirates?)\b", re.I)
QUESTION = re.compile(r"^\W*(where|how|why|what|which|when|who|can i|do i|is there|explain|show me|tell me (how|where|why|what))\b|\?\s*$", re.I)


def reason(problem):
    """The game's refusal, short enough to say."""
    if problem.startswith("Disabled"):
        return "it is disabled already"
    text = problem.replace("the player lets you spend", "you let me spend").replace(" of the company's money now", "")
    return text.replace("That costs", "it costs").replace("That ship", "it").split(": there is nothing")[0].split(". ")[0].rstrip(".")


def km(a, b):
    return sum((a[k] - b[k]) ** 2 for k in "xyz") ** 0.5


def about_the_game(text):
    """A question for the helper rather than for a pilot: 'where do I sell ore?', not 'how are you holding up?'"""
    return bool(QUESTION.search(text)) and not ABOUT_YOU.search(text)


def sounds_like(word, name):
    word, name = word.lower(), name.lower()
    return word == name or len(name) > 3 and difflib.SequenceMatcher(None, word, name).ratio() >= 0.75


def whose(text, me, crew, if_unclear, lately=None):
    """Who should act on a line that names nobody, by the game's own rules. Every pilot works it out alone and all agree.
    crew: {name: {"helper": bool, "leads": [ship names]}}, me included. -> True: mine; "part": mine if it is an order
    for all of us; "all": everybody was called"""
    first = (words(text) or [""])[0]
    called = [n for n in crew if sounds_like(first, n)]
    if called:
        return me in called
    pilots = [n for n, c in crew.items() if not c["helper"]]
    if ALL_OF_YOU.search(text):
        return me in pilots and "all"
    said = f" {' '.join(words(text))} "
    leaders = [n for n in pilots if any(f" {' '.join(words(s))} " in said for s in crew[n]["leads"])]
    if leaders:
        return me in leaders
    helpers = [n for n, c in crew.items() if c["helper"]]
    if helpers and about_the_game(text):
        return me == helpers[0]
    if crew[me]["helper"]:
        return not pilots
    last = lately if lately in pilots else None
    if last:
        return me == last
    if if_unclear == "you" or (if_unclear not in pilots and me == pilots[0]):
        return True
    return "part" if crew[me]["leads"] else False


class View:
    """One reading of the game, as the pilot needs it."""

    def __init__(self, state):
        self.time = state.get("time", 0)
        self.me = state.get("player_ship") or {}
        self.led = state.get("led_ships", [])
        self.others = state.get("other_companions") or []
        self.may_spend = (state.get("player") or {}).get("you_may_spend") or 0
        self.enemies, self.stations = [], []
        for place in state.get("places", []):
            sector = place["sector"]["id"]
            self.enemies += [dict(s, sector=sector) for s in place.get("ships", []) if s.get("stance") == "hostile"]
            self.stations += [dict(s, sector=sector) for s in place.get("stations", []) if s.get("stance") != "hostile"]

    def near(self, ship, things):
        """Things in the ship's sector, nearest first, as (km, thing)."""
        return sorted(((km(ship, t), t) for t in things if t["sector"] == ship.get("sector")), key=lambda p: p[0])

    def danger(self, ship):
        return [t for d, t in self.near(ship, self.enemies) if d <= DANGER_KM]

    def names(self):
        here = self.me if self.me else (self.led[0] if self.led else None)
        near = lambda things: [t["name"] for _, t in self.near(here, things)] if here else []
        return {"ships": [s["name"] for s in self.led], "enemies": near(self.enemies)[:8], "stations": near(self.stations)[:8]}

    def crew(self, me, helper):
        crew = {me: {"helper": helper, "leads": [s["name"] for s in self.led]}}
        for o in self.others:
            crew[o["name"]] = {"helper": "helper" in (o.get("role") or ""), "leads": o.get("leads") or []}
        return dict(sorted(crew.items()))      # the same order for everybody

    def facts(self):
        def ship(s):
            return f"{s['name']}: hull {s.get('hull')}%, shield {s.get('shield')}%, {(s.get('doing') or 'idle').split('  ')[0].lower()}"
        enemies = [f"{t['name']} at {d:.1f} km" for d, t in self.near(self.me, self.enemies)[:4]] if self.me else []
        return (f"Your ships: {'; '.join(map(ship, self.led)) or 'none'}. The player's ship: hull {self.me.get('hull')}%, "
                f"shield {self.me.get('shield')}%. Sector: {self.me.get('sector_name')}. Enemies near: {', '.join(enemies) or 'none'}.")


class Pilot(threading.Thread):
    """setup: {name, role, model, instructions, personality, memory}. squad: the manager, for note(), engine_for() and what the pilots share."""

    def __init__(self, setup, squad, link=PilotLink):
        super().__init__(daemon=True, name=setup["name"])
        self.setup, self.squad, self.open_link = setup, squad, link
        self.link, self.brain = None, None
        self.stop = threading.Event()
        self.status, self.ships, self.seated = "Starting", [], False
        self.view, self.trouble, self.memory_trouble = None, None, None
        self.asks = queue.Queue()       # what the page wants lit on the game's screen
        self.fresh()

    def fresh(self):
        self.standing = {}      # ship id -> the action the player asked of it last
        self.fled = set()
        self.escorting = set()  # ships sent to cover the player by reflex
        self.fights = {}        # ship id -> {target, ask, since}: fights in which the model picks the targets
        self.player_hit = None
        self.rest = {}          # ship id -> game time before which a refused reflex is not tried again
        self.jobs = Jobs(self.job_order, lambda: self.link.call("missions"), self.say) if self.setup["role"] == "missions" else None
        self.flight, self.written = None, 0.0     # what this flight has brought so far, for the memory
        self.last_shot, self.counted, self.jobs_done = None, False, 0
        self.forgotten = False  # set by the page when you erase everything
        self.lately = []        # (when, what the player said, what it answered)
        self.thinking = []      # (future, what was said, how sure it is mine, when)

    @property
    def idle_work(self):
        return ROLES[self.setup["role"]]["idle"]

    # --- the thread --------------------------------------------------------------------------------------------

    def run(self):
        self.worker = concurrent.futures.ThreadPoolExecutor(1)
        try:
            while not self.stop.is_set():
                try:
                    self.brain = self.squad.engine_for(self.setup["model"])
                    if self.stop.is_set():
                        break
                    self.link = self.link or self.open_link()
                    taken = self.link.call("take_pilot", pilot=self.setup["name"])
                    self.fresh()
                    self.seated, self.status, self.trouble = True, "In the game", None
                    self.helper = "helper" in str((taken.get("state") or {}).get("your_role") or "") or bool(taken.get("how_to_help"))
                    self.wishes = str(taken.get("personality") or "").strip()     # what the player wrote on the game's own page
                    self.squad.note(self.setup["name"], "joined", "")
                    if not self.stop.is_set():
                        self.watch()
                except (LinkError, OSError, RuntimeError) as problem:
                    self.status = self.trouble = str(problem)
                    if "already" in self.trouble and self.trouble.startswith("Another AI"):       # also after a crash: the game keeps the seat
                        self.status = self.trouble = f"{self.trouble}. If no other AI plays it, press Disconnect under {self.setup['name']} on the game's AI companions page."
                finally:
                    self.write_down(over=True)
                    if self.seated:
                        self.seated, self.ships = False, []
                        try:
                            self.link and self.link.call("release_pilot")
                        except LinkError:
                            pass
                if self.link:
                    self.link.close()
                    self.link = None
                self.stop.wait(4)
        finally:
            if self.link:
                self.link.close()
            self.worker.shutdown(wait=False)
            self.status = "Off"

    def watch(self):
        self.menu = {}
        if self.helper:                  # 'missions: "Missions", key [J]'
            for line in self.link.call("handbook").get("menu_pages") or []:
                if m := re.match(r'(\w+): "([^"]+)"', line):
                    self.menu[m[1]] = m[2]
        self.say(f"{self.setup['name']} here. {ROLES[self.setup['role']]['hello']}")
        while not self.stop.is_set():
            busy = bool(self.thinking)
            events = self.link.call("wait", seconds=0.2 if busy else 2).get("events", [])
            if self.stop.is_set():
                break
            view = self.view = View(self.link.call("state")["state"])
            if self.stop.is_set():
                break
            self.ships = [{"name": s["name"], "doing": s.get("doing") or s.get("order") or "", "hull": s.get("hull"), "shield": s.get("shield")} for s in view.led]
            if self.jobs:
                mine = {m.get("ship") for m in self.jobs.mine}            # an order to all of them is for these, not for the whole company
                view.led = [s for s in view.led if s["id"] in mine or s["id"] in self.jobs.crew or idle_for(s) is not None or s["id"] in self.standing]
                self.do_jobs(view, events)
            elif not self.helper:
                self.reflexes(view, events)
            self.live(view)
            while not self.asks.empty():
                try:
                    self.link.call("show", **self.asks.get(), seconds=20)
                except Released:
                    raise
                except LinkError as problem:
                    self.squad.note(self.setup["name"], "failed", str(problem))
            for e in events:
                if e.get("event") == "chat" and e.get("text") and e.get("may_command"):
                    self.listen(e, view)
            self.answer(view)

    # --- memory: only when it is switched on, and never in the way of flying ------------------------------------

    def memory(self, do, *args):
        """Asks the squadron's memory. None when it is off or its file cannot be used: a pilot flies on without it."""
        store = self.setup.get("memory") and getattr(self.squad, "memory", None)
        if not store:
            return None
        try:
            return getattr(store, do)(self.setup["name"], *args)
        except (sqlite3.Error, OSError) as problem:
            if str(problem) != self.memory_trouble:          # said once, not every half minute
                self.memory_trouble = str(problem)
                self.squad.note(self.setup["name"], "failed", f"memory: {problem}")
            return None

    def count(self, what, n=1):
        if self.flight and self.setup.get("memory"):
            self.flight[what] += n

    def live(self, view):
        """Keeps the count of this flight. Called once for every look at the game."""
        if not self.setup.get("memory"):
            self.flight, self.lately = None, []
            return
        if self.forgotten:
            self.forgotten, self.flight, self.lately, self.written = False, None, [], 0.0
        if self.flight is None and time.monotonic() - self.written > WRITE_SECONDS:
            self.flight, self.written = self.memory("begin"), time.monotonic()
        if not self.flight:
            return
        here, been = view.me.get("sector_name"), self.flight["sectors"]
        if here and here not in been:
            self.flight["sectors"] = [*been, str(here)[:40]][-SECTORS:]
        if self.jobs and self.jobs.done > self.jobs_done:
            self.count("jobs", self.jobs.done - self.jobs_done)
            self.jobs_done = self.jobs.done
        self.write_down()

    def write_down(self, over=False):
        if self.flight and (over or time.monotonic() - self.written > WRITE_SECONDS):
            self.written = time.monotonic()
            if not self.forgotten and self.memory("keep", self.flight) is False:
                self.flight = None               # erased meanwhile: count from nothing
        if over:
            self.flight = None

    # --- speaking and ordering ---------------------------------------------------------------------------------

    def say(self, text):
        if not text:
            return
        self.squad.note(self.setup["name"], "said", text)
        try:
            self.link.call("say", text=text[:590 if getattr(self, "helper", False) else 230])
        except Released:
            raise
        except LinkError as problem:  # silent while the player is on the radio, or another pilot said the same
            self.squad.note(self.setup["name"], "unsaid", str(problem))

    def speak(self, which, ship):
        self.say(line(self.setup.get("personality"), which, ship["name"]))

    def order(self, ship, do, view, target=None, why="player"):
        """-> None if the game took the order, else its reason."""
        args = {"order": GAME_ORDER.get(do, do), "ship": ship["id"]}
        if do == "clear":
            args.update(x=view.me["x"], y=view.me["y"], z=view.me["z"], sector=view.me["sector"])
        elif do == "dock":
            args["station"] = target["id"]
        elif target:
            args["target"] = target["id"]
        try:
            self.link.call("order", **args)
            problem = None
        except Released:
            raise
        except LinkError as e:
            problem = str(e)
            if why == "reflex":
                self.rest[ship["id"]] = view.time + (120 if do in ("mine", "trade") else 15)
        text = f"{ship['name']}: {do}{' ' + target['name'] if target else ''}"
        self.squad.note(self.setup["name"], "refused" if problem else why, f"{text} ({reason(problem)})" if problem else text)
        return problem

    # --- jobs from the mission boards --------------------------------------------------------------------------

    def job_order(self, **what):
        """-> None if the game took it, else its reason."""
        try:
            self.link.call("order", **what)
        except Released:
            raise
        except LinkError as problem:
            self.squad.note(self.setup["name"], "refused", f"{what['order']}: {reason(str(problem))}")
            return str(problem)
        self.squad.note(self.setup["name"], "job", f"{what['order']} {what.get('id', what.get('station', ''))}")

    def do_jobs(self, view, events):
        try:
            self.jobs.news(events)
            self.jobs.look(view.time, [s for s in view.led if s["id"] not in self.standing], (view.me or {}).get("sector_name"))
        except Released:
            raise
        except LinkError as problem:
            self.squad.note(self.setup["name"], "failed", str(problem))
        if not self.jobs.brain:
            self.status = f"Switch on BRAIN for {self.setup['name']} on the game's AI companions page: only then may it fly missions."
            return
        self.status = f"In the game: {self.jobs.done} jobs done, {len(self.jobs.mine)} under way"

    # --- reflexes: no model, every couple of seconds -----------------------------------------------------------

    def reflexes(self, view, events):
        led = {s["id"]: s for s in view.led}
        self.fled &= led.keys()
        self.escorting &= led.keys()
        self.fights = {i: f for i, f in self.fights.items() if i in led and i not in self.fled and self.setup.get("picks_targets")}
        hit = {e.get("ship") for e in events if e.get("event") == "under_fire"}
        if hit:
            self.counted = self.counted and view.time - self.last_shot <= FIGHT_SECONDS      # a pause makes it another fight
            self.last_shot = view.time
        if any(e.get("event") == "player_under_fire" for e in events):
            self.player_hit = view.time

        for ship in view.led:
            if self.rest.get(ship["id"], 0) > view.time:
                continue
            danger, doing = view.danger(ship), ship.get("doing") or ""
            if ship["id"] in self.fled:
                if not danger and ship.get("shield", 0) >= SAFE_SHIELD:
                    self.come_back(ship, view)
                continue
            weak = ship.get("shield", 100) <= FLEE_SHIELD and (ship.get("armor", 100) <= FLEE_ARMOR or ship.get("hull", 100) <= FLEE_HULL)
            swarmed = len(danger) >= SWARM and ship.get("shield", 100) <= SWARM_SHIELD
            worker_hit = self.idle_work in ("mine", "trade") and ship["id"] in hit      # these do not fight back
            if (weak or swarmed or worker_hit) and danger and not doing.startswith("Docked"):
                if not self.order(ship, "retreat", view, why="reflex"):
                    self.fled.add(ship["id"])
                    self.escorting.discard(ship["id"])
                    self.fights.pop(ship["id"], None)
                    self.count("fled")
                    self.speak("hurt", ship)
                continue
            told = self.standing.get(ship["id"])
            if ship["id"] in self.fights:
                if told in (None, "follow") and danger and self.player_hit != view.time:
                    self.fight_on(ship, view)
                    continue
                del self.fights[ship["id"]]            # over, or the ship is wanted elsewhere
            order = ship.get("order") or ""
            idle = order.startswith(("Hold", "No orders", "Follow")) and not doing.startswith(("Docked", "Engaging"))
            if told is None and order.startswith(("Hold", "No orders")) and self.idle_work and not danger:
                self.start_work(ship, view)
                continue
            if told not in (None, "follow") or not idle or not danger or self.idle_work in ("mine", "trade"):
                continue  # it has work of its own, or was told to stay out of it
            if self.player_hit == view.time and view.me:
                if not self.order(ship, "protect", view, view.me, "reflex"):
                    self.escorting.add(ship["id"])
                    self.count("covered")
                    self.speak("cover", ship)
            elif ship["id"] in hit:
                refused = self.order(ship, "attack", view, danger[0], "reflex")
                if not refused and not self.counted:
                    self.count("fights")
                    self.counted = True
                if not refused and self.setup.get("picks_targets"):
                    self.fights[ship["id"]] = {"target": danger[0]["id"], "ask": self.ask_target(ship, view), "since": view.time}

        if self.escorting and view.time - (self.player_hit or 0) > QUIET_SECONDS and view.me and not view.danger(view.me):
            for i in list(self.escorting):
                self.order(led[i], "follow", view, view.me, "reflex")
            self.escorting.clear()

    def ask_target(self, ship, view):
        """Asks the model whom to attack, in the background. None when there is nothing to choose."""
        enemies = [(d, t) for d, t in view.near(ship, view.enemies) if d <= DANGER_KM]
        return self.worker.submit(self.brain.choose_target, ship, enemies) if len(enemies) > 1 else None

    def fight_on(self, ship, view):
        """One step of a fight in which the model picks the targets. It is asked once when the fight begins and once for every
        new target, never in between: a ship that keeps changing its mind hits nobody."""
        fight, near = self.fights[ship["id"]], {t["id"]: t for t in view.danger(ship)}
        lost, pick = fight["target"] not in near, None
        if lost and fight["target"] is not None:
            fight.update(target=None, ask=self.ask_target(ship, view), since=view.time)
        if fight["ask"] and fight["ask"].done():
            try:
                pick = near.get(fight["ask"].result())
            except (OSError, ValueError, KeyError) as problem:
                self.squad.note(self.setup["name"], "failed", f"choosing a target: {problem}")
            fight["ask"] = None
        elif fight["ask"] and view.time - fight["since"] > PICK_SECONDS:
            fight["ask"] = None                        # too slow: that choice is about a fight that has moved on
        if lost and not pick and not fight["ask"]:
            pick = next(iter(near.values()))
        if pick and pick["id"] != fight["target"]:
            if self.order(ship, "attack", view, pick, "reflex"):
                del self.fights[ship["id"]]
            else:
                fight["target"] = pick["id"]

    def start_work(self, ship, view):
        """What the role does with a ship that nobody has given an order."""
        work = self.idle_work
        if work == "trade" and view.may_spend <= 0:
            self.status = "Waits for money: raise What they may spend on the game's AI companions page"
            return
        self.status = "In the game"
        if work == "protect":
            view.me and self.order(ship, "protect", view, view.me, "reflex")
        else:
            self.order(ship, work, view, why="reflex")

    def come_back(self, ship, view):
        if ship.get("hull", 100) < 80 and view.may_spend > 0:
            if not self.order(ship, "repair", view, why="reflex"):
                self.fled.discard(ship["id"])
                self.standing[ship["id"]] = "repair"
                return
        work = self.standing.get(ship["id"]) or self.idle_work
        if work in ("mine", "trade"):
            if not self.order(ship, "resume", view, why="reflex"):
                self.fled.discard(ship["id"])
                self.speak("work", ship)
        elif view.me and not self.order(ship, "protect" if self.idle_work == "protect" else "follow", view, view.me, "reflex"):
            self.fled.discard(ship["id"])
            self.speak("back", ship)

    # --- what the player says: the model, in the background so that reflexes never wait for it -------------------

    def listen(self, event, view):
        text, me = event["text"], self.setup["name"]
        if event.get("to") == "you":
            self.squad.talking_to = (me, time.monotonic())
            sure = True
        else:
            who, when = self.squad.talking_to
            lately = who if time.monotonic() - when < TALKING_SECONDS else None
            sure = whose(text, me, view.crew(me, self.helper), event.get("if_unclear"), lately)
        if not sure:
            return
        self.squad.heard(event.get("line"), text)
        pages = self.look_up(text) if self.helper else None
        self.thinking.append((self.worker.submit(self.think, text, view, sure, pages), text, sure, time.perf_counter()))

    def persona(self):
        """This pilot's settings, with the words from the game's own personality box added."""
        return dict(self.setup, instructions=f"{instructions(self.setup)} {self.wishes}".strip(), sounds=sounds(self.setup.get("personality")))

    def think(self, text, view, sure=True, pages=None):
        """-> (orders, spoken answer or None)"""
        if pages is not None:
            return [], self.brain.explain(self.persona(), pages, text) if pages else "The handbook has nothing on that. Try other words."
        if self.setup.get("memory"):
            if sure != "part" and (note := told(text, self.setup["name"])):
                kept = self.memory("add", note)
                return [], (line(self.setup.get("personality"), "noted") if kept else
                            "I can't remember any more. Let me forget something first." if kept is False else "I can't write that down right now.")
            if asks(text):
                return ([], None) if sure == "part" else ([("all", "talk", None)], self.talk(text, view))
        found = understand(text, view.names(), self.brain.pick, self.setup["name"])
        if sure == "part" and not all(do in TOGETHER for _, do, _ in found):
            return [], None                                # not an order for all of us: the one it was meant for takes it
        talk = self.talk(text, view) if all(do == "talk" for _, do, _ in found) else None
        return found, talk

    def talk(self, text, view):
        if not self.setup.get("memory"):
            return self.brain.chat(self.persona(), view.facts(), text)
        now = time.monotonic()
        lately = [(said, answer) for at, said, answer in self.lately if now - at < LATELY_SECONDS]
        answer = self.brain.chat(self.persona(), view.facts(), text, self.memory("recall", text) or "", lately)
        if answer:
            self.lately = [*self.lately, (now, text, answer)][-LATELY:]
        return answer

    SMALL = set("a an and the is are was i me my do does did can could would should to of in on for at with it its this that how what where why when "
                "which who there here please tell show explain mean means get go make have has you your from about need want use work works".split())

    def look_up(self, question):
        """The two handbook pages that fit a question best. Runs in the watch, because it uses the link."""
        asked = [w for w in words(re.sub(rf"^\W*{re.escape(self.setup['name'])}\b", "", question, flags=re.I)) if w not in self.SMALL]
        pages = {}
        for word in asked[:4]:
            for page in self.link.call("handbook", search=word).get("pages") or []:
                pages.setdefault(page["title"], page)

        def fit(p):
            title, text = words(p["title"]), words(p["text"])
            return sum(3 * any(t.startswith(w[:5]) for t in title) + any(t.startswith(w[:5]) for t in text) for w in asked) + 1 / len(title)     # the page about just that wins
        return sorted(pages.values(), key=fit, reverse=True)[:2]

    def light(self, answer):
        """Lights the menu page that the helper's answer names, on the player's screen."""
        page = next((k for k, title in self.menu.items() if re.search(rf"\b{re.escape(title)}\b", answer)), None)
        if page:
            try:
                self.link.call("show", page=page)
            except Released:
                raise
            except LinkError as problem:
                self.squad.note(self.setup["name"], "failed", str(problem))

    def answer(self, view):
        """Carries out what the model has made of the oldest line, once it is ready."""
        while self.thinking and self.thinking[0][0].done():
            future, text, sure, start = self.thinking.pop(0)
            try:
                found, talk = future.result()
            except (OSError, urllib.error.URLError, ValueError, KeyError) as problem:
                self.squad.note(self.setup["name"], "failed", str(problem))
                self.say("Say again? You broke up.")
                continue
            self.squad.record({"heard": text, "by": self.setup["name"], "found": found, "talk": talk,
                               "seconds": round(time.perf_counter() - start, 2), "model": self.brain.name})
            if talk:
                self.say(talk)
                if self.helper:
                    self.light(talk)
            elif found and not view.led and sure == "all" and view.others:
                continue                                       # one of many, and with nothing to do it with
            elif found:
                self.say(" ".join(self.carry_out(who, do, target, view) for who, do, target in found if do != "talk"))

    def carry_out(self, who, do, target, view):
        if do == "refuse":
            return "Sorry, that's not something I can do."
        ships = [s for s in view.led if who == "all" or s["name"] == who]
        if not ships:
            return "I have no ship to do that. Entrust one to me first."
        done, problems, called = [], [], ""
        for ship in ships:
            thing = self.find(do, target, ship, view)
            if thing is None and do in ("follow", "protect", "attack", "dock"):
                problems.append((ship["name"], {"attack": "no enemy in reach", "dock": "no station here"}.get(do, "I can't see your ship")))
                continue
            problem = self.order(ship, do, view, thing)
            if problem:
                problems.append((ship["name"], reason(problem)))
                continue
            done.append(ship["name"])
            self.count("orders")
            called = "you" if thing and thing["id"] == view.me.get("id") else (thing or {}).get("name", "")
            self.standing[ship["id"]] = do
            if do == "resume":                    # back to what the role does by itself
                self.standing.pop(ship["id"])
            self.fled.discard(ship["id"])
            self.escorting.discard(ship["id"])
        answer = ""
        if done:
            answer = f"{' and '.join(dict.fromkeys(done)) if len(done) < 3 else 'All ships'} {DONE[do].format(t=called)}."
        for why in dict.fromkeys(w for _, w in problems):
            answer += f" {' and '.join(n for n, w in problems if w == why)} can't {do}: {why}."
        return answer.strip()

    def find(self, do, target, ship, view):
        if do == "follow":
            return view.me or None
        if do == "protect":
            return next((s for s in view.led if s["name"] == target), None) or view.me or None
        if do in ("attack", "dock"):
            near = [t for _, t in view.near(ship, view.enemies if do == "attack" else view.stations)]
            return next((t for t in near if t["name"] == target), near[0] if near else None)
        return None
