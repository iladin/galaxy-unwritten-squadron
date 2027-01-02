"""Squadron: runs local AI pilots for Galaxy Unwritten. Start it, then use the page it opens in your browser."""
import argparse, collections, copy, json, os, sqlite3, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import models
import spaceceo
from engine import DO, Engine, find_server, measure, server_in
from gauge import Gauge
from link import LinkError, PilotLink, find_game, game_version, legacy_tool
from memory import NOTE_LONG, Memory, asks, told
from orders import understand
from personality import PERSONALITIES, instructions, line, sounds
from pilots import Pilot
from roles import ROLES

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / "squadron.json"
MEMORY = "memory.sqlite3"         # beside the settings
# Start with the four names proposed by the game.
NAMES = ["RED", "BLUE", "GREEN", "GOLD", "NOVA", "ECHO", "JADE", "SKY"]
DEFAULT = {"model": None, "device": "cpu", "threads": None, "server": "", "phrases": [], "seen": {}, "tested": {},
           "pilots": [{"name": "RED", "role": "wingman", "model": None, "instructions": ROLES["wingman"]["instructions"]}]}


class Squad:
    def __init__(self, settings=SETTINGS, link=PilotLink):
        self.path, self.open_link = settings, link
        self.lock = threading.RLock()
        self.settings = copy.deepcopy(DEFAULT)
        try:
            self.settings.update(json.loads(settings.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.memory = Memory(settings.parent / MEMORY)
        self.gauge, self.reading = Gauge(), None
        self.used = 0.0          # when an engine was last asked for
        self.engines, self.loading = {}, threading.Lock()     # model file -> Engine
        self.pilots, self.flying = {}, False
        self.radio = collections.deque(maxlen=200)
        self.count = 0
        self.lines = collections.deque(maxlen=20)
        self.talking_to = (None, 0.0)
        self.download, self.testing = None, None
        self.seats, self.game_says = [], "Looking for the game"
        self.record_file = None
        self.ending = threading.Event()
        self.folder = find_game()
        self.version = game_version(self.folder) if self.folder else None

    # --- settings ----------------------------------------------------------------------------------------------

    def save(self):
        with self.lock:
            part = self.path.with_suffix(".part")
            part.write_text(json.dumps(self.settings, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(part, self.path)

    def change(self, new):
        """Takes over what the page sends, checked. Pilots in the air get their new words at once."""
        with self.lock:
            s = self.settings
            before = (s["model"], s["device"], s["threads"], s["server"])
            if "server" in new:
                text = str(new["server"] or "").strip()[:500]
                if text and not server_in(text):
                    raise ValueError("No llama-server.exe there. Give the file itself, or the folder you unpacked or built llama.cpp in.")
                s["server"] = text
            if "pilots" in new:
                pilots, names = [], set()
                if len(new["pilots"]) > 8:
                    raise ValueError("Squadron has room for eight pilots.")
                for p in new["pilots"]:
                    name = " ".join(str(p.get("name", "")).split())[:20]
                    if not name:
                        raise ValueError("Every pilot needs a name.")
                    if name.lower() in names:
                        raise ValueError(f"Two pilots are called {name}. The game needs different names.")
                    if p.get("role") not in ROLES:
                        raise ValueError(f"{name} has no role.")
                    names.add(name.lower())
                    pilots.append({"name": name, "role": p["role"], "enabled": p.get("enabled", True) is not False,
                                   "picks_targets": p["role"] == "wingman" and p.get("picks_targets") is True,
                                   "personality": p["personality"] if p.get("personality") in PERSONALITIES else None, "memory": p["role"] != "helper" and p.get("memory") is True,
                                   "model": p.get("model") or None, "instructions": str(p.get("instructions", ""))[:1500]})
                self.follow_names([p["name"] for p in s["pilots"]], [p["name"] for p in pilots])
                s["pilots"] = pilots
            if "phrases" in new:
                s["phrases"] = [[str(t)[:120], o] for t, o in new["phrases"][:60] if str(t).strip() and o in DO]
            if "model" in new:
                s["model"] = new["model"] or None
            if new.get("device") in ("cpu", "gpu"):
                s["device"] = new["device"]
            if "threads" in new:
                s["threads"] = max(1, min(int(new["threads"]), self.gauge.threads)) if new["threads"] else None
            self.save()
            for engine in self.engines.values():
                threading.Thread(target=engine.teach, args=(s["phrases"],), daemon=True).start()
            if self.flying and before != (s["model"], s["device"], s["threads"], s["server"]):
                threading.Thread(target=lambda: (self.fly(False), self.fly(True)), daemon=True).start()     # everybody changes the model
            elif self.flying:
                self.line_up()
            elif before != (s["model"], s["device"], s["threads"], s["server"]):
                threading.Thread(target=self.close_engines, daemon=True).start()

    def follow_names(self, old, new):
        """One pilot with a new name in the same place keeps what it remembers."""
        changed = [(a, b) for a, b in zip(old, new) if a != b]
        if len(old) == len(new) and len(changed) == 1 and self.memory.path.exists():
            try:
                self.memory.rename(*changed[0])
            except sqlite3.Error as problem:
                self.note(changed[0][1], "failed", f"memory: {problem}")

    def remembered(self):
        """What the page shows under each pilot."""
        out = {}
        for p in self.settings["pilots"]:
            try:
                # no file is made before somebody switches a memory on
                out[p["name"]] = self.memory.page(p["name"]) if p.get("memory") or self.memory.path.exists() else {"notes": [], "flights": []}
            except sqlite3.Error as problem:
                out[p["name"]] = {"notes": [], "flights": [], "problem": str(problem)}
        return out

    def known(self, name):
        if name not in [p["name"] for p in self.settings["pilots"]]:
            raise ValueError("There is no such pilot.")
        return name

    def remember(self, name, text):
        text = " ".join(str(text).split())
        if not text or len(text) > NOTE_LONG:
            raise ValueError(f"Write something of up to {NOTE_LONG} letters.")
        try:
            if not self.memory.add(self.known(name), text):
                raise ValueError(f"{name} cannot remember any more. Let it forget something first.")
        except sqlite3.Error as problem:
            raise RuntimeError(f"The memory could not be written: {problem}") from None

    def forget(self, name, note=None):
        try:
            self.memory.forget(self.known(name), note)
        except sqlite3.Error as problem:
            raise RuntimeError(f"The memory could not be changed: {problem}") from None
        if note is None and name in self.pilots:
            self.pilots[name].forgotten = True

    def available_seats(self):
        names = {p["name"].lower() for p in self.settings["pilots"]}
        return [{"name": seat["name"], "helper": bool(seat.get("helper"))} for seat in self.seats
                if seat.get("free_to_take") and seat["name"].lower() not in names]

    def next_name(self):
        used = {p["name"].lower() for p in self.settings["pilots"] + self.seats}
        candidates = NAMES + [f"PILOT {i}" for i in range(1, len(used) + 2)]
        return next(name for name in candidates if name.lower() not in used)

    def ceo_plan(self):
        pilots = self.settings["pilots"]
        odile = next((p for p in pilots if p["name"].lower() == "odile"), None)
        if odile and odile["role"] != "missions":
            return {"problem": "ODILE already has another role. Rename that pilot or choose Mission crew on their card."}
        if not odile and any(seat["name"].lower() == "odile" and seat.get("helper") for seat in self.seats):
            return {"problem": "ODILE is a helper in the game. Switch to a companion for mission duty."}
        add = [] if odile else [{"name": "ODILE", "role": "missions"}]
        if not any(p["role"] == "wingman" for p in pilots):
            name = next((seat["name"] for seat in self.available_seats()
                         if not seat["helper"] and seat["name"].lower() != "odile"), None)
            add.append({"name": name or self.next_name(), "role": "wingman"})
        if len(pilots) + len(add) > 8:
            return {"problem": f"Make room for {len(add)} more pilots to add this crew."}
        return {"add": add}

    def add_pilots(self, request):
        """Append under the roster lock, checking the seats again before accepting a shortcut."""
        with self.lock:
            if request.get("preset") == "ceo":
                plan = self.ceo_plan()
                if "problem" in plan:
                    raise ValueError(plan["problem"])
                add = plan["add"]
                if request.get("preview") != add:
                    raise ValueError("The available pilots changed. Check the new crew and try again.")
            else:
                role = request["role"]
                name = " ".join(str(request.get("name") or "").split()) or self.next_name()
                if role not in ROLES or len(name) > 20:
                    raise ValueError("Choose a role and a pilot name of up to 20 characters.")
                if request.get("seat") and {"name": name, "helper": role == "helper"} not in self.available_seats():
                    raise ValueError("That companion is no longer available. Check AI companions in the game.")
                add = [{"name": name, "role": role}]
            if add:
                pilots = self.settings["pilots"] + [dict(p, model=None, instructions=ROLES[p["role"]]["instructions"]) for p in add]
                self.change({"pilots": pilots})
            return {"added": [p["name"] for p in add]}

    def threads(self):
        """Half the processor's cores, six at most: more does not make a small model faster, and the game needs the rest."""
        return self.settings["threads"] or max(2, min(6, self.gauge.threads // 4))

    # --- models ------------------------------------------------------------------------------------------------

    def rows(self):
        return models.listing(self.settings["tested"])

    def advice(self, rows):
        return models.recommend(self.reading, self.settings["seen"], rows, self.settings["device"])

    def model_file(self, wanted=None):
        """The file a pilot uses: its own choice, else the squadron's, else the recommended one that is here, else any that is."""
        rows = self.rows()
        by_id = {r["id"]: r for r in rows}
        advice = self.advice(rows) if self.reading else {"pick": None}
        here = sorted((r for r in rows if r["here"]), key=lambda r: -(r["points"] or 0))
        for i in (wanted, self.settings["model"], advice["pick"]):
            if i in by_id and by_id[i]["here"]:
                return by_id[i]["file"]
        return here[0]["file"] if here else None

    def engine_for(self, wanted):
        """The shared engine with that model; the first pilot to ask loads it."""
        with self.loading:
            file = self.model_file(wanted)
            if not file:
                raise RuntimeError("No model yet: download one first")
            engine = self.engines.get(file)
            self.used = time.monotonic()
            if engine and engine.alive():
                return engine
            self.note(None, "loading", file)
            engine = Engine(models.installed()[file], self.threads(), self.settings["device"], self.settings["server"])
            engine.teach(self.settings["phrases"])
            self.engines[file] = engine
            engine.pick("radio check")       # reads the long prompt now, not at your first order
            return engine

    def close_engines(self, keep=()):
        with self.loading:
            for file in [f for f in self.engines if f not in keep]:
                self.engines.pop(file).close()

    # --- flying ------------------------------------------------------------------------------------------------

    def line_up(self):
        """Pilots as in the settings: new ones start, changed ones go on with the change, the others stop."""
        wanted = {p["name"]: p for p in self.settings["pilots"] if p.get("enabled", True)}
        for name in [n for n, p in self.pilots.items() if n not in wanted or p.setup["role"] != wanted[n]["role"]
                     or p.setup["model"] != wanted[n]["model"]]:
            self.pilots.pop(name).stop.set()
        for name, setup in wanted.items():
            if name in self.pilots:
                self.pilots[name].setup = dict(setup)
            else:
                self.pilots[name] = Pilot(dict(setup), self, self.open_link)
                self.pilots[name].start()

    def fly(self, on):
        with self.lock:
            self.flying = bool(on)
            if on:
                if not self.record_file:
                    (HERE / "recordings").mkdir(exist_ok=True)
                    self.record_file = open(HERE / "recordings" / time.strftime("%Y%m%d-%H%M%S.jsonl"), "w", encoding="utf-8")
                self.line_up()
                return
            leaving = list(self.pilots.values())
            self.pilots = {}
        for p in leaving:
            p.stop.set()
        for p in leaving:
            p.join(8)
        self.close_engines()

    # --- what the pilots call ----------------------------------------------------------------------------------

    def note(self, who, kind, text):
        self.count += 1
        self.radio.append({"n": self.count, "at": time.strftime("%H:%M:%S"), "who": who, "kind": kind, "text": text})

    def heard(self, line, text):
        """Every pilot hears every line; it is written down once."""
        if (line, text) not in self.lines:
            self.lines.append((line, text))
            self.note("You", "said", text)

    def record(self, what):
        if self.record_file:
            self.record_file.write(json.dumps({"at": round(time.time(), 2), **what}, ensure_ascii=False) + "\n")
            self.record_file.flush()

    # --- the watch over the PC and the game ---------------------------------------------------------------------

    def ours(self):
        return [e.proc.pid for e in list(self.engines.values())]

    def watch(self):
        link, saved = None, time.monotonic()
        while not self.ending.is_set():
            try:
                self.reading = self.gauge.read(self.ours())
                if not self.flying and self.engines and time.monotonic() - self.used > 120:
                    self.close_engines()             # tried out and forgotten: give the memory back
                if game := self.reading["game"]:
                    seen = self.settings["seen"]
                    for k in ("ram", "vram"):
                        if game[k] > seen.get(k, 0):
                            seen[k] = game[k]
                    if time.monotonic() - saved > 60:
                        saved = time.monotonic()
                        self.save()
                    link = link or self.open_link()
                    self.seats = link.call("pilots").get("pilots") or []
                    self.game_says = ""
                else:
                    self.seats, self.game_says = [], "The game is not running."
                    if link:
                        link.close()
                        link = None
            except LinkError as problem:
                self.seats = []
                self.game_says = "No companion waits in the game yet, or no game is loaded." if "wants an AI" in str(problem) else str(problem)
                if link:
                    link.close()
                    link = None
            except OSError as problem:
                self.game_says = str(problem)
            self.ending.wait(3)
        if link:
            link.close()

    def crew(self):
        """How far each pilot is: in the settings, on the game's page, connected, with ships."""
        seats, out = {s["name"].lower(): s for s in self.seats}, []
        configured = {p["name"].lower() for p in self.settings["pilots"]}
        for p in self.settings["pilots"]:
            pilot, seat = self.pilots.get(p["name"]), seats.get(p["name"].lower())
            wrong = seat and bool(seat.get("helper")) != (p["role"] == "helper")
            matches = [s["name"] for name, s in seats.items() if name not in configured and s.get("free_to_take")
                       and bool(s.get("helper")) == (p["role"] == "helper")]
            out.append({"name": p["name"], "matches": matches, "aboard": bool(seat), "wrong_kind": bool(wrong), "connected": bool(pilot and pilot.seated),
                        "ships": pilot.ships if pilot else [], "status": pilot.status if pilot else "Off"})
        return out

    def show(self, name, what):
        """Lights the next step on the game's own screen, through any pilot that is already connected."""
        speaker = next((p for p in self.pilots.values() if p.seated), None)
        if not speaker:
            raise ValueError("The first pilot has to be taken on board by hand. After that, Squadron can light the buttons for you.")
        helper = any(p["name"] == name and p["role"] == "helper" for p in self.settings["pilots"])
        text, note = {"board": ("+ Helper" if helper else "+ Companion", f"Press here for {name}, then check the name at the top."),
                      "ships": (name, f"Pick {name} here, tick its ships in the list and press Entrust.")}[what]
        speaker.asks.put({"page": "ai", "text": text, "note": note})

    # --- the page's buttons ------------------------------------------------------------------------------------

    def fetch(self, wanted):
        if self.download and self.download.is_alive():
            raise ValueError("A download is already running.")
        self.download = models.Download(next(m for m in models.CATALOGUE if m["id"] == wanted))
        self.download.start()

    def test(self, wanted):
        """Measures a model on this PC, with the game running or not."""
        if self.testing and not self.testing.get("over"):
            raise ValueError("A test is already running.")
        row = next(r for r in self.rows() if r["id"] == wanted and r["here"])
        self.testing = state = {"id": wanted, "done": 0, "of": 40, "error": None, "over": False}

        def work():
            engine = None
            try:
                with self.loading:                   # one model is loaded at a time
                    engine = Engine(models.installed()[row["file"]], self.threads(), self.settings["device"], self.settings["server"])
                result = measure(engine, lambda done, of: state.update(done=done, of=of))
                self.settings["tested"][row["file"]] = result
                self.save()
            except (RuntimeError, OSError, KeyError, ValueError) as problem:
                state["error"] = str(problem)
            finally:
                if engine:
                    engine.close()
                state["over"] = True
        threading.Thread(target=work, daemon=True).start()

    def rehearse(self, setup, text):
        """What a pilot would do and say, without the game: for trying out instructions."""
        if setup.get("role") not in ROLES:
            raise ValueError("Pick a role first.")
        engine = self.engine_for(setup.get("model"))
        facts = ("Your ships: Lancer: hull 82%, shield 40%, following. The player's ship: hull 100%, shield 75%. "
                 "Sector: Araris Hollow. Enemies near: RJK Reaper 7 at 4.2 km.")
        start = time.perf_counter()
        pilot = {"name": str(setup.get("name") or "RED"), "role": setup["role"], "instructions": instructions({**setup, "instructions": str(setup.get("instructions", ""))[:1500]}),
                 "sounds": sounds(setup.get("personality"))}
        if setup["role"] == "helper":
            page = {"title": "Selling Ore and Mining Drones", "text": "Sell ordinary ore on the Trade page. The Assay Office at an Outpost pays for graded ores."}
            return {"answer": engine.explain(pilot, [page], text), "orders": [], "seconds": round(time.perf_counter() - start, 2), "sample": page["title"]}
        seconds = lambda: round(time.perf_counter() - start, 2)
        past = ()
        if setup.get("memory") is True:
            if told(text, pilot["name"]):
                return {"answer": line(setup.get("personality"), "noted"), "orders": [], "seconds": seconds(), "sample": None, "only_tried": True}
            try:
                past = (self.memory.recall(pilot["name"], text),)
            except sqlite3.Error:
                pass
            if asks(text):
                return {"answer": engine.chat(pilot, facts, text, *past), "orders": [], "seconds": seconds()}
        found = understand(text, {"ships": ["Lancer"], "enemies": ["RJK Reaper 7"], "stations": ["Araris Hollow Outpost"]}, engine.pick, pilot["name"])
        talk = engine.chat(pilot, facts, text, *past) if all(do == "talk" for _, do, _ in found) else None
        return {"answer": talk, "orders": [{"ship": s, "do": d, "target": t} for s, d, t in found], "seconds": round(time.perf_counter() - start, 2)}

    def install_runner(self):
        """Opens a window of its own, where winget asks and shows what it does."""
        import subprocess
        subprocess.Popen(["cmd", "/k", "winget install ggml.llamacpp"], creationflags=subprocess.CREATE_NEW_CONSOLE)

    def state(self):
        rows = self.rows()
        return {"pc": self.reading, "version": self.version, "found_game": bool(self.folder),
                "space_ceo": spaceceo.status(self.folder), "ceo_plan": self.ceo_plan(),
                "available": self.available_seats(), "next_name": self.next_name(),
                "connection": "GU Modder" if legacy_tool(self.folder) else "Native",
                "runner": find_server(self.settings["server"]),
                "models": rows, "advice": self.advice(rows) if self.reading else None, "in_use": self.model_file() if self.reading else None,
                "settings": {k: self.settings[k] for k in ("model", "device", "server", "pilots", "phrases", "seen")}, "threads": self.threads(),
                "roles": ROLES, "personalities": {k: p["name"] for k, p in PERSONALITIES.items()}, "memories": self.remembered(), "orders": list(DO), "flying": self.flying, "crew": self.crew(), "game_says": self.game_says,
                "loaded": [e.name for e in list(self.engines.values()) if e.alive()], "radio": list(self.radio)[-60:],
                "download": self.download and self.download.status(), "test": self.testing}


PAGES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8")}


def handler(squad, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Page(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, code, body, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                         ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") not in hosts:      # another website that points its name at this PC
                return self.reply(403, {"error": "Open this page at 127.0.0.1"})
            if self.path == "/api/state":
                return self.reply(200, squad.state())
            if self.path not in PAGES:
                return self.reply(404, {"error": "Not found"})
            file, kind = PAGES[self.path]
            self.reply(200, (HERE / "ui" / file).read_bytes(), kind)

        def do_POST(self):
            # a header of our own cannot come from another website's page without asking first, and we never say yes
            if self.headers.get("Host") not in hosts or self.headers.get("X-Squadron") != "1":
                return self.reply(403, {"error": "Not allowed"})
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if size > 200_000:
                    raise ValueError("Too long")
                body = json.loads(self.rfile.read(size) or b"{}")
                actions = {"/api/space-ceo": lambda: spaceceo.install(squad.folder),
                           "/api/add-pilots": lambda: squad.add_pilots(body),
                           "/api/settings": lambda: squad.change(body), "/api/fly": lambda: squad.fly(body.get("on")),
                           "/api/download": lambda: squad.fetch(body["id"]), "/api/stop-download": lambda: squad.download and squad.download.stop.set(),
                           "/api/test": lambda: squad.test(body["id"]), "/api/show": lambda: squad.show(body["name"], body["what"]),
                           "/api/remember": lambda: squad.remember(body["name"], body["text"]), "/api/forget": lambda: squad.forget(body["name"], body.get("note")),
                           "/api/rehearse": lambda: squad.rehearse(body["pilot"], str(body["text"])[:300]), "/api/install-runner": squad.install_runner}
                if self.path not in actions:
                    return self.reply(404, {"error": "Not found"})
                self.reply(200, actions[self.path]() or {"ok": True})
            except (ValueError, KeyError, TypeError, AttributeError, StopIteration, RuntimeError, OSError) as problem:
                self.reply(400, {"error": str(problem) or "That did not work"})
    return Page


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8650)
    p.add_argument("--no-browser", action="store_true", help="do not open the page")
    args = p.parse_args()
    if os.name != "nt":
        return "Squadron needs Windows, as the game does."
    squad = Squad()
    try:
        ThreadingHTTPServer.allow_reuse_address = os.name != "nt"        # on Windows it would let two Squadrons share one port
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(squad, args.port))
    except OSError:
        return f"Port {args.port} is taken. Is Squadron already running? Then open http://127.0.0.1:{args.port}/ or start this one with --port {args.port + 1}"
    server.daemon_threads = True
    from console import on_close
    over = threading.Event()
    keep = on_close(server.shutdown, over)      # the seats in the game are given back also when the window is closed
    threading.Thread(target=squad.watch, daemon=True).start()
    print(f"Squadron is running at http://127.0.0.1:{args.port}/\nKeep this window open while you play. Close it to stop every pilot.", flush=True)
    if not args.no_browser:
        webbrowser.open(f"http://127.0.0.1:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        squad.ending.set()
        squad.fly(False)
        squad.save()
        squad.memory.close()
        over.set()
    del keep


if __name__ == "__main__":
    sys.exit(main())
