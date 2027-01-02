"""What a pilot remembers between flights: a few things you told it, and a short count of every flight. Plain code writes it, never the
model, so nothing made up gets in. It only ever reaches the model as facts for talking: no order and no reflex reads it."""
import datetime, re, sqlite3, threading, time
from pathlib import Path

NOTES, NOTE_LONG = 20, 160       # things told, per pilot
FLIGHTS = 10                     # flights kept one by one; older ones are added up
SECTORS = 6                      # names of places kept per flight
SAME_FLIGHT = 30 * 60            # seconds: a pilot back sooner than this goes on with its last flight
RECALL = 700                     # letters that go to the model at most, so that answers stay quick on a processor
COUNTED = {"orders": ("carried out {n} order", "s"), "fights": ("fought back {n} time", "s"), "covered": ("covered the player {n} time", "s"),
           "fled": ("broke off hurt {n} time", "s"), "jobs": ("finished {n} job", "s")}
TABLES = """
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, pilot TEXT NOT NULL, at REAL NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS flights(id INTEGER PRIMARY KEY, pilot TEXT NOT NULL, began REAL NOT NULL, ended REAL NOT NULL, sectors TEXT NOT NULL,
  orders INTEGER NOT NULL, fights INTEGER NOT NULL, covered INTEGER NOT NULL, fled INTEGER NOT NULL, jobs INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS before(pilot TEXT PRIMARY KEY, flights INTEGER NOT NULL,
  orders INTEGER NOT NULL, fights INTEGER NOT NULL, covered INTEGER NOT NULL, fled INTEGER NOT NULL, jobs INTEGER NOT NULL);
"""
TOLD = re.compile(r"^\W*(?:please\s+)?(?:remember|don't forget|do not forget|keep in mind)\b:?\s+(?:that\s+|this\s*[:,]?\s+)?(?!to\b|when\b|me\b|how\b|what\b|us\b|the time\b)(.{3,})$", re.I)
CALL_ME = re.compile(r"^\W*(?:please\s+)?(call me\s+(?!back\b|when\b|if\b|a\b|later\b)[\w' -]{2,30}|my name is\s+[\w' -]{2,30})\W*$", re.I)
ASKED = re.compile(r"\b(?:do|can|did) (?:you|ya)(?: still)? (?:remember|recall|know my name)\b|\bwhat do you (?:remember|recall|know about me)\b|\bwhat(?:'s| is) my name\b|^\W*remember (?:when|me|how|us|the time)\b", re.I)

FLOWN = re.compile(r"\b(flew|flown|flights?|yesterday|last time|earlier|together|been through)\b", re.I)
NAME = re.compile(r"\bmy name\b|\bwho am i\b", re.I)
SMALL = set("about again also been before call called could does doing done down from good have here just know like long more much name need nice over player ready "
            "really recall remember ship ships some still talk tell than thank thanks that their them then there these they thing things this time today very want well "
            "were what when where which will with would your you're flew times".split())


def matter(text):
    """The words of a line that say what it is about, cut short so that 'fights' and 'fighting' are one."""
    return {w[:5] for w in re.findall(r"[^\W_]{4,}", text.lower()) if w not in SMALL}


def without_name(text, name):
    return re.sub(rf"^\W*{re.escape(name)}\b[\s,.:!]*", "", text, flags=re.I)


def told(text, name):
    """What the player asks the pilot to remember, or None."""
    text = " ".join(without_name(text, name).split())
    match = CALL_ME.match(text) or TOLD.match(text)
    return match and match[1].strip().rstrip(".!")[:NOTE_LONG].strip() or None


def asks(text):
    """A question about the past, which is talk and never an order."""
    return bool(ASKED.search(text))


def counts(row):
    """'fought back 3 times and broke off hurt once'"""
    parts = []
    for key, (words, plural) in COUNTED.items():
        if n := row[key]:
            parts.append(words.format(n=n) + plural * (n > 1))
    text = ", ".join(parts)
    return " and ".join(text.rsplit(", ", 1))


def day(at, now):
    days = (datetime.date.fromtimestamp(now) - datetime.date.fromtimestamp(at)).days
    return "today" if days == 0 else "yesterday" if days == 1 else time.strftime("%d %B %Y", time.localtime(at)).lstrip("0")


def flight_line(row, now):
    places = [p for p in row["sectors"].split("\n") if p]
    did = counts(row)
    return f"{day(row['began'], now).capitalize()}: flew with the player" + (f" in {', '.join(places)}" if places else "") + (f"; {did}" if did else "") + "."


class Memory:
    """One file for the squadron. A pilot is known by its name. Every call may raise sqlite3.Error."""

    def __init__(self, path):
        self.path, self.lock, self.db = Path(path), threading.RLock(), None

    def _open(self):
        if not self.db:
            db = sqlite3.connect(self.path, timeout=2, check_same_thread=False)
            try:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA secure_delete=ON")        # what you erase is gone from the file, too
                db.executescript(TABLES)
            except sqlite3.Error:
                db.close()
                raise
            self.db = db
        return self.db

    def _rows(self, sql, *args):
        with self.lock:
            return self._open().execute(sql, args).fetchall()

    # --- things you told it ------------------------------------------------------------------------------------

    def add(self, pilot, text, now=None):
        """-> False if it has no room left. Nothing you told it is pushed out silently."""
        text = " ".join(str(text).split())[:NOTE_LONG]
        if not text:
            return False
        with self.lock, self._open() as db:
            have = [r["text"].lower() for r in db.execute("SELECT text FROM notes WHERE pilot=?", (pilot.lower(),))]
            if text.lower() in have:
                return True
            if len(have) >= NOTES:
                return False
            db.execute("INSERT INTO notes(pilot, at, text) VALUES(?,?,?)", (pilot.lower(), now or time.time(), text))
            return True

    def notes(self, pilot):
        return [dict(r) for r in self._rows("SELECT id, text FROM notes WHERE pilot=? ORDER BY id DESC", pilot.lower())]

    # --- flights -----------------------------------------------------------------------------------------------

    def begin(self, pilot, now=None):
        """-> the flight to count in: a new one, or the last if the pilot was away for a moment only"""
        now = now or time.time()
        last = self._rows("SELECT * FROM flights WHERE pilot=? ORDER BY id DESC LIMIT 1", pilot.lower())
        if last and 0 <= now - last[0]["ended"] < SAME_FLIGHT:
            return {**dict(last[0]), "sectors": [p for p in last[0]["sectors"].split("\n") if p]}
        return {"id": None, "began": now, "sectors": [], **dict.fromkeys(COUNTED, 0)}

    def keep(self, pilot, flight, now=None):
        """Writes the flight down and adds up the ones that are too old to keep one by one."""
        name, now = pilot.lower(), now or time.time()
        values = [now, "\n".join(flight["sectors"]), *(flight[k] for k in COUNTED)]
        with self.lock, self._open() as db:
            done = flight["id"] and db.execute(f"UPDATE flights SET ended=?, sectors=?, {', '.join(f'{k}=?' for k in COUNTED)} WHERE id=? AND pilot=?",
                                               (*values, flight["id"], name)).rowcount
            if flight["id"] and not done:
                return False                                 # erased meanwhile: it stays erased
            if not done:
                flight["id"] = db.execute(f"INSERT INTO flights(pilot, began, ended, sectors, {', '.join(COUNTED)}) VALUES(?,?,?,?{',?' * len(COUNTED)})",
                                          (name, flight["began"], *values)).lastrowid
            for old in db.execute("SELECT * FROM flights WHERE pilot=? ORDER BY id DESC LIMIT -1 OFFSET ?", (name, FLIGHTS)).fetchall():
                db.execute(f"INSERT INTO before VALUES(?,1{',?' * len(COUNTED)}) ON CONFLICT(pilot) DO UPDATE SET flights=flights+1, "
                           + ", ".join(f"{k}={k}+excluded.{k}" for k in COUNTED), (name, *(old[k] for k in COUNTED)))
                db.execute("DELETE FROM flights WHERE id=?", (old["id"],))
        return True

    def flights(self, pilot, now=None):
        """One line a flight, newest first, and one for all the older ones."""
        now = now or time.time()
        lines = [flight_line(r, now) for r in self._rows("SELECT * FROM flights WHERE pilot=? ORDER BY id DESC", pilot.lower())]
        for r in self._rows("SELECT * FROM before WHERE pilot=?", pilot.lower()):
            did = counts(r)
            lines.append(f"Before that: {r['flights']} flight{'s' * (r['flights'] > 1)}" + (f"; {did}" if did else "") + ".")
        return lines

    # --- for the model and for the page ------------------------------------------------------------------------

    def recall(self, pilot, text, now=None):
        """What belongs to the player's words, within RECALL letters. Small talk brings up nothing but the player's name: a small model
        works everything it is given into its answer, and then makes up the rest."""
        asked, past = matter(text), asks(text)
        notes = [n["text"] for n in self.notes(pilot)]
        named = [n for n in notes if CALL_ME.match(n)][:1]
        others = [n for n in notes if n not in named]
        rest = sorted((n for n in others if asked & matter(n)), key=lambda n: len(asked & matter(n)), reverse=True)
        flights = self.flights(pilot, now)
        flown = [f for f in flights if asked & matter(f.split(";")[0])]          # a day or a place
        if not flown and FLOWN.search(text):
            flown = flights
        if past and not rest and not flown and not NAME.search(text):            # "what do you remember?"
            rest, flown = others, flights
        lines = [f'The player told you: "{n}"' for n in named + rest[:5]] + flown[:2]
        if flown and len(flights) > 2:
            lines.append(f"You have flown with the player {self.count(pilot)} times.")
        out = ""
        for line in lines:
            if len(out) + len(line) + 1 <= RECALL:
                out += line + "\n"
        return out.strip()

    def count(self, pilot):
        name = pilot.lower()
        return self._rows("SELECT (SELECT COUNT(*) FROM flights WHERE pilot=?) + COALESCE((SELECT flights FROM before WHERE pilot=?), 0) AS n", name, name)[0]["n"]

    def page(self, pilot):
        return {"notes": self.notes(pilot), "flights": self.flights(pilot)}

    def forget(self, pilot, note=None):
        """One thing you told it, or everything it knows."""
        name = pilot.lower()
        with self.lock, self._open() as db:
            if note is not None:
                db.execute("DELETE FROM notes WHERE pilot=? AND id=?", (name, int(note)))
                return
            for table in ("notes", "flights", "before"):
                db.execute(f"DELETE FROM {table} WHERE pilot=?", (name,))

    def rename(self, old, new):
        """The memories go with the pilot, unless the new name has some of its own."""
        old, new = old.lower(), new.lower()
        with self.lock, self._open() as db:
            taken = any(db.execute(f"SELECT 1 FROM {t} WHERE pilot=? LIMIT 1", (new,)).fetchone() for t in ("notes", "flights", "before"))
            if old != new and not taken:
                for table in ("notes", "flights", "before"):
                    db.execute(f"UPDATE {table} SET pilot=? WHERE pilot=?", (new, old))

    def close(self):
        with self.lock:
            if self.db:
                self.db.close()
                self.db = None
