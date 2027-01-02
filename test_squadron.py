"""Checks without the game or a model: python test_squadron.py"""
import concurrent.futures, hashlib, http.server, json, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path

import engine, models, squadron
from link import LinkError
from orders import understand
from jobs import Jobs
from pilots import Pilot, View, whose

ME = {"id": 1, "name": "Wayfarer", "x": 0, "y": 0, "z": 0, "sector": 5, "sector_name": "Here", "hull": 100, "shield": 100}


def state(at, ship=None, enemies=1, spend=0):
    led = {"id": 2, "name": "Lancer", "x": 1, "y": 0, "z": 0, "sector": 5, "hull": 100, "armor": 100, "shield": 100,
           "doing": "Following", "order": "Follow me", **(ship or {})}
    foes = [{"id": 10 + i, "name": f"Raider {i}", "stance": "hostile", "x": 2 + i, "y": 0, "z": 0} for i in range(enemies)]
    return View({"time": at, "player_ship": ME, "led_ships": [led], "player": {"you_may_spend": spend},
                 "places": [{"sector": {"id": 5}, "ships": foes, "stations": []}]})


class Link:
    def __init__(self, refuse=()):
        self.orders, self.refuse = [], refuse

    def call(self, tool, **args):
        if tool == "order":
            self.orders.append(args["order"])
            if args["order"] in self.refuse:
                raise LinkError("no")
        return {}


class Squad:
    talking_to = (None, 0)

    def note(self, *_):
        pass


def pilot(role="wingman", refuse=()):
    p = Pilot({"name": "RED", "role": role, "model": None, "instructions": ""}, Squad(), None)
    p.link = Link(refuse)
    return p


class OwnLlama(unittest.TestCase):
    def test_finds_a_build_from_what_the_player_types(self):
        with tempfile.TemporaryDirectory() as folder:
            built = Path(folder) / "llama.cpp" / "build" / "bin" / "Release"
            built.mkdir(parents=True)
            exe = built / engine.SERVER
            exe.write_bytes(b"")
            top = Path(folder) / "llama.cpp"
            for typed in (str(exe), f'"{exe}"', str(built), str(top), f"  {top}  "):
                self.assertEqual(Path(engine.server_in(typed)), exe, typed)
            self.assertEqual(Path(engine.find_server(str(top))), exe)

    def test_takes_nothing_else_for_it(self):
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder) / "calc.exe"
            other.write_bytes(b"")
            for typed in ("", None, str(other), folder, "\\\\server\\share\\llama-server.exe"):
                self.assertIsNone(engine.server_in(typed), typed)

    def test_the_setting_is_checked_and_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            squad = squadron.Squad(Path(folder) / "s.json")
            with self.assertRaises(ValueError):
                squad.change({"server": folder})
            (Path(folder) / engine.SERVER).write_bytes(b"")
            squad.change({"server": folder})
            self.assertEqual(squadron.Squad(Path(folder) / "s.json").settings["server"], folder)


class Reflexes(unittest.TestCase):
    def test_retreat_and_return(self):
        p = pilot()
        p.reflexes(state(10, {"shield": 0, "armor": 30}), [])
        p.reflexes(state(12, {"shield": 90, "armor": 30}), [])            # enemy still near: stays away
        self.assertEqual(p.link.orders, ["retreat"])
        p.reflexes(state(60, {"shield": 90, "armor": 30}, 0), [])
        self.assertEqual(p.link.orders, ["retreat", "follow"])

    def test_repairs_first_when_allowed_to_spend(self):
        p = pilot()
        p.reflexes(state(10, {"shield": 0, "hull": 50}), [])
        p.reflexes(state(60, {"shield": 90, "hull": 50}, 0, spend=5000), [])
        self.assertEqual(p.link.orders, ["retreat", "repair"])

    def test_covers_player_then_follows_again(self):
        p = pilot()
        p.reflexes(state(10), [{"event": "player_under_fire"}])
        p.reflexes(state(20, {"order": "Protect"}, 0), [])
        self.assertEqual(p.link.orders, ["protect"])
        p.reflexes(state(50, {"order": "Protect"}, 0), [])
        self.assertEqual(p.link.orders, ["protect", "follow"])

    def test_told_to_hold_stays_out(self):
        p = pilot()
        p.standing[2] = "hold"
        p.reflexes(state(10, {"order": "Hold position"}), [{"event": "player_under_fire"}])
        self.assertEqual(p.link.orders, [])

    def test_miner_works_flees_and_goes_back(self):
        p = pilot("miner")
        p.reflexes(state(10, {"order": "Hold position", "doing": "Holding"}, 0), [])
        p.reflexes(state(20, {"order": "Auto mining", "doing": "Mining"}), [{"event": "under_fire", "ship": 2}])
        p.reflexes(state(60, {"order": "Retreat"}, 0), [])
        self.assertEqual(p.link.orders, ["auto_mine", "retreat", "continue"])

    def test_miner_told_to_hold_does_not_mine(self):
        p = pilot("miner")
        p.standing[2] = "hold"
        p.reflexes(state(10, {"order": "Hold position"}, 0), [])
        self.assertEqual(p.link.orders, [])

    def test_trader_waits_for_money(self):
        p = pilot("trader")
        p.reflexes(state(10, {"order": "Hold position"}, 0), [])
        self.assertEqual(p.link.orders, [])
        p.reflexes(state(12, {"order": "Hold position"}, 0, spend=100), [])
        self.assertEqual(p.link.orders, ["auto_trade"])

    def test_guard_protects_unasked(self):
        p = pilot("guard")
        p.reflexes(state(10, {"order": "Hold position"}, 0), [])
        self.assertEqual(p.link.orders, ["protect"])

    def test_refused_work_is_not_asked_every_moment(self):
        p = pilot("miner", ["auto_mine"])
        for t in (10, 12, 14):
            p.reflexes(state(t, {"order": "Hold position"}, 0), [])
        self.assertEqual(p.link.orders, ["auto_mine"])


class PicksTargets(unittest.TestCase):
    """The option in which the model chooses whom a wingman attacks."""

    def setUp(self):
        self.p = pilot()
        self.p.setup["picks_targets"] = True
        self.asked, self.choices, self.targets = [], [], []
        outer = self

        class Worker:
            def submit(self, fn, ship, enemies):
                outer.asked.append([t["id"] for _, t in enemies])
                outer.choices.append(concurrent.futures.Future())
                return outer.choices[-1]
        self.p.worker, self.p.brain = Worker(), type("Brain", (), {"choose_target": None})()
        call = self.p.link.call

        def noted(tool, **args):
            if tool == "order" and args["order"] == "attack":
                self.targets.append(args["target"])
            return call(tool, **args)
        self.p.link.call = noted

    def step(self, at, enemies=3, gone=(), hit=False, **ship):
        view = state(at, {"order": "Attack", **ship}, enemies)
        view.enemies = [e for e in view.enemies if e["id"] not in gone]
        self.p.reflexes(view, [{"event": "under_fire", "ship": 2}] if hit else [])

    def begin(self, enemies=3):
        self.step(10, enemies, hit=True, order="Follow me")

    def test_shoots_back_at_once_then_takes_the_models_choice(self):
        self.begin()
        self.assertEqual((self.targets, self.asked), ([10], [[10, 11, 12]]))
        self.choices[0].set_result(12)
        self.step(12)
        self.assertEqual(self.targets, [10, 12])

    def test_is_asked_once_for_each_target(self):
        self.begin()
        self.choices[0].set_result(10)
        for at in (12, 14, 16):
            self.step(at)
        self.assertEqual((self.targets, len(self.asked)), ([10], 1))

    def test_goes_on_to_the_next_until_none_is_near(self):
        self.begin()
        self.choices[0].set_result(10)
        self.step(12)
        self.step(14, gone=[10])
        self.assertEqual(self.asked[1], [11, 12])
        self.choices[1].set_result(12)
        self.step(16, gone=[10])
        self.step(18, gone=[10, 12])                      # one left: nothing to choose
        self.assertEqual((self.targets, len(self.asked)), ([10, 12, 11], 2))
        self.step(20, gone=[10, 11, 12])
        self.assertEqual(self.p.fights, {})

    def test_a_slow_or_broken_model_does_not_stop_the_fight(self):
        for broken in (False, True):
            with self.subTest(broken=broken):
                self.setUp()
                self.begin()
                self.choices[0].set_result(10)
                self.step(12)
                self.step(14, gone=[10])
                if broken:
                    self.choices[1].set_exception(ValueError("nonsense"))
                self.step(22, gone=[10])
                self.assertEqual(self.targets, [10, 11])

    def test_a_choice_that_is_gone_is_not_attacked(self):
        self.begin()
        self.choices[0].set_result(12)
        self.step(12, gone=[12])
        self.assertEqual(self.targets, [10])

    def test_breaks_off_and_obeys_as_before(self):
        self.begin()
        self.step(12, shield=0, armor=30)
        self.assertEqual((self.p.link.orders[-1], self.p.fights), ("retreat", {}))
        self.setUp()
        self.begin()
        self.p.standing[2] = "hold"
        self.choices[0].set_result(12)
        self.step(12, order="Hold position")
        self.assertEqual((self.targets, self.p.fights), ([10], {}))

    def test_covering_the_player_comes_first(self):
        self.begin()
        view = state(12, {"order": "Follow me"}, 3)
        self.p.reflexes(view, [{"event": "player_under_fire"}])
        self.assertEqual((self.p.link.orders[-1], self.p.fights), ("protect", {}))

    def test_off_by_default(self):
        self.p.setup.pop("picks_targets")
        self.begin()
        self.assertEqual((self.targets, self.asked, self.p.fights), ([10], [], {}))

    def test_the_model_answers_with_a_number_from_the_list(self):
        brain = engine.Engine.__new__(engine.Engine)
        seen = []
        brain._ask = lambda messages, most, place, grammar: seen.append((messages[1]["content"], grammar)) or "2"
        enemies = [(1.0, {"id": 50, "class": "Reaper", "hull": 100, "shield": 100}), (2.5, {"id": 51, "class": "Reaper", "hull": 20, "shield": 0})]
        self.assertEqual(brain.choose_target({"class": "Lancer", "hull": 90}, enemies), 51)
        self.assertIn("2: Reaper, shield 0%, hull 20%, 2.5 km away", seen[0][0])
        self.assertEqual(seen[0][1], 'root ::= "1" | "2"')
        brain._ask = lambda *_: "7"
        with self.assertRaises(ValueError):
            brain.choose_target({"class": "Lancer"}, enemies)


class MissionCrew(unittest.TestCase):
    OFFERS = [{"id": 0, "title": "A", "kind": "Delivery", "difficulty": "Easy", "board": 7, "reward_credits": 5, "ship_can_fly_it": True},
              {"id": 1, "title": "Destroy the band in Home", "kind": "Combat", "difficulty": "Normal", "board": 7, "reward_credits": 9, "ship_can_fly_it": True},
              {"id": 2, "title": "C", "kind": "Combat", "difficulty": "Hard", "board": 7, "reward_credits": 99, "ship_can_fly_it": True},
              {"id": 3, "title": "D", "kind": "Supply", "difficulty": "Easy", "board": 7, "reward_credits": 99, "ship_can_fly_it": True},
              {"id": 4, "title": "E", "kind": "Combat", "difficulty": "Easy", "board": 7, "reward_credits": 99, "ship_can_fly_it": False}]

    def setUp(self):
        self.orders, self.said, self.active, self.brain = [], [], [], True
        board = lambda: {"brain": self.brain, "missions": {"active": self.active, "slots_free": 5, "boards": [{"station": 7, "sector": 5}], "offers": self.OFFERS}}
        self.jobs = Jobs(lambda **a: self.orders.append(a), board, self.said.append)
        self.look = lambda time, ships, here="Home": self.jobs.look(time, ships, here)

    def ship(self, order="Hold position", i=1, **more):
        return {"id": i, "name": "Lancer", "order": order, "sector": 5, "hull": 100, **more}

    def test_takes_the_best_job_it_can_do_with_an_idle_ship(self):
        ships = [self.ship("Auto-trade"), self.ship("Protect · Wayfarer", 2), self.ship("Dock and wait · Fab", 3, doing="Docked at Fab"), self.ship(i=4)]
        self.look(10, ships)
        self.assertEqual(self.orders, [])                        # just seen idle: it may be between two orders
        self.look(30, ships)
        self.assertEqual(self.orders, [{"order": "take_mission", "id": 1, "ship": 4}])

    def test_flies_where_the_job_leads(self):
        self.active = [{"id": 0, "flown_by": "you, with Lancer", "ship": 1, "waits_for_its_briefing_at": 7, "objective": "Dock", "where": {"station": 7}},
                       {"id": 9, "flown_by": "the player", "ship": 2, "objective": "Pip", "where": {}}]
        self.look(10, [])
        self.look(20, [])
        self.active[0] = {"id": 0, "flown_by": "you, with Lancer", "ship": 1, "objective": "Deliver", "where": {"station": 8}}
        self.look(30, [])
        self.assertEqual(self.orders, [{"order": "dock", "ship": 1, "station": 7}, {"order": "fly_mission", "id": 0}])

    def test_goes_for_the_target_once_it_is_in_the_sector(self):
        self.active = [{"id": 3, "flown_by": "you, with Lancer", "ship": 1, "objective": "Destroy", "where": {"kind": "point", "sector": 5}, "targets_left": [{"ship": 70, "sector": 5}]}]
        self.look(10, [self.ship(sector=4)])
        self.look(20, [self.ship()])
        self.assertEqual(self.orders, [{"order": "fly_mission", "id": 3}, {"order": "attack", "ship": 1, "target": 70}])

    def test_flies_to_a_board_that_has_a_job(self):
        ships = [self.ship(sector=4), self.ship(i=2, sector=4)]
        for t in (10, 40, 50):
            self.look(t, ships)
        self.assertEqual(self.orders, [{"order": "fly_to", "ship": 1, "sector": 5}])      # one ship for one board
        self.look(200, [self.ship("Fly to · Home", doing="On station")])
        self.assertEqual(self.orders[-1], {"order": "take_mission", "id": 1, "ship": 1})

    def test_next_job_right_after_the_last(self):
        self.look(10, [self.ship()])
        self.look(40, [self.ship()])
        self.look(50, [self.ship("Fly here · Home", doing="On station")])
        self.look(60, [self.ship("Fly here · Home", i=2, doing="On station")])       # sent there by somebody else
        self.assertEqual([o["order"] for o in self.orders], ["take_mission", "take_mission"])

    def test_leaves_fights_elsewhere_to_the_player(self):
        self.look(10, [self.ship()], "Away")
        self.look(40, [self.ship()], "Away")
        self.assertEqual(self.orders, [{"order": "take_mission", "id": 0, "ship": 1}])

    def test_nothing_without_brain(self):
        self.brain = False
        self.look(10, [self.ship()])
        self.look(40, [self.ship()])
        self.assertEqual(self.orders, [])

    def test_counts_what_is_done(self):
        self.jobs.news([{"event": "mission", "id": 0, "title": "A", "state": "done", "what": "The mission is done: 13,000 Cr"}])
        self.assertEqual((self.jobs.done, self.jobs.earned), (1, 13000))


class WhoseLine(unittest.TestCase):
    CREW = {"BLUE": {"helper": False, "leads": ["Kestrel"]}, "NOVA": {"helper": True, "leads": []}, "RED": {"helper": False, "leads": ["Lancer"]}}

    def takers(self, text, unclear="RED", lately=None):
        return {n for n in self.CREW if whose(text, n, self.CREW, "you" if n == unclear else unclear, lately)}

    def sure(self, text, unclear="RED"):
        return {n for n in self.CREW if whose(text, n, self.CREW, "you" if n == unclear else unclear) is True}

    def test_all(self):
        self.assertEqual(self.takers("Everyone, follow me"), {"RED", "BLUE"})
        self.assertEqual(self.takers("form up on me"), {"RED", "BLUE"})
        self.assertEqual(self.sure("form up on me"), {"RED"})

    def test_misheard_name_ship_and_question(self):
        self.assertEqual(self.takers("Blew, hold here"), {"BLUE"})
        self.assertEqual(self.takers("Kestrel, dock"), {"BLUE"})
        self.assertEqual(self.takers("where can I sell my ore?"), {"NOVA"})
        self.assertEqual(self.takers("how are you holding up?", lately="BLUE"), {"BLUE"})

    def test_somebody_always_answers(self):
        for text in ("hm", "stop", "what is that?", "dock at the outpost"):
            for unclear in ("RED", "BLUE", "NOVA", None):
                self.assertTrue(self.takers(text, unclear), (text, unclear))


class Sentences(unittest.TestCase):
    STATUS = {"ships": ["Lancer", "Kestrel"], "enemies": ["RJK Reaper 7"], "stations": ["Rest Outpost"]}

    def test_split(self):
        said = []
        found = understand("RED, Lancer cover me and Kestrel stay", self.STATUS, lambda s: said.append(s) or "protect")
        self.assertEqual(([f[0] for f in found], said), (["Lancer", "Kestrel"], ["cover me", "stay"]))

    def test_how_asks(self):
        self.assertEqual(understand("RED, how is your ship?", self.STATUS, lambda s: "repair")[0][1], "talk")
        self.assertEqual(understand("how about you follow me", self.STATUS, lambda s: "follow")[0][1], "follow")


def reading(total=32, free=20, game=None, vtotal=16, vused=2):
    return {"game": game, "ram": {"total": total, "free": free, "models": 0}, "vram": {"total": vtotal, "used": vused, "models": 0}}


class Advice(unittest.TestCase):
    def pick(self, *a, device="cpu", seen=None, tested=None, **k):
        rows = [dict(r, here=False) for r in models.listing(tested) if r["repo"]]
        a = models.recommend(reading(*a, **k), seen or {}, rows, device)
        return a["pick"], a["fits"]

    def test_roomy_and_small(self):
        self.assertEqual(self.pick(32, 20)[0], "qwen3.5-4b")
        self.assertEqual(self.pick(32, 20)[1]["qwen3.5-2b"], "now")
        self.assertEqual(self.pick(32, 9)[1]["qwen3.5-2b"], "close")
        self.assertEqual(self.pick(16, 9)[0], "qwen3.5-0.8b")
        self.assertIsNone(self.pick(8, 4)[0])

    def test_the_running_game_is_not_counted_twice(self):
        self.assertEqual(self.pick(32, 4, game={"ram": 8.0, "vram": 4.0})[1]["qwen3.5-2b"], "now")

    def test_own_measurement_counts(self):
        self.assertEqual(self.pick(32, 25, tested={"Qwen3.5-0.8B-Q8_0.gguf": {"right": 40, "of": 40, "seconds": 0.1}})[0], "qwen3.5-0.8b")

    def test_full_card(self):
        self.assertEqual(self.pick(32, 20, vused=14, device="gpu")[1]["qwen3.5-2b"], "close")


class Fetching(unittest.TestCase):
    DATA = bytes(range(256)) * 4000

    def setUp(self):
        data, self.asked = self.DATA, []

        class Files(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(page):
                start = int((page.headers.get("Range") or "bytes=0-")[6:-1])
                self.asked.append(start)
                page.send_response(206 if start else 200)
                page.send_header("Content-Length", str(len(data) - start))
                page.end_headers()
                page.wfile.write(data[start:])
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.folder = tempfile.TemporaryDirectory()
        self.model = {"id": "x", "repo": "a/b", "file": "x.gguf", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.folder.cleanup()

    def fetch(self, **change):
        d = models.Download({**self.model, **change}, f"http://127.0.0.1:{self.server.server_port}", self.folder.name)
        d.run()
        return d

    def test_goes_on_where_it_stopped(self):
        (Path(self.folder.name) / "x.gguf.part").write_bytes(self.DATA[:1000])
        d = self.fetch()
        self.assertTrue(d.finished, d.error)
        self.assertEqual(self.asked, [1000])
        self.assertEqual((Path(self.folder.name) / "x.gguf").read_bytes(), self.DATA)

    def test_wrong_file_is_thrown_away(self):
        d = self.fetch(sha256="0" * 64)
        self.assertFalse(d.finished)
        self.assertEqual(list(Path(self.folder.name).iterdir()), [])


class PageRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.squad = squadron.Squad(Path(cls.folder.name) / "s.json")
        cls.squad.reading = cls.squad.gauge.read()
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), None)
        cls.port = cls.server.server_port
        cls.server.RequestHandlerClass = squadron.handler(cls.squad, cls.port)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.folder.cleanup()

    def ask(self, path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data, headers), timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_other_websites_are_refused(self):
        self.assertEqual(self.ask("/api/state")[0], 200)
        self.assertEqual(self.ask("/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("/api/fly", {"on": True})[0], 403)
        self.assertEqual(self.ask("/../squadron.py")[0], 404)

    def test_settings_are_checked_and_kept(self):
        ok = {"X-Squadron": "1"}
        red = {"name": "RED", "role": "guard", "instructions": "Be brief."}
        self.assertEqual(self.ask("/api/settings", {"pilots": [red, dict(red, name="red ")]}, **ok)[0], 400)
        self.assertEqual(self.ask("/api/settings", {"pilots": [dict(red, role="king")]}, **ok)[0], 400)
        self.assertEqual(self.ask("/api/settings", {"pilots": [red], "phrases": [["tally ho", "attack"], ["x", "nonsense"]]}, **ok)[0], 200)
        again = squadron.Squad(Path(self.folder.name) / "s.json").settings
        self.assertEqual((again["pilots"][0]["role"], again["phrases"]), ("guard", [["tally ho", "attack"]]))


if __name__ == "__main__":
    unittest.main()
