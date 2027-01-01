# Space CEO

A scenario for Galaxy Unwritten in which **an AI runs the empire so that you can play**.

ODILE, an AI, is the CEO of the Forty-Two Group. You are its pilot. She has 41 ships besides yours, and they work without you:

| Ships | What they do by themselves |
|---|---|
| 14 traders | buy low and sell high, with the game's own Auto trade |
| 8 miners | mine and sell, with the game's own Auto mining |
| 5 contract ships | fly to stations across the galaxy and are paid on landing |
| 3 builders | open branch offices and settle space that nobody holds |
| 6 guards | stay with you and fight what threatens you |
| 2 bounty hunters | hunt pirates in the empire's space, and watch the home sector in between |
| 2 ready ships | wait for missions, see below |
| Pip | gets into trouble |

Out of the profit ODILE buys more ships and pays for the empire's warships. She declares the wars, one power at a time. What the fleet
wins it occupies, and when a power has only its capital left it signs, and the rest of its space becomes yours. When all four have signed, the scenario is won.
You can keep playing after that.

You never have to decide anything. Fly missions, fight, explore, or leave the game running. **Ctrl+E** opens ODILE's report, with two
switches if you would like her to stop the takeovers or to stop buying ships.

**Pip** calls for help every quarter of an hour or so. Go yourself for a bonus. If you do not, the guards leave after a minute.

## Install

In Squadron, press **Install Space CEO** and restart the game if it was open. The button under **Optional mission crew**
adds any missing pilots for ODILE and a wingman. The empire runs even if you skip that step.

To install manually, copy the folder `SpaceCEO` into `Galaxy Unwritten\GalaxyUnwritten\Mods`, start the game, open **Scenarios** on the main menu and press **Play** on Space CEO.

## Missions without flying them

**Thanks to Rust**, who asked: "could you do this with missions? i dont really want to do the missions".

- **Without anything else:** contracts and bounties run by themselves from the first minute. They are the scenario's own jobs.
- **The game's own mission boards:** a scenario may not take those, but an AI companion may. Run [Squadron](../README.md#missions-that-do-themselves) with a
  pilot named `ODILE` in the role **Mission crew**, take on a companion of that name in the game, and switch on **BRAIN** and **The whole company**.

## What was tested

In a hidden test game with nobody at the controls, the scenario was won after 176 game minutes: from 11 to 64 of 100 sectors, all four powers
signed, 52 M Cr in the account after 89 M Cr spent on ships and wars, 54 ships, Pip rescued 10 times. The first hour is lean, because the traders put
the opening money into cargo. Not tested yet: a normal game with a player in it, loading a save, and the frame rate.

Missions, in a fresh test game with Squadron's mission crew aboard and nobody at the controls: in 45 game minutes the crew finished 6 missions from the
game's boards (5 deliveries and a fight) and lost one patrol, while the scenario's own ships finished 31 contracts and 6 bounties.
The long test above is from the version before missions were added.

The scenario's own script runs the company. The local models of [Squadron](../README.md) do not steer the 41 ships, and ODILE does not speak through them yet.
