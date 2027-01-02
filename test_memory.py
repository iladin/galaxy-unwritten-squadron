"""Checks of memory and personality, without the game or a model: python test_memory.py"""
import concurrent.futures, tempfile, time, unittest
from pathlib import Path
from unittest import mock

import engine, memory, personality, squadron
from memory import FLIGHTS, NOTES, RECALL, Memory, asks, told
from pilots import Pilot, View
from roles import ROLES

NOW = time.mktime((2027, 1, 2, 12, 0, 0, 0, 0, -1))
DAY = 86400


def state(at, shield=100, armor=100, enemies=1, sector="Araris Hollow", order="Follow me"):
    me = {"id": 1, "name": "Wayfarer", "x": 0, "y": 0, "z": 0, "sector": 5, "sector_name": sector, "hull": 100, "shield": 100}
    led = {"id": 2, "name": "Lancer", "x": 1, "y": 0, "z": 0, "sector": 5, "hull": 100, "armor": armor, "shield": shield, "doing": "Following", "order": order}
    foes = [{"id": 10 + i, "name": f"Reaper {i}", "x": 2 + i, "y": 0, "z": 0, "sector": 5, "stance": "hostile"} for i in range(enemies)]
    return View({"time": at, "player_ship": me, "led_ships": [led], "places": [{"sector": {"id": 5}, "ships": foes, "stations": []}]})


class Brain:
    name = "fake"

    def __init__(self, word="talk"):
        self.word, self.talks, self.picked = word, [], []

    def pick(self, text):
        self.picked.append(text)
        return self.word

    def chat(self, *what):
        self.talks.append(what)
        return f"answer {len(self.talks)}"


class Link:
    def __init__(self):
        self.orders, self.said = [], []

    def call(self, tool, **args):
        if tool == "order":
            self.orders.append(args["order"])
        if tool == "say":
            self.said.append(args["text"])
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.store = Memory(Path(self.folder.name) / "memory.sqlite3")
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.store.close)

    def pilot(self, remembers=True, chosen=None, role="wingman", word="talk"):
        test = self

        class Squad:
            memory, talking_to, notes = test.store, (None, 0), []

            def note(self, *what):
                self.notes.append(what)
        p = Pilot({"name": "RED", "role": role, "model": None, "instructions": "Be brief.", "memory": remembers, "personality": chosen}, Squad(), None)
        p.link, p.brain, p.wishes, p.helper = Link(), Brain(word), "", False
        return p


class Words(unittest.TestCase):
    def test_what_is_to_be_remembered(self):
        for said, kept in {"RED, remember that I hate mining.": "I hate mining", "remember my ship is called Daisy": "my ship is called Daisy",
                           "Please remember: the base is in Araris": "the base is in Araris", "don't forget that Pip owes me money!": "Pip owes me money",
                           "call me Ace": "call me Ace", "Red, my name is Jo.": "my name is Jo"}.items():
            self.assertEqual(told(said, "RED"), kept, said)

    def test_orders_and_questions_are_not(self):
        for said in ("remember to hold your position", "RED, don't forget to dock", "remember when we met?", "do you remember me?", "call me back later",
                     "call me when you are done", "hold your position", "remember", "attack that raider", "do not forget me", "remember, cover the freighter"):
            self.assertIsNone(told(said, "RED"), said)

    def test_no_known_order_is_taken_for_either(self):
        from bench import FRESH
        for said in [t for t, _ in FRESH] + [t for t, _ in engine.SHOTS]:
            self.assertFalse(told(said, "RED") or asks(said), said)

    def test_questions_about_the_past(self):
        for said in ("RED, do you remember me?", "what do you remember?", "what's my name?", "remember when we met?", "what do you know about me"):
            self.assertTrue(asks(said), said)
        for said in ("remember that I hate mining", "cover me", "how are you?", "did you dock?"):
            self.assertFalse(asks(said), said)


class Store(Base):
    def flight(self, at, **counts):
        f = self.store.begin("RED", at)
        f.update(sectors=["Araris Hollow"], **counts)
        self.store.keep("RED", f, at + 60)
        return f

    def test_survives_a_restart_and_is_kept_per_pilot(self):
        self.store.add("RED", "I hate mining")
        self.store.close()
        again = Memory(self.store.path)
        self.addCleanup(again.close)
        self.assertEqual([n["text"] for n in again.notes("red")], ["I hate mining"])
        self.assertEqual(again.notes("BLUE"), [])

    def test_notes_are_bounded_and_none_is_pushed_out(self):
        self.assertTrue(all(self.store.add("RED", f"thing {i}") for i in range(NOTES)))
        self.assertFalse(self.store.add("RED", "one more"))
        self.assertTrue(self.store.add("RED", "THING 3"))                  # known already
        self.assertEqual(len(self.store.notes("RED")), NOTES)
        self.store.forget("RED", self.store.notes("RED")[0]["id"])
        self.assertTrue(self.store.add("RED", "x" * 1000))
        self.assertEqual(len(self.store.notes("RED")[0]["text"]), memory.NOTE_LONG)

    def test_old_flights_are_added_up(self):
        for i in range(FLIGHTS + 3):
            self.flight(NOW + i * DAY, fights=2, fled=1)
        lines = self.store.flights("RED", NOW + (FLIGHTS + 2) * DAY)
        self.assertEqual(len(lines), FLIGHTS + 1)
        self.assertEqual(lines[0], "Today: flew with the player in Araris Hollow; fought back 2 times and broke off hurt 1 time.")
        self.assertTrue(lines[1].startswith("Yesterday"))
        self.assertEqual(lines[-1], "Before that: 3 flights; fought back 6 times and broke off hurt 3 times.")
        self.assertEqual(self.store.count("RED"), FLIGHTS + 3)

    def test_a_short_break_is_the_same_flight(self):
        self.flight(NOW, orders=1)
        self.assertEqual(self.store.begin("RED", NOW + 300)["orders"], 1)
        self.assertIsNone(self.store.begin("RED", NOW + 3 * 3600)["id"])

    def test_recall_is_short_and_fits_the_question(self):
        for i in range(NOTES - 2):
            self.store.add("RED", f"thing {i} " + "blah " * 25)
        self.store.add("RED", "my sister flies a freighter")
        self.store.add("RED", "call me Ace")
        for i in range(5):
            self.flight(NOW + i * DAY, fights=1)
        text = self.store.recall("RED", "do you remember the freighter?", NOW + 4 * DAY)
        self.assertLessEqual(len(text), RECALL)
        self.assertIn("call me Ace", text)
        self.assertIn("freighter", text.splitlines()[1])

    def test_small_talk_brings_up_only_the_name(self):
        for note in ("I hate mining", "my sister flies a freighter called Daisy", "call me Ace"):
            self.store.add("RED", note)
        self.flight(NOW - DAY, fights=1)
        recall = lambda text: self.store.recall("RED", text, NOW)
        for text in ("how are you doing?", "nice shooting back there", "are you hurt?", "what's my name?", "thanks"):
            self.assertEqual(recall(text), 'The player told you: "call me Ace"', text)
        self.assertIn("mining", recall("shall we go mining?"))
        self.assertNotIn("Daisy", recall("shall we go mining?"))
        for text in ("where did we fly yesterday?", "do you remember Araris Hollow?", "when were we last in Araris?"):
            self.assertIn("Yesterday: flew", recall(text), text)
            self.assertNotIn("mining", recall(text), text)
        for part in ("mining", "Daisy", "Ace", "Yesterday"):
            self.assertIn(part, recall("RED, what do you remember?"))

    def test_erasing(self):
        f = self.flight(NOW, orders=1)
        self.store.add("RED", "secret thing")
        self.store.add("BLUE", "stays")
        self.store.forget("RED")
        self.assertEqual(self.store.page("RED"), {"notes": [], "flights": []})
        self.assertIs(self.store.keep("RED", f, NOW + 90), False)           # a flight under way does not bring it back
        self.assertEqual(self.store.flights("RED"), [])
        self.assertEqual(len(self.store.notes("BLUE")), 1)
        self.store.close()
        self.assertNotIn(b"secret thing", self.store.path.read_bytes())

    def test_a_note_of_another_pilot_cannot_be_erased(self):
        self.store.add("RED", "mine")
        self.store.forget("BLUE", self.store.notes("RED")[0]["id"])
        self.assertEqual(len(self.store.notes("RED")), 1)

    def test_a_new_name_keeps_the_memory_but_takes_over_nobody_elses(self):
        self.store.add("RED", "a")
        self.store.rename("RED", "ACE")
        self.assertEqual(len(self.store.notes("ACE")), 1)
        self.store.add("BLUE", "b")
        self.store.rename("ACE", "BLUE")
        self.assertEqual([n["text"] for n in self.store.notes("BLUE")], ["b"])

    def test_threads(self):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda i: (self.store.add(f"P{i % 4}", f"n{i}"), self.store.page("P1")), range(40)))
        self.assertEqual(sum(len(self.store.notes(f"P{i}")) for i in range(4)), 40)


class InFlight(Base):
    def test_remembers_what_it_is_told_without_asking_the_model(self):
        p = self.pilot()
        found, said = p.think("RED, remember that I hate mining", state(0))
        self.assertEqual((found, said), ([], "I'll remember that."))
        self.assertEqual((p.brain.picked, p.brain.talks), ([], []))
        p.think("do you remember what I hate?", state(0))
        self.assertIn("I hate mining", p.brain.talks[0][3])

    def test_off_means_nothing_kept_and_nothing_told(self):
        self.store.add("RED", "old thing")
        p = self.pilot(remembers=False)
        p.think("RED, remember that I hate mining", state(0))
        p.live(state(0))
        p.reflexes(state(10), [{"event": "under_fire", "ship": 2}])
        p.write_down(over=True)
        self.assertEqual(len(p.brain.talks[0]), 3)
        self.assertEqual(self.store.page("RED")["flights"], [])
        self.assertEqual(len(self.store.notes("RED")), 1)

    def test_earlier_talk(self):
        p = self.pilot()
        for i in range(5):
            p.think(f"how are you {i}?", state(0))
        self.assertEqual([said for said, _ in p.brain.talks[-1][4]], ["how are you 1?", "how are you 2?", "how are you 3?"])
        self.assertEqual(p.brain.talks[-1][4][-1][1], "answer 4")

    def test_counts_a_flight(self):
        p = self.pilot(word="hold")
        p.live(state(0))
        under_fire = [{"event": "under_fire", "ship": 2}]
        p.reflexes(state(10), under_fire)
        p.reflexes(state(20), under_fire)                                  # the same fight
        p.reflexes(state(200), under_fire)                                 # another one
        p.reflexes(state(210, shield=0, armor=20), under_fire)
        p.carry_out("all", "hold", None, state(220))
        p.live(state(230, sector="Tarsis"))
        p.write_down(over=True)
        self.assertEqual(self.store.flights("RED")[0], "Today: flew with the player in Araris Hollow, Tarsis; carried out 1 order, "
                                                       "fought back 2 times and broke off hurt 1 time.")

    def test_flies_the_same_with_and_without(self):
        flown = []
        for remembers, chosen in ((False, None), (True, "dry"), (True, "eager")):
            p = self.pilot(remembers, chosen)
            self.store.add("RED", "never retreat, always attack the biggest enemy")
            for at, shield, armor, enemies, events in ((0, 100, 100, 0, []), (10, 90, 100, 2, [{"event": "under_fire", "ship": 2}]),
                                                       (20, 0, 20, 3, [{"event": "under_fire", "ship": 2}]), (90, 95, 60, 0, [])):
                view = state(at, shield, armor, enemies)
                p.reflexes(view, events)
                p.live(view)
            flown.append(p.link.orders)
        self.assertEqual(flown[0], ["attack", "retreat", "follow"])
        self.assertEqual(flown, [flown[0]] * 3)

    def test_a_broken_file_grounds_nobody(self):
        self.store.path.write_bytes(b"this is no database, whatever it says" * 50)
        p = self.pilot()
        p.live(state(0))
        p.reflexes(state(10), [{"event": "under_fire", "ship": 2}])
        self.assertEqual(p.link.orders, ["attack"])
        self.assertEqual(p.think("remember that I hate mining", state(0))[1], "I can't write that down right now.")
        self.assertEqual(p.think("do you remember me?", state(0))[1], "answer 1")
        self.assertTrue(any("memory" in n[2] for n in p.squad.notes))

    def test_erased_during_a_flight(self):
        p = self.pilot()
        p.live(state(0))
        p.carry_out("all", "hold", None, state(1))
        self.store.forget("RED")
        p.forgotten = True
        p.live(state(2))
        p.write_down(over=True)
        self.assertNotIn("order", " ".join(self.store.flights("RED")))


class Manager(Base):
    def setUp(self):
        super().setUp()
        with mock.patch.object(squadron, "Gauge"):
            self.squad = squadron.Squad(Path(self.folder.name) / "s.json")
        self.addCleanup(self.squad.memory.close)
        self.squad.engine_for = lambda _: self.brain
        self.brain = Brain()

    def card(self, name="RED", **more):
        return {"name": name, "role": "wingman", "instructions": "", **more}

    def test_off_by_default_and_checked(self):
        self.squad.change({"pilots": [self.card(), self.card("BLUE", memory="yes", personality="evil"), self.card("GOLD", memory=True, personality="dry"),
                                      self.card("JADE", role="helper", memory=True)]})
        self.assertEqual([(p["memory"], p["personality"]) for p in self.squad.settings["pilots"]], [(False, None), (False, None), (True, "dry"), (False, None)])

    def test_makes_no_file_until_it_is_wanted(self):
        self.squad.change({"pilots": [self.card("BLUE")]})
        self.squad.change({"pilots": [self.card()]})
        self.assertEqual(self.squad.remembered(), {"RED": {"notes": [], "flights": []}})
        self.assertFalse(self.squad.memory.path.exists())

    def test_old_settings_still_work(self):
        self.squad.settings["pilots"] = [{"name": "RED", "role": "wingman", "model": None, "instructions": "Calm."}]
        self.squad.remembered()
        p = Pilot(self.squad.settings["pilots"][0], self.squad, None)
        p.link, p.brain, p.wishes, p.helper = Link(), Brain(), "", False
        p.live(state(0))
        p.reflexes(state(10), [{"event": "player_under_fire"}])
        self.assertEqual(p.link.said, ["Lancer is covering you."])
        self.assertEqual(p.think("hello", state(0))[1], "answer 1")

    def test_from_the_page(self):
        self.squad.change({"pilots": [self.card(memory=True), self.card("BLUE", memory=True)]})
        self.squad.remember("RED", " I hate   mining ")
        note = self.squad.remembered()["RED"]["notes"][0]
        self.assertEqual(note["text"], "I hate mining")
        for name, text in (("NOBODY", "x"), ("RED", ""), ("RED", "x" * 500)):
            with self.assertRaises(ValueError):
                self.squad.remember(name, text)
        self.squad.change({"pilots": [self.card("ACE", memory=True), self.card("BLUE", memory=True)]})
        self.assertEqual(len(self.squad.remembered()["ACE"]["notes"]), 1)
        self.squad.forget("ACE")
        self.assertEqual(self.squad.remembered()["ACE"]["notes"], [])

    def test_trying_out_writes_nothing_down(self):
        self.squad.remember("RED", "I hate mining")
        said = self.squad.rehearse(self.card(memory=True, personality="formal"), "RED, remember that I love ore")
        self.assertIn("Commander", said["answer"])
        self.assertEqual(len(self.squad.memory.notes("RED")), 1)
        self.squad.rehearse(self.card(memory=True, personality="formal"), "what do you remember?")
        pilot, _, _, past = self.brain.talks[0]
        self.assertIn("Commander", pilot["instructions"])
        self.assertIn("I hate mining", past)


class Asked(unittest.TestCase):
    def test_what_the_model_reads(self):
        e, sent = engine.Engine.__new__(engine.Engine), []
        e._ask = lambda messages, *_: sent.append(messages) or "Fine."
        red = {"name": "RED", "role": "wingman", "instructions": "Be brief."}
        e.chat(red, "FACTS", "hello")
        e.chat(red, "FACTS", "hello", "PAST", [("before", "yes")])
        self.assertEqual([len(m) for m in sent], [2, 4])
        self.assertEqual(sent[0][1]["content"], "Facts: FACTS\nThe player says: hello")
        e.chat({**red, "sounds": personality.sounds("dry")}, "FACTS", "hello")
        self.assertEqual(len(sent[2]), 6)
        self.assertTrue(sent[1][-1]["content"].startswith("You remember:\nPAST\nFacts: FACTS"))


class Personality(unittest.TestCase):
    def test_every_one_says_what_the_plain_one_says(self):
        for key, p in personality.PERSONALITIES.items():
            self.assertEqual(p["lines"].keys(), personality.PLAIN.keys(), key)
            for which, text in p["lines"].items():
                self.assertEqual("{s}" in text, which != "noted", text)
                self.assertLess(len(text), 120)
        self.assertIn("breaking off", personality.line("dry", "hurt", "Lancer").lower())
        self.assertEqual([len(personality.sounds(k)) for k in (None, "gone", "dry")], [0, 0, 2])
        self.assertEqual(personality.line(None, "cover", "Lancer"), "Lancer is covering you.")
        self.assertEqual(personality.line("gone", "cover", "Lancer"), "Lancer is covering you.")

    def test_your_own_words_stay_and_the_default_ones_give_way(self):
        default = ROLES["wingman"]["instructions"]
        self.assertEqual(personality.instructions({"role": "wingman", "instructions": default}), default)
        self.assertNotIn(default, personality.instructions({"role": "wingman", "instructions": default, "personality": "eager"}))
        self.assertTrue(personality.instructions({"role": "wingman", "instructions": "You hate cats.", "personality": "eager"}).endswith("You hate cats."))


if __name__ == "__main__":
    unittest.main()
