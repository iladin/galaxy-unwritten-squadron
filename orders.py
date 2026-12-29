"""From a player's sentence to orders. The model picks the action; plain code finds the ships and the target."""
import re

FILLER = {"the", "a", "an", "at", "to", "station", "ship", "enemy", "of"}


# the buttons beside the game's own talk line need no model
BUTTONS = {"follow me": ["follow"], "protect me": ["protect"], "attack my target": ["attack"], "go back to the base": ["retreat"],
           "repair and rearm": ["repair", "rearm"], "hold your position": ["hold"]}


# "how is your ship?" asks, whatever else is in it; "how about you follow me" does not
ASKS = re.compile(r"^\W*how\b(?!\s+about)", re.I)


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def best_match(text, names):
    """The name that shares the most words with the text, or None."""
    said = set(words(text)) - FILLER
    score, name = max(((len(said & set(words(n))), n) for n in names), default=(0, None), key=lambda p: p[0])
    return name if score else None


def split(text, ships, name):
    """[(ship or 'all', what is said to it)]: 'Lancer cover me, Kestrel hold' is two orders."""
    text = re.sub(rf"^\W*{re.escape(name)}\b[\s,.:!]*", "", text, flags=re.I)
    known = sorted({n for n in ships}, key=len, reverse=True)
    if not known:
        return [("all", text)]
    names = "|".join(re.escape(n) for n in known)
    # a ship is spoken to where a clause begins; elsewhere its name is only mentioned
    starts = list(re.finditer(rf"(?:^|[,.;!]\s*|\b(?:and|then|while)\s+)(?:and\s+|then\s+)?({names})\b[\s,:]*", text, re.I))
    if not starts:
        return [("all", text)]
    out = []
    if starts[0].start() > 0 and (before := text[:starts[0].start()].strip(" ,.;!")):
        if len(starts) == 1 and not text[starts[0].end():].strip(" ,.;!?"):  # "come here, Lancer"
            return [(proper(starts[0][1], known), before)]
        out.append(("all", before))
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        if said := text[m.end():end].strip(" ,;"):
            out.append((proper(m[1], known), said))
    return out or [("all", text)]


def proper(said, names):
    return next(n for n in names if n.lower() == said.lower())


def target_of(do, ship, said, status):
    if do == "attack":
        return best_match(said, status["enemies"]) or "nearest enemy"
    if do == "dock":
        return best_match(said, status["stations"]) or "nearest station"
    if do == "protect":
        return best_match(said, [n for n in status["ships"] if n != ship]) or "player"
    return None


def understand(text, status, pick, name="RED"):
    """status: {ships, enemies, stations} as lists of names; pick(sentence) -> action. -> [(ship, do, target)]"""
    out = []
    for ship, said in split(text, status["ships"], name):
        for do in BUTTONS.get(" ".join(words(said))) or (["talk"] if ASKS.match(said) else [pick(said)]):
            out.append((ship, do, target_of(do, ship, said, status)))
    return out
