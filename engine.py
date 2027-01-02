"""One loaded model that every pilot shares. It turns sentences into orders and answers questions."""
import json, os, re, shutil, socket, statistics, subprocess, threading, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent

DO = {
    "follow": "fly with me, come here, form up, stick with me",
    "protect": "guard me or another ship: cover, defend, escort, help me",
    "attack": "shoot at one enemy (him, it, that one)",
    "clear": "destroy several or all enemies (them, these)",
    "hold": "stop, wait here, stay there, cease fire",
    "retreat": "flee, go home, back to base, get out of there",
    "dock": "land or dock at a station",
    "repair": "get repaired or fixed",
    "rearm": "get missiles, ammunition, flares",
    "patrol": "patrol or watch an area",
    "collect": "pick up loot, cargo, containers",
    "mine": "mine ore",
    "trade": "earn money by trading",
    "resume": "go on with the earlier work",
    "talk": "a question, greeting, thanks or small talk: no order in it",
    "refuse": "asks for something that is none of the above",
}
PICK = "A player in a space game talks to a wingman. Name the one order the player gives, as one word from this list:\n" + \
    "\n".join(f"{k}: {v}" for k, v in DO.items())
# Earlier talk the model sees. Fixed, so the server keeps it in its cache.
SHOTS = [
    ("form up on my wing", "follow"), ("cover me", "protect"), ("how are you holding up?", "talk"),
    ("take out that raider", "attack"), ("everybody freeze", "hold"), ("run for it!", "retreat"),
    ("shoot everything that moves", "clear"), ("set down at the trade station", "dock"), ("paint your ship blue", "refuse"),
    ("nice shooting", "talk"), ("patch up that armor", "repair"), ("fill up on torpedoes", "rearm"),
    ("sweep the sector for trouble", "patrol"), ("pick up what he dropped", "collect"), ("dig up some ore", "mine"),
    ("buy low and sell high for a while", "trade"), ("never mind, back to your job", "resume"), ("give me your ship", "refuse"),
    ("come over here", "follow"), ("stay on my tail", "follow"), ("keep them away from me", "protect"),
    ("watch over the freighter", "protect"), ("there's someone shooting at me", "protect"), ("give that one hell", "attack"),
    ("hit him with everything", "attack"), ("destroy those fighters", "clear"), ("no survivors", "clear"),
    ("don't go anywhere", "hold"), ("stand down", "hold"), ("this is hopeless, let's get away", "retreat"),
    ("you won't survive this, go", "retreat"), ("get to the shipyard and mend that damage", "repair"),
    ("you're running low on missiles", "rearm"), ("look around for enemies", "patrol"), ("protect this area", "patrol"),
    ("bring in those boxes", "collect"), ("extract something from those rocks", "mine"), ("run some cargo for profit", "trade"),
    ("do what you did before", "resume"), ("how far away is the enemy?", "talk"), ("are you hurt?", "talk"),
    ("start a war", "refuse"), ("cook me dinner", "refuse"), ("well done", "talk"),
    ("wait for me at this spot", "hold"), ("look after the miner", "protect"), ("what's your shield at?", "talk"),
    ("any hostiles nearby?", "talk"), ("kill the whole lot of them", "clear"), ("get him off my back", "protect"),
    ("run, save your skin", "retreat"), ("have someone fix that engine", "repair"),
]

CHAT = """You are {name}, {job} in a space game, talking to the player on the radio. {instructions}
Answer in one short sentence, two at most. Use only the facts given. If you don't know, say so. Never promise to do something."""
REMEMBER = "\nYou also remember earlier flights. Speak of them only when it fits, and only as they are written down. They are past, not what is happening now."
JOBS = {"wingman": "a wingman", "guard": "the player's bodyguard", "miner": "a miner of the player's company", "trader": "a trader of the player's company"}
TARGET = """You choose the target for a fighter in a space battle. The sooner an enemy is destroyed, the sooner its guns are silent, \
so the best target is usually the one with the least shield, armor and hull left. Among equals take the nearest. Answer with its number only."""
HELP = """You are {name}, who explains a space game to its player. {instructions}
Answer the question in one or two short sentences, only from the handbook pages given, with keys and names as they stand there. \
If the pages do not answer it, say that the handbook does not say."""


SERVER = "llama-server.exe" if os.name == "nt" else "llama-server"
BUILT = ("", "bin", "bin/Release", "build/bin", "build/bin/Release")     # where llama.cpp's own build puts it, from the folder you name


def server_in(text):
    """The llama-server the player means: the program itself, or the folder it was unpacked or built in. None if it is not there."""
    text = os.path.expandvars(str(text or "").strip().strip('"\'').strip())          # "Copy as path" adds quotes
    if not text or text.startswith(("\\\\", "//")):                                        # not a program from another PC
        return None
    at = Path(text).expanduser()
    if at.name.lower() == SERVER.lower():
        return str(at) if at.is_file() else None
    for sub in BUILT:
        if (at / sub / SERVER).is_file():
            return str(at / sub / SERVER)
    return None


def find_server(chosen=None):
    """llama-server: the one you named, the one in LLAMA_SERVER, on the PATH (winget puts it there), where winget links it,
    in a llama.cpp folder here, in your user folder or on C:, or Unsloth's."""
    for place in (chosen, os.environ.get("LLAMA_SERVER")):
        if path := server_in(place):
            return path
    links = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Links" / SERVER
    for path in (shutil.which("llama-server"), links):
        if path and Path(path).is_file():
            return str(path)
    for folder in (HERE / "llama.cpp", Path.home() / "llama.cpp", Path("C:/llama.cpp"), Path.home() / ".unsloth/llama.cpp"):
        if path := server_in(folder):
            return path
    return None


def sees_card(server, known={}):
    """Whether this llama.cpp can use a graphics card. Without this check it would quietly use the processor."""
    if server not in known:
        try:
            out = subprocess.run([server, "--list-devices"], capture_output=True, text=True, timeout=20,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            known[server] = bool(re.search(r"^\s*(CUDA|Vulkan|SYCL|ROCm|HIP)\d+\s*:", out.stdout + out.stderr, re.M))
        except (OSError, subprocess.TimeoutExpired):
            return False
    return known[server]


def tie_to_us(proc):
    """Windows: the server ends when this program does, however that happens. Keep the result."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32")
    k.CreateJobObjectW.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    limits = (ctypes.c_byte * 144)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; LimitFlags is at byte 16
    ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
    job = k.CreateJobObjectW(None, None)
    k.SetInformationJobObject(job, 9, limits, 144)
    k.AssignProcessToJobObject(job, int(proc._handle))
    return job


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def one_line(text, most=230):
    """A spoken line: no names in front, no quotes, no stage directions, ends at a sentence."""
    text = re.sub(r"\*[^*]*\*|\[[^\]]*\]", " ", text.strip().replace("\n", " "))
    text = re.sub(r"\s+", " ", re.sub(r"[\"“”*_#`]", "", text)).strip()
    if len(text) > most:
        end = max(text[:most].rfind(c) for c in ".?!")
        text = text[:end + 1] if end > 30 else text[:most].rsplit(" ", 1)[0] + "."
    return text


class Engine:
    """A llama-server with two places: one keeps the long prompt for orders ready, the other does the talking.
    However many pilots there are, the model is in memory once."""

    def __init__(self, path, threads=6, device="cpu", server=None):
        server = find_server(server)
        if not server:
            raise RuntimeError("The model runner (llama.cpp) is missing.")
        if not Path(path).is_file():
            raise RuntimeError(f"The model file is missing: {path}")
        if device == "gpu" and not sees_card(server):
            raise RuntimeError("This copy of llama.cpp cannot use your graphics card. Switch to the processor, or point Squadron at a build that can.")
        self.name, self.always_thinks, self.heard = Path(path).stem, None, {}
        self.lock = threading.Lock()              # one sentence is understood once, also when five pilots hear it
        self.phrases = []
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        where = ["-ngl", "99"]
        if device != "gpu":
            env["CUDA_VISIBLE_DEVICES"] = "-1"
            where = ["--device", "none", "-ngl", "0"]
        self.log_path = HERE / f"engine-{re.sub(r'[^A-Za-z0-9.-]', '_', self.name)}.log"
        self.log = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [server, "-m", str(path), "--host", "127.0.0.1", "--port", str(port), *where, "-t", str(threads),
             "-c", "8192", "-np", "2", "--no-kv-unified", "--cache-ram", "0", "--jinja"], stdout=self.log, stderr=self.log, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        self.job = tie_to_us(self.proc)
        end = time.monotonic() + 120
        while True:
            if self.proc.poll() is not None or time.monotonic() > end:
                self.close()
                raise RuntimeError(f"The model did not start. The reason is in {self.log_path.name}.")
            try:
                urllib.request.urlopen(self.url + "/health", timeout=2).close()
                break
            except (urllib.error.URLError, OSError):
                time.sleep(0.2)

    def alive(self):
        return self.proc.poll() is None

    def _post(self, path, body):
        request = urllib.request.Request(self.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as r:
            return json.load(r)

    def _ask(self, messages, max_tokens, place, grammar=None):
        body = {"temperature": 0, "cache_prompt": True, "id_slot": place, **({"grammar": grammar} if grammar else {})}
        quiet = {"messages": messages, "chat_template_kwargs": {"enable_thinking": False}}
        if self.always_thinks is None:
            self.always_thinks = self._post("/apply-template", quiet)["prompt"].rstrip().endswith("<think>")
        if self.always_thinks:  # such a model is told that it has finished thinking
            prompt = self._post("/apply-template", quiet)["prompt"].rstrip() + "\n\n</think>\n\n"
            return self._post("/completion", {**body, "prompt": prompt, "n_predict": max_tokens})["content"].strip()
        answer = self._post("/v1/chat/completions", {**body, **quiet, "max_tokens": max_tokens})
        return (answer["choices"][0]["message"].get("content") or "").strip()

    def teach(self, phrases):
        """The player's own sentences, [[sentence, order], ...]: read after the built-in ones."""
        with self.lock:
            self.phrases, self.heard = [tuple(p) for p in phrases if p[1] in DO], {}

    def pick(self, text):
        """The one order (a word of DO) in a sentence. The grammar allows nothing else."""
        with self.lock:
            if text in self.heard:
                return self.heard[text]
            messages = [{"role": "system", "content": PICK}]
            for said, word in SHOTS + self.phrases:
                messages += [{"role": "user", "content": said}, {"role": "assistant", "content": word}]
            word = self._ask(messages + [{"role": "user", "content": text}], 8, 0, "root ::= " + " | ".join(f'"{k}"' for k in DO))
            self.heard = {**dict(list(self.heard.items())[-20:]), text: word}
            return word

    def chat(self, pilot, facts, text, memory="", lately=()):
        """A short spoken answer. pilot: {name, role, instructions}; pilot may have "sounds", exchanges in its voice; memory: what it remembers, as text; lately: [(said, answered)]"""
        system = CHAT.format(name=pilot["name"], job=JOBS.get(pilot["role"], "a wingman"), instructions=pilot["instructions"].strip())
        messages = [{"role": "system", "content": system + (REMEMBER if memory else "")}]
        for said, answered in [*pilot.get("sounds", ()), *lately]:
            messages += [{"role": "user", "content": f"The player says: {said}"}, {"role": "assistant", "content": answered}]
        past = f"You remember:\n{memory}\n" if memory else ""
        return one_line(self._ask(messages + [{"role": "user", "content": f"{past}Facts: {facts}\nThe player says: {text}"}], 60, 1))

    def choose_target(self, ship, enemies):
        """Which of several enemies a ship should attack first. enemies: [(km, ship)], nearest first. -> the enemy's id"""
        def line(s, far=None):
            facts = [f"{k} {round(s[k])}%" for k in ("shield", "armor", "hull") if isinstance(s.get(k), (int, float))]
            return ", ".join([str(s.get("class") or s.get("name") or "ship"), *facts, *([f"{far:.1f} km away"] if far is not None else [])])
        enemies = enemies[:9]
        listed = "\n".join(f"{i}: {line(s, far)}" for i, (far, s) in enumerate(enemies, 1))
        number = self._ask([{"role": "system", "content": TARGET}, {"role": "user", "content": f"Your ship: {line(ship)}\nEnemies:\n{listed}"}],
                           3, 1, "root ::= " + " | ".join(f'"{i}"' for i in range(1, len(enemies) + 1)))
        if not number.isdigit() or not 1 <= int(number) <= len(enemies):
            raise ValueError("The model named no enemy from the list.")
        return enemies[int(number) - 1][1]["id"]

    def explain(self, pilot, pages, question):
        """An answer from the game's handbook. pages: [{title, text, keys}]"""
        read = "\n\n".join(f"{p['title']}\n{p['text']}" + (f"\nKeys: {'; '.join(p['keys'])}" if p.get("keys") else "") for p in pages)
        system = HELP.format(name=pilot["name"], instructions=pilot["instructions"].strip())
        return one_line(self._ask([{"role": "system", "content": system}, {"role": "user", "content": f"{read}\n\nQuestion: {question}"}], 110, 1), 500)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()


def measure(engine, progress=lambda done, of: None, show=False):
    """How many of the 40 test phrases it understands, and how fast."""
    from bench import FRESH, STATUS, plain
    from orders import understand
    engine.pick("radio check")
    times, right = [], 0
    for i, (text, good) in enumerate(FRESH):
        start = time.perf_counter()
        got = plain(understand(text, STATUS, engine.pick))
        times.append(time.perf_counter() - start)
        right += got in good
        if show and got not in good:
            print(f"  x {text!r}: {sorted(got)}")
        progress(i + 1, len(FRESH))
    return {"right": right, "of": len(FRESH), "seconds": round(statistics.median(times), 2)}
