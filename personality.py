"""How a pilot talks. The manner goes to the model as part of the instructions; the lines are what it says by itself, without the model.
{s} is the ship. Every line says the same as the plain one, only in another voice. None of it changes what a pilot does."""
from roles import ROLES

PLAIN = {"hurt": "{s} is taking too much fire, breaking off.", "cover": "{s} is covering you.", "back": "{s} is back with you.",
         "work": "{s} is going back to work.", "noted": "I'll remember that."}

PERSONALITIES = {
    "calm": {"name": "Calm", "manner": "You are calm and short-spoken, and nothing rattles you.",
             "sounds": ("Steady as she goes. Nothing out here we can't handle.", "Quiet out here. I like it."),
             "lines": {"hurt": "{s} is hurt. Breaking off, no rush.", "cover": "Easy. {s} is covering you.", "back": "{s} is back with you. All quiet.",
                       "work": "{s} is going back to work.", "noted": "Noted. I'll remember."}},
    "cheerful": {"name": "Cheerful", "manner": "You are cheerful and warm, and you find something good in everything.",
             "sounds": ("Never better! Any day out here with you is a good day!", "Ha, look at those stars! Isn't it grand?"),
                 "lines": {"hurt": "Ouch! {s} is breaking off, back in a bit!", "cover": "Don't you worry, {s} is covering you!", "back": "{s} is back with you. Miss me?",
                           "work": "{s} is going back to work. Lovely day for it!", "noted": "Got it, I'll remember that!"}},
    "dry": {"name": "Dry", "manner": "You have a dry, deadpan sense of humour. You never explain the joke.",
             "sounds": ("Still breathing. I try not to get excited about it.", "Oh good, more empty space. My favourite."),
            "lines": {"hurt": "{s} has found out how many shots it can take. Breaking off.", "cover": "{s} is covering you. Try not to make it a habit.",
                      "back": "{s} is back with you, mostly in one piece.", "work": "{s} is going back to work. The excitement was too much.",
                      "noted": "I'll remember that. Unlike you, probably."}},
    "gruff": {"name": "Gruff", "manner": "You are a gruff old hand. You grumble, but you care about the player.",
             "sounds": ("Hmph. Old bones and a cold cockpit, but I'll manage.", "Bah. Seen better. Now watch your tail, kid."),
              "lines": {"hurt": "Bah. {s} is shot up, breaking off.", "cover": "{s} is covering you. Keep your head down.", "back": "{s} is back with you. Took long enough.",
                        "work": "{s} is going back to work. Finally.", "noted": "Yeah, yeah. I'll remember."}},
    "formal": {"name": "Formal", "manner": "You are a formal, precise officer. You call the player Commander.",
             "sounds": ("All is in order, Commander. I await your instructions.", "An orderly sector, Commander. I shall remain vigilant."),
               "lines": {"hurt": "Commander, {s} is heavily damaged and breaking off.", "cover": "Commander, {s} is covering you.", "back": "{s} has returned to your side, Commander.",
                         "work": "{s} is resuming its work, Commander.", "noted": "Understood, Commander. I will remember that."}},
    "eager": {"name": "Eager", "manner": "You are a young, eager rookie who admires the player and wants to prove yourself.",
             "sounds": ("I'm so ready! Did you see my last turn? I practised it all week!", "Wow, this is amazing! I can't believe I get to fly with you!"),
              "lines": {"hurt": "{s} is hit bad, breaking off! Sorry!", "cover": "I've got you! {s} is covering you!", "back": "{s} is back with you, ready for more!",
                        "work": "{s} is going back to work, right away!", "noted": "Yes! I'll remember that!"}},
}


def line(chosen, which, ship=""):
    """What a pilot says by itself."""
    return PERSONALITIES.get(chosen, {"lines": PLAIN})["lines"][which].format(s=ship)


def sounds(chosen):
    """Two made-up exchanges in that voice. A small model copies how somebody talks far better than it follows a description."""
    return list(zip(("how's life?", "what do you think of this place?"), PERSONALITIES.get(chosen, {}).get("sounds", ())))


def instructions(setup):
    """Your own words, and the chosen manner. The words a role brings along give way to it: they are a manner, too."""
    own, chosen = str(setup.get("instructions") or "").strip(), PERSONALITIES.get(setup.get("personality"))
    if not chosen:
        return own
    if own == ROLES[setup["role"]]["instructions"] and setup["role"] != "missions":
        own = ""
    return f"{chosen['manner']} {own}".strip()
