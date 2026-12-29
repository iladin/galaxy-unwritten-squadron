"""The models worth using, which one fits this PC, and fetching it."""
import hashlib, json, os, threading, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOLDER = HERE / "models"
GB = 1024 ** 3
RUNNING = 0.4         # GB a model needs beside its file
SPARE = 1.5           # GB that should stay free, so that nothing starts to stutter
GAME_RAM, GAME_VRAM = 8.0, 6.0     # what the game is taken to need until it has been measured on this PC
WINDOWS = 5.0         # GB that Windows and a few small programs keep, however much you close

# score: orders understood out of 40 phrases that the prompt was never tuned with (bench.py), None: not measured yet
CATALOGUE = [
    {"id": "qwen3-0.6b", "name": "Qwen3 0.6B", "repo": "unsloth/Qwen3-0.6B-GGUF", "file": "Qwen3-0.6B-Q8_0.gguf", "size": 639447744,
     "sha256": "e150ed544dfe6016930c026a93913a5e3184181ebfe6ab2223ae01dd0491784c", "score": 30, "about": "The smallest. Quick, but mixes up one order in four."},
    {"id": "qwen3.5-0.8b", "name": "Qwen3.5 0.8B", "repo": "unsloth/Qwen3.5-0.8B-GGUF", "file": "Qwen3.5-0.8B-Q8_0.gguf", "size": 811843840,
     "sha256": "0ad885ffd4bb022fc4f0d33a3308fa108ef8613159d3b3a67e23abca056b7a6c", "score": 35, "about": "Small and quick, and nearly as good as the 2B at orders."},
    {"id": "qwen3.5-2b", "name": "Qwen3.5 2B", "repo": "unsloth/Qwen3.5-2B-GGUF", "file": "Qwen3.5-2B-Q4_K_M.gguf", "size": 1280835840,
     "sha256": "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223", "score": 36, "about": "Quick on a processor. The one to take when the 4B does not fit."},
    {"id": "qwen3.5-4b", "name": "Qwen3.5 4B", "repo": "unsloth/Qwen3.5-4B-GGUF", "file": "Qwen3.5-4B-Q4_K_M.gguf", "size": 2740937888,
     "sha256": "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4", "score": 40, "about": "Understood every test order, in about a quarter of a second."},
    {"id": "qwen3.5-9b", "name": "Qwen3.5 9B", "repo": "unsloth/Qwen3.5-9B-GGUF", "file": "Qwen3.5-9B-Q4_K_M.gguf", "size": 5680522464,
     "sha256": "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8", "score": 40, "about": "Understood every test order too, but is slower and needs twice the memory of the 4B."},
]
# Other tools for this game that keep their models beside this folder: no need to fetch the same file twice.
NEIGHBOURS = [HERE.parent / n / "models" for n in ("galaxy-unwritten-ai-pilot", "galaxy-unwritten-ai-pilot-main",
                                                   "galaxy-unwritten-last-human", "galaxy-unwritten-last-human-main")]


def installed():
    """{file name: path} of every model on this PC that we know of; ours win."""
    found = {}
    for folder in [*NEIGHBOURS, FOLDER]:
        if folder.is_dir():
            for path in sorted(folder.glob("*.gguf")):
                found[path.name] = path
    return found


def listing(tested=None):
    """The catalogue and every other model found, with what was measured on this PC."""
    have, tested, rows = installed(), tested or {}, []
    for m in CATALOGUE:
        rows.append({**{k: m[k] for k in ("id", "name", "file", "about", "score", "repo")}, "gb": round(m["size"] / GB, 1), "here": m["file"] in have})
    known = {m["file"] for m in CATALOGUE}
    for name, path in have.items():
        if name not in known:
            rows.append({"id": name, "name": path.stem, "file": name, "about": "Your own file.", "score": None, "repo": None,
                         "gb": round(path.stat().st_size / GB, 1), "here": True})
    for r in rows:
        r["test"] = tested.get(r["file"])       # {right, of, seconds}
        r["needs"] = round(r["gb"] + RUNNING, 1)
        r["points"] = r["test"]["right"] if r["test"] else r["score"]
    return rows


def room(reading, seen, device="cpu"):
    """GB a model may take beside the game: (as things are now, with other programs closed)."""
    game = reading["game"]
    if device == "gpu":
        v = reading["vram"]
        peak = max(seen.get("vram", 0) or GAME_VRAM, game["vram"] if game else 0)
        now = v["total"] - v["used"] + v["models"] - (peak - (game["vram"] if game else 0)) - SPARE
        return round(now, 1), round(v["total"] - peak - 1.0 - SPARE, 1)
    r = reading["ram"]
    peak = max(seen.get("ram", 0) or GAME_RAM, game["ram"] if game else 0)
    now = r["free"] + r["models"] - (peak - (game["ram"] if game else 0)) - SPARE
    return round(now, 1), round(r["total"] - peak - WINDOWS - SPARE, 1)


def recommend(reading, seen, rows, device="cpu"):
    """-> {fits: {id: now | close | no}, pick: id or None, now, most}"""
    now, most = room(reading, seen, device)
    most = max(now, most)
    fits = {r["id"]: "now" if r["needs"] <= now else "close" if r["needs"] <= most else "no" for r in rows}
    usable = [r for r in rows if fits[r["id"]] != "no" and r["points"] is not None]
    # the most orders understood; among equals the one that needs less
    pick = max(usable, key=lambda r: (r["points"], -r["needs"]), default=None)
    return {"fits": fits, "pick": pick and pick["id"], "now": now, "most": most}


class Download(threading.Thread):
    """Fetches one catalogue model, goes on where it stopped, and checks that the file is the right one."""

    def __init__(self, model, base="https://huggingface.co", folder=FOLDER):
        super().__init__(daemon=True)
        self.model, self.folder = model, Path(folder)
        self.url = f"{base}/{model['repo']}/resolve/main/{model['file']}"
        self.done, self.error, self.finished, self.stop = 0, None, False, threading.Event()

    def status(self):
        return {"id": self.model["id"], "percent": round(100 * self.done / self.model["size"], 1), "error": self.error, "finished": self.finished}

    def run(self):
        try:
            self._fetch()
        except (OSError, ValueError) as problem:
            self.error = str(problem) or type(problem).__name__

    def _fetch(self):
        self.folder.mkdir(exist_ok=True)
        part, digest = self.folder / (self.model["file"] + ".part"), hashlib.sha256()
        if part.exists():
            with open(part, "rb") as f:
                while block := f.read(1 << 20):
                    digest.update(block)
                    self.done += len(block)
        if self.done > self.model["size"]:
            part.unlink()
            self.done, digest = 0, hashlib.sha256()
        if self.done < self.model["size"]:
            request = urllib.request.Request(self.url, headers={"User-Agent": "squadron", **({"Range": f"bytes={self.done}-"} if self.done else {})})
            with urllib.request.urlopen(request, timeout=30) as answer:
                if self.done and answer.status != 206:           # the server starts from the beginning
                    self.done, digest = 0, hashlib.sha256()
                with open(part, "ab" if self.done else "wb") as f:
                    while not self.stop.is_set() and (block := answer.read(1 << 18)):
                        f.write(block)
                        digest.update(block)
                        self.done += len(block)
        if self.stop.is_set():
            self.error = "stopped"
        elif self.done < self.model["size"]:
            self.error = "The connection ended early. Download again to go on."
        elif digest.hexdigest() != self.model["sha256"]:
            part.unlink()
            self.error = "The file is not the one expected, so it was deleted. The model may have been updated since this list was made."
        else:
            os.replace(part, self.folder / self.model["file"])
            self.finished = True
