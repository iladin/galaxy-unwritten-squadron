# Space CEO

A scenario for Galaxy Unwritten in which **an AI runs the empire so that you can play**.

ODILE, an AI, is the CEO of the Forty-Two Group. You are its pilot. She has 41 ships besides yours, and they work without you:

| Ships | What they do by themselves |
|---|---|
| 14 traders | buy low and sell high, with the game's own Auto trade |
| 8 miners | mine and sell, with the game's own Auto mining |
| 5 contract ships | fly to stations across the galaxy and are paid on landing |
| 3 builders | open branch offices and settle space that nobody holds |
| 8 guards | stay with you and fight what threatens you |
| 2 patrols | watch the home sector |
| Pip | gets into trouble |

Out of the profit ODILE buys more ships and pays for the empire's warships. She declares the wars, one power at a time. What the fleet
wins it occupies, and when a power has only its capital left it signs, and the rest of its space becomes yours. When all four have signed, the scenario is won.
You can keep playing after that.

You never have to decide anything. Fly missions, fight, explore, or leave the game running. **Ctrl+E** opens ODILE's report, with two
switches if you would like her to stop the takeovers or to stop buying ships.

**Pip** calls for help every quarter of an hour or so. Go yourself for a bonus. If you do not, the guards leave after a minute.

## Install

Copy the folder `SpaceCEO` into `Galaxy Unwritten\GalaxyUnwritten\Mods`, start the game, open **Scenarios** on the main menu and press **Play** on Space CEO.

## What was tested

In a hidden test game with nobody at the controls, the scenario was won after 176 game minutes: from 11 to 64 of 100 sectors, all four powers
signed, 52 M Cr in the account after 89 M Cr spent on ships and wars, 54 ships, Pip rescued 10 times. The first hour is lean, because the traders put
the opening money into cargo. Not tested yet: a normal game with a player in it, loading a save, and the frame rate.

The scenario's own script runs the company. The local models of [Squadron](../README.md) do not steer the 41 ships, and ODILE does not speak through them yet.
