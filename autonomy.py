"""Opt-in bounded playtest loop. Only explicitly authorized fixture targets may be attacked."""
from tactical import execute

def run_encounter(controller, read_ships, attack, advance, ally_id, authorized, max_steps=12):
    if type(max_steps) is not int or not 1 <= max_steps <= 60:
        raise ValueError("Invalid step budget")
    authorized = frozenset(authorized)
    if ally_id in authorized or not authorized:
        raise ValueError("Invalid target authorization")
    ordered = set()
    destroyed = set()
    history = []
    for step in range(max_steps):
        ships = {s["id"]:s for s in read_ships()}
        ally = ships.get(ally_id)
        if not ally or ally.get("owner") != "Player" or ally.get("hull",0) <= 0:
            return {"status":"wingman_lost","history":history}
        if ally["hull"] < 35:
            return {"status":"low_hull","history":history}
        if authorized <= destroyed:
            return {"status":"complete","history":history}
        candidates = [s for i,s in ships.items() if i in authorized - destroyed
                      and s.get("owner") == "RedJackals" and s.get("hull",0) > 0]
        if candidates:
            target = min(candidates,key=lambda s:(s.get("distance",float("inf")),s["id"]))
            decision = controller.decide(ally,target)
            if execute(decision,ally,target,read_ships,attack):
                ordered.add(target["id"])
            history.append({"step":step,"decision":decision})
        else:
            history.append({"step":step,"decision":None})
        for event in advance(5):
            if event.get("event") == "ship_destroyed" and event.get("ship") in ordered:
                destroyed.add(event["ship"])
    # Final observation must still confirm the friendly survives.
    ally = next((s for s in read_ships() if s["id"] == ally_id),None)
    status = "complete" if authorized <= destroyed and ally and ally.get("owner") == "Player" and ally.get("hull",0) >= 35 else "budget_exhausted"
    return {"status":status,"history":history}
