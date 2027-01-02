# Squadron: local AI pilots for Galaxy Unwritten

**[Website](https://iladin.github.io/galaxy-unwritten-squadron/)**

Squadron measures what Galaxy Unwritten uses on your PC, recommends and downloads a local AI model that fits beside it, and
flies up to eight of the game's AI companions with that one model. No account, no cloud.

![Four AI companions connected in the game, each leading its ships and answering](docs/in-game.png)

## Set up

You need Windows, the Steam version of the game and [Python 3.9 or newer](https://www.python.org/downloads/).

Galaxy Unwritten 1.1.3 works on the standard Steam branch. Squadron uses the game's native AI companion files.
Older installations with GU Modder use its pilot connection automatically.

1. [Download Squadron](https://github.com/iladin/galaxy-unwritten-squadron/archive/refs/heads/main.zip), unzip it and double-click
   `start-squadron.bat`. Its page opens in your browser. Keep the window open while you play.
2. Press **Install llama.cpp** if the page asks for it. Unsloth Studio's copy is found by itself. Then download the recommended model.
   Models kept by [RED](https://github.com/iladin/galaxy-unwritten-ai-pilot) or
   [The Last Human](https://github.com/iladin/galaxy-unwritten-last-human) in a folder next to this one are used too.

   **Built or unpacked llama.cpp yourself?** Open **Use your own llama.cpp** under Model and give its folder or `llama-server.exe`
   (the `LLAMA_SERVER` environment variable works too). Thanks to Si Cwan, who reported that only the winget copy was found.
3. Under **Your squadron**, pick a role and press **Add pilot**. Leave the name blank to use the suggestion,
   or pick a free in-game companion to add it directly. Select a name in the roster to edit its instructions,
   try a command with **Try it**, or switch **On duty** off to sit out a flight. Press **Launch** to start the crew.
   Adding an on-duty pilot during a flight starts just that pilot.
4. In the game press P, open **AI companions**, type `RED`, press **Take on board** and entrust it a ship. For the next ones,
   **Show me in the game** lights the button to press. The game lets no program press it for you.

### If a pilot stays disconnected

Check the status under **Squadron**. Load a save and open **P → AI companions**. If the name differs,
choose **Use** beside a free matching companion in Squadron. This keeps your pilot's role, model and instructions.
Squadron retries automatically while launched. If another AI owns the seat, disconnect it in the game first.

The default exchange folder is `%USERPROFILE%\Saved Games\Galaxy Unwritten\AiPilot`. If you changed it
with the game's `-SFAiPilotDir=` option, set `GU_PILOT_DIR` to that same folder before starting Squadron.

## Space CEO

1. Press **Install Space CEO** in Squadron. This copies the [bundled scenario](scenario/README.md) to the game’s Mods
   folder and leaves existing copies alone. Restart the game if it was open, then choose **Scenarios → Space CEO → Play**.
   The scenario itself runs the empire without a local model.
2. For optional AI companions, use the button under **Optional mission crew**. It shows only the pilots it will add.
   Squadron keeps your current lineup and fills in ODILE (Mission crew) and a wingman if either is missing.
3. In **P → AI companions**, take the matching names on board. Give ODILE **BRAIN** and idle ships or **The whole company**.
   Entrust a ship to the wingman, then press **Launch** in Squadron. Ctrl+E opens the scenario report.

## Roles

| Role | By itself |
|---|---|
| Wingman | covers you when you are shot at, breaks off when hurt |
| Bodyguard | protects you all the time |
| Miner | mines and sells, runs from raiders, goes back to work |
| Trader | trades, once you raise **What they may spend** in the game |
| Mission crew | takes jobs from the mission boards and flies them for you with ships that have nothing to do. The pay is yours |
| Helper | answers questions from the game's handbook. Take it on with **+ Helper** in the game |

Every role except the helper also takes your orders: "Everyone, protect me", "BLUE, hold your position", "Kestrel, dock at the outpost".
An order you give stands until you say "back to work". No pilot can fly your own ship.

### Model picks targets (experimental, off by default)

A wingman that is shot at attacks the nearest enemy, and without this option that is all it does by itself. With **Model picks targets** on its card, it keeps
fighting: when several enemies are near, the model chooses the one to attack, and when that one is gone the ship goes on to the next until none is
near. The ship never waits long for the model: it shoots back at once, and takes the nearest enemy if an answer is late. Breaking off when hurt, covering you
and your orders work as before and come first.

Tried in test games with one wingman against two raiders at a time: the game took every attack order and the ship went on to a second raider by itself. In made-up
fights Qwen3.5 4B found the weakest enemy 20 times out of 20, but in the test games its choice was also the nearest one each time, so whether it wins more fights is
not known. These tests gave orders through the mod kit, not through a companion's link as in a normal game.

### Personality

Each pilot's card has a **Personality**: calm, cheerful, dry, gruff, formal or eager. It colours the answers of the model and also the lines a pilot says by itself,
such as when it covers you. Your own **Instructions** still count and are added to it. Without a choice everything sounds as before.

### Memory (off by default)

Tick **Remembers** on a pilot's card. From then on it keeps two things between flights:

- **What you tell it.** "RED, remember that I hate mining", "call me Ace". Up to 20 things, which you can also write on its card.
- **Its flights.** The last ten one by one: where you were, how many orders it carried out, how often it fought back, covered you, broke off or finished a job.
  Older ones are added up into one line.

Ask "RED, what do you remember?" or just talk: when your words touch on something it knows, that goes to the model with them. Your name and your last three exchanges always do. Plain code writes the memory, never the
model. No order and no reflex reads it, so a pilot with a memory flies exactly like one without.

Everything stays on your PC in `memory.sqlite3` beside Squadron. Copy that file along when you move to a new version. The card shows all of it, and you can erase one
thing or everything. Two limits: a memory belongs to the pilot's name, not to one save, and the files in `recordings` also hold what was said, which
**Erase everything** does not touch.

### Missions that do themselves

**Thanks to Rust**, who asked: "could you do this with missions? i dont really want to do the missions".

1. Add a pilot with the role **Mission crew** and press **Launch**.
2. In the game press P, open **AI companions**, take on a companion of the same name, and switch on **BRAIN**. The game lets only a companion with BRAIN fly missions.
3. Switch on **The whole company**, or entrust it a few armed ships. It uses only ships that hold position or wait in a dock.

It takes Easy and Normal jobs that the game says a ship can finish alone: deliveries, patrols, and fights in the sector you are in
(the game lets nobody attack a mission's target while you are elsewhere). It leaves two of your five mission places
to you. Surveys, escorts, target practice, mining, jobs that need something picked up by hand, and deliveries of goods that must be bought first, stay on the board. A failed job costs standing, as it does for you.

## How the model is shared

- The model is loaded once, in one `llama-server` on the processor. A second pilot adds about 30 MB, not another model.
- An order that several pilots hear is worked out once.
- A pilot can have a model of its own. That one is loaded beside the shared one and needs its own memory.
- The model only picks one of 14 orders or writes a short answer. Ships, targets and reflexes are plain code, so they never wait for it. The one exception is the option **Model picks targets**.

## How a model is recommended

The game's memory is measured while it runs and the highest value is remembered (8 GB is assumed until then). 1.5 GB is kept free. Of the
models that fit, the one that understood most of 40 test orders wins:

| Model | Orders understood | Needs |
|---|---|---|
| Qwen3.5 4B | 40 of 40, 0.28 s each | 3.0 GB |
| Qwen3.5 9B | 40 of 40, 0.47 s each | 5.7 GB |
| Qwen3.5 2B | 36 of 40, 0.13 s each | 1.6 GB |
| Qwen3.5 0.8B | 35 of 40, 0.1 s each | 1.2 GB |
| Qwen3 0.6B | 30 of 40 | 1.0 GB |

Measured on a Ryzen 9 9900X, 6 threads. **Test** on the page measures a model on your PC, and your result then counts for the
recommendation. Any chat model in GGUF form works: put it into `models`.

## Privacy

The page answers only to this PC and refuses requests from other websites. What you say is kept in `recordings/` here and sent nowhere.
The internet is used only for downloads you start, and each model is checked against its known checksum.

## Not tested yet

Tested with game version 1.1.0 in the mod kit's test game: four pilots at once, orders, a raid, questions. Not tested: a long session in a
normal game, voice, the effect on frame rate, mining and trading runs, memory and personality in the game itself (they were tried with Qwen3.5 4B outside it), running the model on the graphics card, and llama.cpp from winget.

## For developers

No packages to install. `python -m unittest` runs the checks without the game or a model, `python bench.py models\*.gguf --show`
compares models. `test-rig/SquadronRig` and `test-rig/CombatRange` (a sector without patrols, for fights) are the mods used for test games
with `gu_modder play`.

A fan project, not affiliated with the makers of Galaxy Unwritten.

## Releasing

Describe the new version at the top of [CHANGELOG.md](CHANGELOG.md), raise the number in `VERSION` and push to `main`.
[The release workflow](.github/workflows/release.yml) then adds the tag, the notes and the ZIP. A push without a new number releases nothing.

## License

[MIT](LICENSE). Galaxy Unwritten, llama.cpp and the AI models belong to their makers and have their own terms.
