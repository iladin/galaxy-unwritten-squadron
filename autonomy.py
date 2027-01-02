"""Opt-in bounded playtest loop. Only explicitly authorized fixture targets may be attacked."""
from tactical import OrderRejected, execute

MAX_REFUSALS = 3   # orders the game refuses in a row before the loop gives up
SHIELD_GONE = 10   # with two or more hostiles about, a fighter does not outlive its shield for long
SWARM, SWARM_SHIELD = 3, 40
SAFE_SHIELD = 50


def must_retreat(ally, hostiles, retreat_below):
    shield = ally.get("shield", 100)
    return (ally["hull"] < retreat_below or hostiles >= 2 and shield <= SHIELD_GONE
            or hostiles >= SWARM and shield <= SWARM_SHIELD)


def run_encounter(controller, read_ships, attack, advance, ally_id, authorized, max_steps=12,
                  retreat=None, launch=None, retreat_below=35, resume_at=80):
    """The model picks among the authorized targets; plain code decides on retreat.

    attack(ally, target) must replace what the ship is doing: the game queues attack orders behind each other.
    It gives True or the game's reason for refusing. retreat(ally) does the same for breaking off to repair;
    without it the encounter ends at low hull. The ship fights again once its hull is back at resume_at and its
    shield holds. A shield does not recharge in a dock, so launch(ally) brings a docked ship out again once its
    hull is fine and fewer than two hostiles are left. "complete": every target was ordered attacked and is destroyed. "clear": all are destroyed, but
    others got some of them before the ship was sent.
    """
    if type(max_steps) is not int or not 1 <= max_steps <= 60:
        raise ValueError("Invalid step budget")
    if not 0 < retreat_below < resume_at <= 100:
        raise ValueError("Invalid hull thresholds")
    authorized = frozenset(authorized)
    if ally_id in authorized or not authorized:
        raise ValueError("Invalid target authorization")
    ordered, destroyed, history = set(), set(), []
    engaged, known, retreating, refusals = None, set(), False, 0

    def result(status):
        return {"status": status, "destroyed": sorted(destroyed), "history": history}

    for step in range(max_steps):
        ships = {s["id"]: s for s in read_ships()}
        ally = ships.get(ally_id)
        if not ally or ally.get("owner") != "Player" or ally.get("hull", 0) <= 0:
            return result("wingman_lost")
        hostiles = [s for s in ships.values() if s.get("owner") == "RedJackals" and s.get("hull", 0) > 0]
        entry = {"step": step, "hull": ally["hull"], "shield": ally.get("shield"), "decision": None}
        history.append(entry)

        if retreating and ally["hull"] >= resume_at and ally.get("shield", 100) >= SAFE_SHIELD:
            retreating = False
            entry["resumed"] = True
        if authorized <= destroyed and not retreating and ally["hull"] >= retreat_below:
            if not entry.get("resumed"):
                history.pop()
            return result("complete" if authorized <= ordered else "clear")
        if (retreating and launch and ally.get("docked_at") and ally["hull"] >= resume_at and len(hostiles) < 2):
            answer = launch(ally_id)
            entry["launched"] = answer is True
            if answer is not True:
                entry["refused"] = f"Launch rejected: {answer or 'no reason given'}"
                refusals += 1
        if not retreating and must_retreat(ally, len(hostiles) if retreat else 0, retreat_below):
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
            candidates = sorted((s for s in hostiles if s["id"] in authorized - destroyed),
                                key=lambda s: (s.get("distance", float("inf")), s["id"]))
            offered = {s["id"] for s in candidates}
            if engaged in offered and offered <= known and ally.get("order") == "Attack":
                entry["kept"] = True    # asked again every step, the model went back and forth between two equals
            elif candidates:
                known = offered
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

        for event in advance(2 if len(hostiles) > 1 or ally.get("shield", 100) < 100 else 5):   # a shield can go in seconds
            if event.get("event") == "ship_destroyed" and event.get("ship") in authorized:
                destroyed.add(event["ship"])
        if engaged in destroyed:
            engaged = None
    # Final observation must still confirm the friendly survives.
    ally = next((s for s in read_ships() if s["id"] == ally_id), None)
    done = authorized <= destroyed and not retreating and ally and ally.get("owner") == "Player" and ally.get("hull", 0) >= retreat_below
    return result("budget_exhausted" if not done else "complete" if authorized <= ordered else "clear")
