"""Opt-in bounded playtest loop. Only explicitly authorized fixture targets may be attacked."""
from tactical import OrderRejected, execute

MAX_REFUSALS = 3   # orders the game refuses in a row before the loop gives up


def run_encounter(controller, read_ships, attack, advance, ally_id, authorized, max_steps=12,
                  retreat=None, retreat_below=35, resume_at=80):
    """The model picks among the authorized targets; plain code decides on retreat.

    attack(ally, target) must replace what the ship is doing: the game queues attack orders behind each other.
    It gives True or the game's reason for refusing. retreat(ally) does the same for breaking off to repair;
    without it the encounter ends at low hull. The ship fights again once its hull is back at resume_at.
    """
    if type(max_steps) is not int or not 1 <= max_steps <= 60:
        raise ValueError("Invalid step budget")
    if not 0 < retreat_below < resume_at <= 100:
        raise ValueError("Invalid hull thresholds")
    authorized = frozenset(authorized)
    if ally_id in authorized or not authorized:
        raise ValueError("Invalid target authorization")
    ordered, destroyed, history = set(), set(), []
    engaged, retreating, refusals = None, False, 0

    def result(status):
        return {"status": status, "destroyed": sorted(destroyed), "history": history}

    for step in range(max_steps):
        ships = {s["id"]: s for s in read_ships()}
        ally = ships.get(ally_id)
        if not ally or ally.get("owner") != "Player" or ally.get("hull", 0) <= 0:
            return result("wingman_lost")
        if authorized <= destroyed and ally["hull"] >= retreat_below:
            return result("complete")
        entry = {"step": step, "hull": ally["hull"], "decision": None}
        history.append(entry)

        if retreating and ally["hull"] >= resume_at:
            retreating = False
            entry["resumed"] = True
        if not retreating and ally["hull"] < retreat_below:
            if retreat is None:
                return result("low_hull")
            answer = retreat(ally_id)
            if answer is True:
                retreating, engaged, refusals = True, None, 0
                entry["retreat"] = True
            else:
                entry["refused"] = f"Retreat rejected: {answer or 'no reason given'}"
                refusals += 1
        elif not retreating:
            candidates = sorted((s for i, s in ships.items() if i in authorized - destroyed
                                 and s.get("owner") == "RedJackals" and s.get("hull", 0) > 0),
                                key=lambda s: (s.get("distance", float("inf")), s["id"]))
            if candidates:
                try:
                    decision = entry["decision"] = controller.choose(ally, candidates, engaged)
                    target = next((s for s in candidates if s["id"] == decision["target_id"]), None)
                    if target is None:
                        raise ValueError("Unauthorized target chosen")
                    if decision["action"] == "attack" and target["id"] == engaged and ally.get("order") == "Attack":
                        entry["kept"] = True    # already at it: a second order would only queue up
                    elif execute(decision, ally, target, read_ships, attack):
                        ordered.add(target["id"])
                        engaged, refusals = target["id"], 0
                except OrderRejected as error:
                    entry["refused"] = str(error)
                    engaged = None
                    refusals += 1
                except ValueError as error:     # a bad answer, or the target went while the model was thinking
                    entry["skipped"] = str(error)
        if refusals >= MAX_REFUSALS:
            return result("orders_refused")

        for event in advance(5):
            if event.get("event") == "ship_destroyed" and event.get("ship") in ordered:
                destroyed.add(event["ship"])
        if engaged in destroyed:
            engaged = None
    # Final observation must still confirm the friendly survives.
    ally = next((s for s in read_ships() if s["id"] == ally_id), None)
    done = authorized <= destroyed and ally and ally.get("owner") == "Player" and ally.get("hull", 0) >= retreat_below
    return result("complete" if done else "budget_exhausted")
