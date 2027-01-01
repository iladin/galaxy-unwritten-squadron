"""Install the bundled scenario alongside the game's other mods. Leave player profiles alone."""
import json, os, shutil, tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "scenario" / "SpaceCEO"
MOD_ID = "iladin.spaceceo"


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def status(game):
    if not game:
        return {"state": "missing_game"}
    target = game / "GalaxyUnwritten/Mods/SpaceCEO"
    if target.exists() or target.is_symlink():
        info = read_json(target / "mod.json")
        if info.get("id") != MOD_ID or not (target / "Scripts/main.lua").is_file():
            return {"state": "conflict"}
        profile = Path(os.environ.get("LOCALAPPDATA", "")) / "GalaxyUnwritten/Saved/Mods/profile.json"
        return {"state": "installed", "version": str(info.get("version", "")),
                "selected": read_json(profile).get("scenario") == MOD_ID}
    if read_json(SOURCE / "mod.json").get("id") != MOD_ID or not (SOURCE / "Scripts/main.lua").is_file():
        return {"state": "missing_source"}
    return {"state": "available"}


def install(game):
    current = status(game)
    if current["state"] == "installed":
        return current
    if current["state"] != "available":
        raise ValueError("Check the Space CEO folder and the game installation. No files were replaced.")
    mods = game / "GalaxyUnwritten/Mods"
    try:
        mods.mkdir(exist_ok=True)
        # The game only sees the complete copy. Windows rename refuses an existing destination.
        with tempfile.TemporaryDirectory(dir=mods.parent) as tmp:
            staged = Path(tmp) / "SpaceCEO"
            shutil.copytree(SOURCE, staged)
            staged.rename(mods / "SpaceCEO")
    except PermissionError:
        raise ValueError("Windows blocked installation. Copy scenario/SpaceCEO into GalaxyUnwritten/Mods manually.") from None
    return status(game)
