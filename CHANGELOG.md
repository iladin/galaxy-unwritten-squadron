# Changelog

## 0.4.0

- Pilots can have a personality: calm, cheerful, dry, gruff, formal or eager. It changes how they talk, not how they fly.
- Pilots can remember what you tell them and their last ten flights. This is off by default, stays on your PC, and can be read or erased on the pilot's card.
- New experimental option, off by default: the model picks which enemy a wingman attacks next.
- Wingmen break off when the shield goes against several enemies, and launch again from a dock once it is quiet.
- A request the local model drops or stalls on is asked again.

Upgrading: copy `squadron.json` and your downloaded models into the new folder with Squadron closed.

Tested with the automated tests, and the target option also in test games. Memory and personality were tried with Qwen3.5 4B outside the game, not yet in the game itself.

## 0.3.0

Space CEO installs from the dashboard, mission crew and companions, and duty settings for each pilot. [Full notes](https://github.com/iladin/galaxy-unwritten-squadron/releases/tag/v0.3.0)

## 0.2.0

Connects to Galaxy Unwritten 1.1.3 without GU Modder. [Full notes](https://github.com/iladin/galaxy-unwritten-squadron/releases/tag/v0.2.0)

## 0.1.0

The first public version. Tagged afterwards, at the last commit before 0.2.0.

- Measures what the game leaves free, recommends and downloads a local AI model that fits, and flies up to eight AI companions with it.
- Roles for wingman, bodyguard, miner, trader, mission crew and helper.
- The Space CEO scenario, in which an AI runs 41 ships and an empire.
- Works with your own llama.cpp build, thanks to Si Cwan. Mission crew thanks to Rust.

It connects through GU Modder. For current game versions use a newer release.
