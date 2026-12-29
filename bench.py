"""Measures a model: python bench.py models\\*.gguf [--threads 6] [--gpu] [--show]"""
import argparse, glob

STATUS = {"ships": ["Lancer", "Kestrel"], "enemies": ["RJK Kestrel 43838", "RJK Reaper 43840"],
          "stations": ["Tyudun Rest Outpost", "Tyudun Rest Controller Fab"]}
A, L, K = "all", "Lancer", "Kestrel"
E1, E2 = STATUS["enemies"]
OUT, FAB = STATUS["stations"]
NEAR = "nearest enemy"


def any_enemy(ship):
    return [{(ship, "attack", t)} for t in (NEAR, E1, E2)] + [{(ship, "clear")}]


# (what the player says, every set of orders that is right). Targets count only for attack, dock and protect.
# None of these was used to improve the prompt.
FRESH = [
    ("fall in behind me", [{(A, "follow")}]),
    ("Lancer, join me", [{(L, "follow")}]),
    ("let's go, keep up", [{(A, "follow")}]),
    ("they're all over me, I need support", [{(A, "protect", "player")}, {(A, "clear")}]),
    ("Kestrel, be my bodyguard", [{(K, "protect", "player")}]),
    ("make sure nothing happens to Kestrel, Lancer", [{(L, "protect", K)}]),
    ("defend my ship", [{(A, "protect", "player")}]),
    ("shoot down the Reaper", [{(A, "attack", E2)}]),
    ("Kestrel, destroy that guy", any_enemy(K)),
    ("focus your fire on 43838", [{(A, "attack", E1)}]),
    ("sink that ship", any_enemy(A)),
    ("eliminate every hostile", [{(A, "clear")}]),
    ("finish them all", [{(A, "clear")}]),
    ("stay right there", [{(A, "hold")}]),
    ("Lancer, full stop", [{(L, "hold")}]),
    ("stop shooting", [{(A, "hold")}]),
    ("abort, abort, get clear of here", [{(A, "retreat")}]),
    ("Lancer, disengage and head for safety", [{(L, "retreat")}]),
    ("return to base", [{(A, "retreat")}, {(A, "dock", OUT)}, {(A, "dock", "nearest station")}]),
    ("take a berth at the outpost", [{(A, "dock", OUT)}]),
    ("Kestrel, go to the controller fab and dock", [{(K, "dock", FAB)}]),
    ("fix your ship", [{(A, "repair")}]),
    ("Kestrel, your hull is a mess, take care of it", [{(K, "repair")}]),
    ("reload your torpedoes", [{(A, "rearm")}]),
    ("Lancer, go buy some missiles", [{(L, "rearm")}]),
    ("do some rounds in this sector", [{(A, "patrol")}]),
    ("Lancer, scout around for pirates", [{(L, "patrol")}]),
    ("gather up the wreckage", [{(A, "collect")}]),
    ("Kestrel, fetch that container", [{(K, "collect")}]),
    ("we need ore, get digging", [{(A, "mine")}]),
    ("do some trading", [{(A, "trade")}]),
    ("as you were", [{(A, "resume")}]),
    ("Kestrel shoot the Reaper, Lancer stay with me", [{(K, "attack", E2), (L, "follow")}, {(K, "attack", E2), (L, "protect", "player")}]),
    ("Lancer, repair. Kestrel, patrol the sector", [{(L, "repair"), (K, "patrol")}]),
    ("everything okay over there?", [set()]),
    ("how many enemies do you see?", [set()]),
    ("you're the best", [set()]),
    ("where are we?", [set()]),
    ("sing me a song", [set()]),
    ("give me a million credits", [set()]),
]


def plain(orders):
    """Orders as a set to compare: both ships doing one thing is the same as 'all'."""
    out = set()
    for o in orders:
        ship, do, target = o
        if do in ("talk", "refuse"):
            continue
        out.add((ship, do, target) if do in ("attack", "dock", "protect") else (ship, do))
    for t in list(out):
        if {(L, *t[1:]), (K, *t[1:])} <= out:
            out = (out - {(L, *t[1:]), (K, *t[1:])}) | {(A, *t[1:])}
    return out


def main():
    from engine import Engine, measure
    p = argparse.ArgumentParser()
    p.add_argument("models", nargs="+")
    p.add_argument("--threads", type=int, default=6)
    p.add_argument("--gpu", action="store_true", help="run on the graphics card")
    p.add_argument("--show", action="store_true", help="print the wrong answers")
    args = p.parse_args()
    for path in [f for m in args.models for f in sorted(glob.glob(m))]:
        engine = Engine(path, args.threads, "gpu" if args.gpu else "cpu")
        try:
            r = measure(engine, show=args.show)
            print(f"{engine.name}: {r['right']}/{r['of']} right, usual time {r['seconds']} s", flush=True)
        finally:
            engine.close()


if __name__ == "__main__":
    main()
